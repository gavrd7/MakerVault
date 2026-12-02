"""Audit first outer-wall extrusion by layer on a selected vertical U1 face."""
import io
import math
import re

from .slicer_material_gcode_audit import MaterialGcodeAuditError
from .slicer_prusa_seam_audit import prusa_qualified_seam_direction
from .slicer_prusa_spatial_layers import _bounds

_WORD = re.compile(r"(?:^|\s)([XYZE])\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?)", re.I)


def snapmaker_seam_direction(item, *, allow_colour=False):
    """The regional worker audits the volumes independently of the source seam."""
    from .slicer_modifier_volumes import validate_modifier_volumes
    volumes = validate_modifier_volumes(item.get("modifier_volumes"))
    if any(volume.get("coordinate_space") != "world" for volume in volumes):
        raise ValueError("Painted U1 seams with volumes require plate-space volumes.")
    # These edits have independent G-code audits. Use only seam geometry here.
    independent = {"modifier_volumes", "variable_layer_profile", "support_paint", "fuzzy_skin_paint"}
    seam_source = {k: v for k, v in item.items() if k not in independent}
    try:
        return prusa_qualified_seam_direction(seam_source, allow_blocker=True, allow_colour=allow_colour)
    except ValueError:
        from .slicer_semantic_painting import validate_semantic_paint
        paint = validate_semantic_paint(item.get("seam_paint"), "seam")
        if paint["version"] != 2 or not paint["regions"]:
            raise ValueError("Native U1 seams require fingerprinted surface patches.")
        return paint, None


def _cavity_edges(faces, z):
    """Slice the same transformed cutter triangles used in the native project."""
    edges = []
    for triangle in faces:
        points = []
        for a, b in zip(triangle, (*triangle[1:], triangle[0])):
            if min(a[2], b[2]) <= z < max(a[2], b[2]):
                t = (z - a[2]) / (b[2] - a[2])
                points.append((a[0] + t*(b[0]-a[0]), a[1] + t*(b[1]-a[1])))
        if len(points) == 2:
            edges.append(points)
    return edges


def _near_section(point, edges, tolerance=.65):
    for (x, y), (end_x, end_y) in edges:
        dx, dy = end_x-x, end_y-y
        length = dx*dx + dy*dy
        if length:
            t = max(0, min(1, ((point[0]-x)*dx + (point[1]-y)*dy) / length))
            if math.hypot(point[0]-x-t*dx, point[1]-y-t*dy) <= tolerance:
                return True
    return False


def _audit_seam_regions(starts, paint, item, width, depth, *, research_diagnostics=False):
    """Compare perimeter starts to the painted patch intersections at their own Z."""
    from .slicer_plate_3mf import _transform
    matrix = tuple(map(float, _transform(item, width/2, depth/2).split()))
    masks = [[], []]
    for region in paint["regions"]:
        for patch in region["patches"]:
            vertices = [tuple(matrix[9+k] + sum(matrix[3*j+k]*p[j] for j in range(3))
                              for k in range(3)) for p in patch["polygon"]]
            for a, b in zip(vertices[1:], vertices[2:]):
                masks[region["slot"]].append((vertices[0], a, b))
    samples = [0, 0]
    hits = [0, 0]
    if len(starts)*sum(map(len, masks)) > 8_000_000:
        raise MaterialGcodeAuditError("U1 painted seam verification exceeds the geometry budget.")
    for z, (start, wall_width) in starts.items():
        for slot, triangles in enumerate(masks):
            edges = _cavity_edges(triangles, z)
            if edges:
                samples[slot] += 1
                # A blocker excludes the painted patch. Nearby allowed surface
                # must not count as blocked unless the deposited bead touches it.
                tolerance = wall_width/2 + .05 if slot else 1.5
                hits[slot] += _near_section(start, edges, tolerance=tolerance)
    qualified = all(
        not masks[slot] or (samples[slot] >= 3
            and (hits[slot] >= .8*samples[slot]
                 if slot == 0 else hits[slot] <= .2*samples[slot]))
        for slot in (0, 1))
    if not qualified and not research_diagnostics:
        raise MaterialGcodeAuditError("U1 perimeter starts did not follow the painted seam regions.")
    result = {"native_seam":"regions", "sampled_layers":len(starts),
              "enforcer_layers":samples[0], "enforcer_matches":hits[0],
              "blocker_layers":samples[1], "blocker_matches":hits[1],
              "printer_submission_verified":False}
    if research_diagnostics:
        result["native_seam_qualified"] = qualified
    return result


