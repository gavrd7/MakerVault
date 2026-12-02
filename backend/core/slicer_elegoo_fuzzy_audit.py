"""Native Elegoo painted-only fuzzy exterior audit, using original source patches.

A short extrusion in an unrelated wipe tower or exterior wall is not evidence
that the marked source facets received selective texture. This is a bounded
per-job G-code observation; it never rewrites native toolpaths.
"""
import io
import math
import re

from .slicer_material_gcode_audit import MaterialGcodeAuditError
from .slicer_snapmaker_combined_audit import _polygon_bounds
from .slicer_prusa_spatial_layers import _bounds

_WORD = re.compile(
    r"(?:^|\s)([XYZE])\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?)", re.I)


def audit_elegoo_fuzzy_region(gcode, source, *, bed_width, bed_depth, research_diagnostics=False,
                             nozzle_xy_offset=(0.0, 0.0)):
    if (not isinstance(nozzle_xy_offset, tuple) or len(nozzle_xy_offset) != 2
            or any(type(v) not in (int, float) or not math.isfinite(v) or abs(v) > 25
                   for v in nozzle_xy_offset)):
        raise MaterialGcodeAuditError("Invalid native fuzzy nozzle offset.")
    if type(research_diagnostics) is not bool:
        raise MaterialGcodeAuditError("Invalid native fuzzy research mode.")
    if (not isinstance(gcode, bytes) or not 0 < len(gcode) <= 90 * 1024 * 1024
            or not isinstance(source, tuple) or len(source) != 2):
        raise MaterialGcodeAuditError("Invalid Elegoo fuzzy region audit input.")
    item, _ = source
    if not isinstance(item, dict):
        raise MaterialGcodeAuditError("Invalid Elegoo painted model.")
    try:
        bounds = _bounds(source, bed_width, bed_depth)
        region = _polygon_bounds(item, "fuzzy_skin_paint",
                                 bed_width=bed_width, bed_depth=bed_depth)
        # Source polygon bounds are in unscaled local axes. Apply the same
        # XYZ scale used by the native 3MF object placement.
        from .slicer_plate_3mf import _axis_scales
        sx, sy, sz = _axis_scales(item)
        centre_x = bed_width / 2 + float(item.get("x_mm", 0))
        centre_y = bed_depth / 2 + float(item.get("y_mm", 0))
        region = (centre_x + (region[0] - centre_x) * sx,
                  centre_x + (region[1] - centre_x) * sx,
                  centre_y + (region[2] - centre_y) * sy,
                  centre_y + (region[3] - centre_y) * sy,
                  region[4] * sz, region[5] * sz)
        rotation = float(item.get("rotation_deg", 0))
        if not math.isfinite(rotation):
            raise ValueError()
        angle = math.radians(rotation)
        cs, sn = math.cos(angle), math.sin(angle)
        cx = bed_width / 2 + float(item.get("x_mm", 0))
        cy = bed_depth / 2 + float(item.get("y_mm", 0))
    except (ValueError, TypeError, OverflowError, MaterialGcodeAuditError) as exc:
        raise MaterialGcodeAuditError("Unsupported Elegoo fuzzy-painted source geometry.") from exc
    xyz = {"X": None, "Y": None, "Z": None}
    last_e = 0.
    absolute_e = absolute_xyz = True
    feature = ""
    fuzzy_short = smooth_short = smooth_long = 0

    def inside_mask(point):
        dx, dy = point["X"] - cx, point["Y"] - cy
        x, y = cx + cs * dx + sn * dy, cy - sn * dx + cs * dy
        return (region[0] - 1.2 <= x <= region[1] + 1.2
                and region[2] - 1.2 <= y <= region[3] + 1.2
                and region[4] + .2 <= point["Z"] <= region[5] - .2)

    try:
        for raw in io.BytesIO(gcode):
            if len(raw) > 16384:
                raise MaterialGcodeAuditError("Elegoo fuzzy toolpath exceeds line bounds.")
            command, _, note = raw.decode("utf-8").partition(";")
            note = note.strip().lower()
            if note.startswith(("feature:", "type:")):
                feature = note.partition(":")[2].strip()
            code = command.strip().upper()
            if not code:
                continue
            op = code.split(None, 1)[0]
            if op in ("G90", "G91"):
                absolute_xyz = op == "G90"
                continue
            if op in ("M82", "M83"):
                absolute_e = op == "M82"
                continue
            if op not in ("G0", "G00", "G1", "G01", "G92"):
                continue
            values = {key: float(value) for key, value in _WORD.findall(code)}
            if any(not math.isfinite(value) for value in values.values()):
                raise MaterialGcodeAuditError("Nonfinite Elegoo fuzzy G-code coordinates.")
            if op == "G92":
                xyz.update({axis: values[axis] for axis in xyz if axis in values})
                last_e = values.get("E", last_e)
                continue
            previous = xyz.copy()
            for axis in xyz:
                if axis in values:
                    xyz[axis] = (values[axis] if absolute_xyz or previous[axis] is None
                                 else previous[axis] + values[axis])
            if "E" not in values:
                continue
            delta = values["E"] - last_e if absolute_e else values["E"]
            last_e = values["E"] if absolute_e else last_e + values["E"]
            if (op not in ("G1", "G01") or delta <= 1e-6
                    or feature not in ("outer wall", "external perimeter")
                    or any(previous[axis] is None or xyz[axis] is None for axis in xyz)):
                continue
            # Keep parser state in carriage coordinates; convert only the
            # sampled deposition endpoints to nozzle/model coordinates.
            previous, current = ({**point, "X": point["X"] + nozzle_xy_offset[0],
                                  "Y": point["Y"] + nozzle_xy_offset[1]}
                                 for point in (previous, xyz))
            if any(not (bounds[0] - .5 <= point["X"] <= bounds[1] + .5
                            and bounds[2] - .5 <= point["Y"] <= bounds[3] + .5
                            and bounds[4] <= point["Z"] <= bounds[5] + .5)
                   for point in (previous, current)):
                continue
            length = math.hypot(current["X"] - previous["X"],
                                current["Y"] - previous["Y"])
            if length <= .01:
                continue
            if inside_mask(current) and inside_mask(previous):
                if length <= 1.25:
                    fuzzy_short += 1
            elif length <= 1.25:
                smooth_short += 1
            else:
                smooth_long += 1
    except UnicodeDecodeError:
        raise MaterialGcodeAuditError("Invalid Elegoo fuzzy G-code encoding.") from None
    qualified = (fuzzy_short >= 80 and smooth_long >= 20
                 and smooth_short <= fuzzy_short * .35)
    if not qualified and not research_diagnostics:
        raise MaterialGcodeAuditError(
            "Native Elegoo fuzzy texture is not localized to the painted source faces.")
    return {"native_semantic": "fuzzy_skin_paint",
            "localized_effect_verified": qualified,
            "painted_short_outer_e": fuzzy_short,
            "unpainted_short_outer_e": smooth_short,
            "unpainted_long_outer_e": smooth_long,
            "printer_submission_verified": False}