def audit_snapmaker_seam(gcode, source, *, bed_width, bed_depth, base_tool=None,
                         first_extrusion_start=False, research_diagnostics=False,
                         nozzle_xy_offset=(0.0, 0.0), force_region_audit=False):
    """Check the base material perimeter on multi-tool jobs. Other colours can have independent seams."""
    if not isinstance(source, tuple) or len(source) != 2:
        raise MaterialGcodeAuditError("Invalid Snapmaker seam source model.")
    if (not isinstance(nozzle_xy_offset, tuple) or len(nozzle_xy_offset) != 2
            or any(type(value) not in (int, float)
                   or not math.isfinite(value) or abs(value) > 25
                   for value in nozzle_xy_offset)):
        raise MaterialGcodeAuditError("Invalid native seam nozzle offset.")
    item, _mesh = source
    if type(force_region_audit) is not bool:
        raise MaterialGcodeAuditError("Invalid native seam region-audit mode.")
    try:
        paint, direction = snapmaker_seam_direction(item, allow_colour=base_tool is not None)
        if force_region_audit:
            direction = None
        blocker = paint["regions"][0]["slot"] == 1
        bounds = _bounds(source, bed_width, bed_depth)
        xmin, xmax, ymin, ymax, zmin, zmax = bounds
        from .slicer_modifier_3mf import negative_primitive_faces
        faces = [face for volume in item.get("modifier_volumes") or []
                 if volume["kind"] == "negative"
                 for face in negative_primitive_faces(volume, None)]
        section_layer = None
    except (ValueError, TypeError, KeyError, OverflowError) as exc:
        raise MaterialGcodeAuditError(
            "Snapmaker native seam needs an upright, fingerprinted vertical wall."
        ) from exc
    if (not isinstance(gcode, bytes) or not 0 < len(gcode) <= 90*1024*1024
            or not all(math.isfinite(v) for v in
                       (xmin,xmax,ymin,ymax,zmin,zmax))
            or (direction and ((xmax-xmin if direction in ("left", "right") else ymax-ymin) < 4 or zmax-zmin < 8))):
        raise MaterialGcodeAuditError("Invalid native U1 seam source bounds.")
    xyz = {"X":None, "Y":None, "Z":None}
    active_tool = None
    prev_e = 0.
    abs_e, abs_xyz = True, True
    role = ""
    wall_width = None
    needs_width = direction is None and any(region["slot"] == 1 for region in paint["regions"])
    first_by_layer = {}
    research_xy = {}
    research_extent = [math.inf, -math.inf, math.inf, -math.inf]
    try:
        for idx, raw in enumerate(io.BytesIO(gcode)):
            if idx >= 2_000_000 or len(raw) > 16384:
                raise MaterialGcodeAuditError("Native seam G-code audit exceeds bounds.")
            instruction, _, annotation = raw.decode("utf-8").partition(";")
            note = annotation.strip().lower()
            if note.startswith(("feature:", "type:")):
                role = note.partition(":")[2].strip()
            if needs_width and note.startswith("width:"):
                wall_width = float(note.partition(":")[2])
                if not math.isfinite(wall_width) or not 0 < wall_width <= 5:
                    raise MaterialGcodeAuditError("Invalid native U1 extrusion width.")
            instruction = instruction.strip().upper()
            if not instruction:
                continue
            op = instruction.split(None,1)[0]
            if op.startswith("T") and op[1:].isdigit():
                active_tool = int(op[1:])
                continue
            if op in ("G90","G91"):
                abs_xyz = op=="G90"
                continue
            if op in ("M82","M83"):
                abs_e = op=="M82"
                continue
            if op not in ("G0","G00","G1","G01","G92"):
                continue
            values = {k.upper():float(v) for k,v in _WORD.findall(instruction)}
            if any(not math.isfinite(v) for v in values.values()):
                raise MaterialGcodeAuditError("Nonfinite native U1 seam motion.")
            if op=="G92":
                xyz.update({k:v for k,v in values.items() if k in xyz})
                prev_e = values.get("E",prev_e)
                continue
            previous = xyz.copy()
            for axis in xyz:
                if axis in values:
                    xyz[axis] = (values[axis] if abs_xyz or previous[axis] is None
                                 else previous[axis]+values[axis])
            if "E" not in values:
                continue
            deposited = values["E"]-prev_e if abs_e else values["E"]
            prev_e = values["E"] if abs_e else prev_e+values["E"]
            if (op not in ("G1","G01") or deposited <= 1e-6 or
                    (base_tool is not None and active_tool != base_tool) or
                    role not in ("outer wall","external perimeter") or
                    any(xyz[k] is None or previous[k] is None for k in xyz)):
                continue
            if (not zmin+1 < xyz["Z"] < zmax-1 or
                    any(not (xmin-.5 <= point["X"] + nozzle_xy_offset[0] <= xmax+.5
                             and ymin-.5 <= point["Y"] + nozzle_xy_offset[1] <= ymax+.5)
                        for point in (previous, xyz)) or
                    math.hypot(xyz["X"]-previous["X"],
                               xyz["Y"]-previous["Y"]) < .001):
                continue
            if research_diagnostics:
                research_extent[0] = min(research_extent[0], previous["X"], xyz["X"])
                research_extent[1] = max(research_extent[1], previous["X"], xyz["X"])
                research_extent[2] = min(research_extent[2], previous["Y"], xyz["Y"])
                research_extent[3] = max(research_extent[3], previous["Y"], xyz["Y"])
            layer = round(xyz["Z"], 3)
            if layer in first_by_layer:
                continue
            exterior = any(all(abs(point[axis]-edge) <= .6 for point in (previous, xyz))
                           for axis, edge in zip(("X", "X", "Y", "Y"), bounds[:4]))
            if faces and not exterior:
                if section_layer != layer:
                    edges = _cavity_edges(faces, layer)
                    section_layer = layer
                if all(_near_section((point["X"]+nozzle_xy_offset[0]-bed_width/2,
                                      point["Y"]+nozzle_xy_offset[1]-bed_depth/2), edges)
                       for point in (previous, xyz)):
                    continue
            if direction is None:
                if needs_width and wall_width is None:
                    raise MaterialGcodeAuditError("Native U1 seam-blocker output lacks extrusion width.")
                first_by_layer[layer] = ((
                    previous["X"] + nozzle_xy_offset[0],
                    previous["Y"] + nozzle_xy_offset[1]), wall_width)
                continue
            axis = "Y" if direction in ("front", "back") else "X"
            if research_diagnostics:
                research_xy[layer] = (previous["X"], previous["Y"],
                                       xyz["X"], xyz["Y"])
            # Seam is the START of the first positive-E outer-wall stroke,
            # not its midpoint. Keep the historical U1 audit unchanged until
            # separately reviewed; Elegoo's native source-local acceptance
            # can explicitly request the true starting position.
            value = (previous[axis] if first_extrusion_start
                     else (previous[axis] + xyz[axis]) / 2)
            first_by_layer[layer] = value + nozzle_xy_offset[
                1 if axis == "Y" else 0]
    except UnicodeDecodeError:
        raise MaterialGcodeAuditError("Invalid native U1 seam G-code text.") from None
    if direction is None:
        return _audit_seam_regions(
            first_by_layer, paint, item, bed_width, bed_depth,
            research_diagnostics=research_diagnostics)
    sampled = len(first_by_layer)
    edge = {"front": ymin, "back": ymax, "left": xmin, "right": xmax}[direction]
    distances = [abs(value-edge) for value in first_by_layer.values()]
    matches = sum(distance <= 1.5 for distance in distances)
    qualified = (sampled >= 35 and
                 (matches <= sampled*.20 if blocker else
                  matches >= math.ceil(sampled*.80)))
    # Research obtains precise, genuine native sample distances to explain
    # why heuristic nearest-face labels can differ from strict source-local
    # painted-surface acceptance. Production never sets this option.
    if research_diagnostics:
        return {
            "native_seam": direction, "sampled_layers": sampled,
            f"{direction}_external_wall_starts": matches,
            "native_seam_qualified": qualified,
            "within_half_mm": sum(distance <= .5 for distance in distances),
            "within_one_mm": sum(distance <= 1 for distance in distances),
            "within_two_mm": sum(distance <= 2 for distance in distances),
            "within_three_mm": sum(distance <= 3 for distance in distances),
            "within_five_mm": sum(distance <= 5 for distance in distances),
            "distance_min_mm": min(distances, default=None),
            "distance_max_mm": max(distances, default=None),
            # Quantized representative samples; no raw toolpath is copied
            # into production state or saved from research.
            "first_start_xy": [
                [round(xy[0], 3), round(xy[1], 3),
                 round(xy[2], 3), round(xy[3], 3)]
                for xy in list(research_xy.values())[:5]],
            "source_bounds_xy": [
                round(xmin, 3), round(xmax, 3),
                round(ymin, 3), round(ymax, 3)],
            "trusted_nozzle_xy_offset": list(nozzle_xy_offset),
            "native_outer_wall_extent_xy": [
                round(value, 3) if math.isfinite(value) else None
                for value in research_extent],
            "printer_submission_verified": False,
        }
    if blocker and not qualified:
        raise MaterialGcodeAuditError("Native U1 seam starts remain on the blocked face.")
    if not blocker and not qualified:
        raise MaterialGcodeAuditError(
            f"Native U1 {direction} seam enforcer did not move external-wall starts "
            "onto the painted model face.")
    return {"native_seam":direction, "sampled_layers":sampled,
            f"{direction}_external_wall_starts":matches,
            "printer_submission_verified":False}
