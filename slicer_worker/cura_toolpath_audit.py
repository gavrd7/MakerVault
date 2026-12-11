"""Read-only CuraEngine multi-tool G-code deposition audit.

CuraEngine's slice CLI can accept -e0/-e1 without necessarily emitting real
deposition for both tools. This diagnostic tracks tool changes and actual
positive-E XY motion, with G90/G91, M82/M83 and G92 E0 state. It does not
approve a printer, bound temperatures, or replace MakerVault's G-code safety
and print admission checks.
"""
from pathlib import Path
import math
import re

from .runner import WorkerError, MAX_GCODE_BYTES

_TOOL = re.compile(rb"^T([0-9]{1,2})$", re.I)
_MOVE = re.compile(rb"^G0?[01](?=\s|$)", re.I)
_AXIS = re.compile(
    rb"(?:^|\s)([XYZE])\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)",
    re.I,
)
_AXIS_TOKENS = re.compile(rb"(?:^|\s)([XYZE])\s*([^\s;]+)", re.I)
_NUMBER = re.compile(
    rb"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?"
)
_LAYER = re.compile(rb"^;LAYER:(-?[0-9]{1,8})$")
_MAX_LINE = 128 * 1024
_MAX_TOOLS = 16


def inspect_cura_gcode_tools(path, *, _observe_wall=None, _observe_tower=None, _support_tool=None,
                             _observe_object_wall=None, _observe_deposition_line=None, _observe_support=None,
                             _observe_deposition=None, _observe_flow=None, _observe_layer_flow=None):
    """Report bounded per-tool deposition evidence, without running commands."""
    source = Path(path)
    if (source.is_symlink() or not source.is_file() or
            not 0 < source.stat().st_size <= MAX_GCODE_BYTES):
        raise WorkerError("Invalid Cura native G-code toolpath evidence.")
    active = 0
    xy_absolute = True
    e_absolute = True
    pos = {b"X": 0.0, b"Y": 0.0}
    z = 0.0
    last_e = {}
    counts = {}
    bounds = {}
    tool_commands = {}
    feature = b""
    mesh = layer = None
    track_comments = any(value is not None for value in (
        _observe_wall, _observe_tower, _support_tool, _observe_object_wall, _observe_support,
        _observe_deposition, _observe_flow, _observe_layer_flow,
    ))
    with source.open("rb") as stream:
        for line_number, line in enumerate(stream, 1):
            if len(line) > _MAX_LINE or b"\x00" in line:
                raise WorkerError("Malformed Cura native toolpath line.")
            if track_comments:
                comment = line.strip().upper()
                if comment.startswith(b";TYPE:"):
                    feature = comment[6:].strip()
                elif _observe_object_wall is not None and comment.startswith(b";MESH:"):
                    mesh = comment[6:].strip()
                elif _observe_layer_flow is not None and comment.startswith(b";LAYER:"):
                    marker = _LAYER.fullmatch(comment)
                    if marker is None or (layer is not None and int(marker[1]) <= layer):
                        raise WorkerError("Cura native layers are missing or out of sequence.")
                    layer = int(marker[1])
            command = line.split(b";", 1)[0].strip().upper()
            if not command:
                continue
            match = _TOOL.fullmatch(command)
            if match is not None:
                active = int(match.group(1))
                if active >= _MAX_TOOLS:
                    raise WorkerError("Cura native toolpath exceeds the extruder limit.")
                tool_commands[active] = tool_commands.get(active, 0) + 1
                continue
            if command == b"G90":
                xy_absolute = True
                continue
            if command == b"G91":
                xy_absolute = False
                continue
            if command == b"M82":
                e_absolute = True
                continue
            if command == b"M83":
                e_absolute = False
                continue
            if command.startswith((b"G0", b"G1", b"G92")):
                # Do not silently ignore malformed XNaN, EInfinity, X1garbage,
                # or other axis tokens while counting later tool deposition.
                for token in _AXIS_TOKENS.finditer(command):
                    if not _NUMBER.fullmatch(token.group(2)):
                        raise WorkerError("Malformed Cura native G-code coordinate.")
            if command.startswith(b"G92") and (len(command) == 3 or command[3:4] == b" "):
                for m in _AXIS.finditer(command):
                    value = float(m.group(2))
                    if not math.isfinite(value):
                        raise WorkerError("Nonfinite Cura G-code coordinate.")
                    axis = m.group(1).upper()
                    if axis == b"E":
                        last_e[active] = value
                    elif axis == b"Z":
                        z = value
                    elif axis in pos:
                        pos[axis] = value
                continue
            if not _MOVE.match(command):
                continue
            axes = {}
            for m in _AXIS.finditer(command):
                value = float(m.group(2))
                if not math.isfinite(value) or abs(value) > 1_000_000:
                    raise WorkerError("Extreme Cura G-code coordinate.")
                axes[m.group(1).upper()] = value
            old = dict(pos)
            if b"Z" in axes:
                z = axes[b"Z"] if xy_absolute else z + axes[b"Z"]
            for axis in (b"X", b"Y"):
                if axis in axes:
                    pos[axis] = axes[axis] if xy_absolute else pos[axis] + axes[axis]
            if b"E" not in axes:
                continue
            value = axes[b"E"]
            previous = last_e.get(active, 0.0)
            delta = value - previous if e_absolute else value
            last_e[active] = value if e_absolute else previous + value
            if delta <= 1e-8 or not any(abs(pos[axis] - old[axis]) > 1e-8 for axis in pos):
                continue
            if _observe_layer_flow is not None:
                _observe_layer_flow(active, (old[b"X"], old[b"Y"]), (pos[b"X"], pos[b"Y"]), z, feature, layer)
            if _observe_flow is not None:
                _observe_flow(active, (old[b"X"], old[b"Y"]), (pos[b"X"], pos[b"Y"]), z, feature, delta)
            if _observe_deposition is not None:
                _observe_deposition(active, old, pos, feature)
            if _observe_deposition_line is not None:
                _observe_deposition_line(line_number, active)
            if feature == b"SUPPORT" or feature.startswith(b"SUPPORT-"):
                if _support_tool is not None and active != _support_tool:
                    raise WorkerError("Cura colour and support preview must deposit supports with T0.")
                if _observe_support is not None:
                    _observe_support(active, old, pos)
            if feature == b"WALL-OUTER":
                if _observe_wall is not None:
                    _observe_wall(active, old, pos)
                if _observe_object_wall is not None:
                    _observe_object_wall(mesh, active, old, pos)
            if feature == b"PRIME-TOWER" and _observe_tower is not None:
                _observe_tower(active, old, pos)
            counts[active] = counts.get(active, 0) + 1
            low, high = bounds.setdefault(active, ([float("inf")] * 2, [float("-inf")] * 2))
            for index, axis in enumerate((b"X", b"Y")):
                low[index] = min(low[index], old[axis], pos[axis])
                high[index] = max(high[index], old[axis], pos[axis])
    return {
        "tool_change_counts": dict(sorted(tool_commands.items())),
        "deposition_moves": dict(sorted(counts.items())),
        "deposition_bounds_xy": {
            tool: {"min": [round(value, 3) for value in low],
                   "max": [round(value, 3) for value in high]}
            for tool, (low, high) in sorted(bounds.items())
        },
    }



def separated_cura_wall_regions(model_bounds):
    """Require spatially distinguishable envelopes before native execution."""
    margin = 0.8
    regions = tuple((x0 - margin, y0 - margin, x1 + margin, y1 + margin)
                    for x0, y0, x1, y1 in model_bounds)
    from backend.core.slicer_cura_preview_contract import MAX_PLATE_MODELS
    if not 1 <= len(regions) <= MAX_PLATE_MODELS:
        raise WorkerError("Cura tool-assignable preview requires 1–12 distinct model envelopes.")
    for index, a in enumerate(regions):
        for b in regions[:index]:
            if a[0] <= b[2] and a[2] >= b[0] and a[1] <= b[3] and a[3] >= b[1]:
                raise WorkerError("Separate the Cura models so their native toolpaths can be verified.")
    return regions


def audit_cura_placed_tool_walls(path, regions, tools, *, offsets=((0, 0), (0, 0))):
    """Reject missing, ambiguous or wrong-tool outer walls on every model."""
    from backend.core.slicer_cura_preview_contract import dual_model_tools
    try:
        tools = dual_model_tools(tools, model_count=len(regions))
    except (TypeError, ValueError):
        raise WorkerError("Cura audit assignments do not match the models.") from None
    counts = [0] * len(regions)

    def inside(box, pos, offset):
        # CuraEngine subtracts the native nozzle offset from carriage XY.
        # Restore nozzle/model coordinates before comparing wall placement.
        x, y = pos[b"X"] + offset[0], pos[b"Y"] + offset[1]
        return box[0] <= x <= box[2] and box[1] <= y <= box[3]

    def observe(tool, start, end):
        if tool not in (0, 1):
            raise WorkerError("Unexpected native Cura tool during model deposition.")
        matches = [i for i, box in enumerate(regions)
                   if inside(box, start, offsets[tool]) and inside(box, end, offsets[tool])]
        if len(matches) != 1 or tools[matches[0]] != tool:
            raise WorkerError("Cura native wall deposition did not match its assigned material.")
        counts[matches[0]] += 1

    report = inspect_cura_gcode_tools(path, _observe_wall=observe)
    if set(report["deposition_moves"]) != set(tools) or any(count < 3 for count in counts):
        raise WorkerError("Native Cura output lacks verified deposition for every assigned model.")
    return [{"tool": tool, "outer_wall_moves": count} for tool, count in zip(tools, counts)]


def audit_cura_colour_walls(path, bounds, *, offsets, support_tool=None):
    """Require real in-model outer walls from both tools, not just purge moves."""
    counts = [0, 0]
    x0, y0, x1, y1 = bounds
    margin = 0.8

    def observe(tool, start, end):
        if tool not in (0, 1):
            raise WorkerError("Unexpected native tool in Cura colour brush preview.")
        dx, dy = offsets[tool]
        if not all(x0 - margin <= pt[b"X"] + dx <= x1 + margin
                   and y0 - margin <= pt[b"Y"] + dy <= y1 + margin for pt in (start, end)):
            raise WorkerError("Cura colour brush produced outer walls outside its model position.")
        counts[tool] += 1

    report = inspect_cura_gcode_tools(path, _observe_wall=observe, _support_tool=support_tool)
    if min(counts) < 3 or set(report["deposition_moves"]) != {0, 1}:
        raise WorkerError("Cura colour brush did not deposit model walls with both T0 and T1.")
    return counts


def audit_cura_multi_model_colour_walls(path, regions, *, offsets, support_tool=None, painted=None):
    """Require both tools on painted models and T0 only on companions without colour paint."""
    from backend.core.slicer_cura_preview_contract import MAX_PLATE_MODELS

    if not 2 <= len(regions) <= MAX_PLATE_MODELS or len(offsets) != 2:
        raise WorkerError("Cura multi-model colour evidence requires separate regions and two signed offsets.")
    if painted is None:
        painted = (True,) * len(regions)
    if len(painted) != len(regions) or not any(painted):
        raise WorkerError("Cura colour evidence needs an ordered model and atlas match.")
    counts = [[0, 0] for _ in regions]
    plain_regions = [box for box, colour in zip(regions, painted, strict=True) if not colour]
    dx_t1, dy_t1 = offsets[1]

    def guard_plain(tool, start, end, feature):
        # The signed profile can emit T1 skirt paths for the whole plate. These
        # are not part walls, and can touch the padded outline of a T0-only model.
        if tool != 1 or feature == b"SKIRT":
            return
        points = [(p[b"X"] + dx_t1, p[b"Y"] + dy_t1) for p in (start, end)]
        if any(_segment_intersects_rect(*points, box) for box in plain_regions):
            raise WorkerError("Cura deposited T1 inside a T0-only model's reserved region.")

    def observe(tool, start, end):
        if tool not in (0, 1):
            raise WorkerError("Unexpected native tool in Cura colour brush preview.")
        dx, dy = offsets[tool]
        matches = [i for i, (x0, y0, x1, y1) in enumerate(regions) if all(
            x0 <= point[b"X"] + dx <= x1 and y0 <= point[b"Y"] + dy <= y1 for point in (start, end))]
        if len(matches) != 1:
            raise WorkerError("Cura colour brush wall did not belong to one prepared model.")
        counts[matches[0]][tool] += 1

    report = inspect_cura_gcode_tools(path, _observe_wall=observe, _support_tool=support_tool,
                                    _observe_deposition=guard_plain if plain_regions else None)
    if set(report["deposition_moves"]) != {0, 1} or any(
            t0 < 3 or (t1 < 3 if colour else t1 != 0)
            for (t0, t1), colour in zip(counts, painted, strict=True)):
        raise WorkerError("Cura colour brush did not verify the expected tools on each model.")
    return counts


def _segment_intersects_rect(start, end, rect):
    low, high = 0.0, 1.0
    for i in range(2):
        delta = end[i] - start[i]
        if delta == 0:
            if not rect[i] <= start[i] <= rect[i + 2]:
                return False
            continue
        a, b = sorted(((rect[i] - start[i]) / delta, (rect[i + 2] - start[i]) / delta))
        low, high = max(low, a), min(high, b)
        if low > high:
            return False
    return True


def audit_cura_prepared_nozzle(path, plate, line_width, model_bounds, *, adhesion="skirt", supports=None,
                               object_texture_mm=None, raft_line_width=None, raft_heights=None):
    """Audit signed bed clearance for model walls, support and selected adhesion."""
    from .cura_placed_plate import CuraPlacementError

    ox, oy = (plate.width / 2, plate.depth / 2) if plate.centre_origin else (0, 0)
    moves = support_moves = 0
    raft_layers = {}
    model_layers = {}
    is_raft = adhesion == "raft"
    if is_raft and (raft_line_width is None or not raft_heights):
        raise WorkerError("Cura raft audit needs reviewed width and layer settings.")
    by_name = {b"INPUT" if index == 0 else f"MODEL_{index}".encode(): index
               for index in range(len(model_bounds))}
    walls = [0] * len(model_bounds)
    if object_texture_mm is None:
        object_texture_mm = [0] * len(model_bounds)

    def clearance(width):
        margin = max(width / 2 - .005, 0)  # Cura's decimal coordinates are rounded.
        exclusions = tuple((x0 - margin, y0 - margin, x1 + margin, y1 + margin)
                           for x0, y0, x1, y1 in plate.exclusions)
        return margin, exclusions

    normal_clearance = clearance(line_width)
    raft_clearance = clearance(raft_line_width) if is_raft else None

    def on_bed(points, guard=normal_clearance):
        margin, exclusions = guard
        return (all(margin <= x <= plate.width - margin and margin <= y <= plate.depth - margin for x, y in points)
                and not any(_segment_intersects_rect(*points, rect) for rect in exclusions))

    def wall(mesh, tool, start, end):
        # The model context keeps close, non-intersecting parts distinct
        # without imposing a new clearance for our audit.
        if mesh not in by_name or tool != 0:
            raise CuraPlacementError("Cura did not preserve the prepared model and tool identities.")
        index = by_name[mesh]
        x0, y0, x1, y1 = model_bounds[index]
        texture = object_texture_mm[index]
        tolerance = .05 + texture
        if not all(x0 - tolerance <= pt[b"X"] <= x1 + tolerance
                   and y0 - tolerance <= pt[b"Y"] <= y1 + tolerance for pt in (start, end)):
            raise CuraPlacementError("A model's Cura walls do not match its prepared position.")
        if texture and not on_bed(tuple((pt[b"X"] + ox, pt[b"Y"] + oy) for pt in (start, end))):
            raise CuraPlacementError("Move the textured model so its Cura walls clear the bed edge and exclusion zones.")
        walls[index] += 1

    def observe(tool, start, end, _z, feature, _flow):
        nonlocal moves, support_moves
        skirt = feature == b"SKIRT"
        if not skirt and not (feature == b"SUPPORT" or feature.startswith(b"SUPPORT-")):
            return
        if not skirt and supports is False:
            raise WorkerError("Cura returned support deposition with supports turned off.")
        if tool != 0:
            raise WorkerError("Unexpected Cura adhesion or support tool for the signed nozzle.")
        points = (start[0] + ox, start[1] + oy), (end[0] + ox, end[1] + oy)
        if not on_bed(points):
            raise CuraPlacementError("Move the model so its signed Cura skirt and supports clear the bed edge and exclusion zones.")
        moves += int(skirt)
        support_moves += int(not skirt)

    def layers(tool, start, end, z, feature, layer):
        negative = layer is not None and layer < 0
        if negative and feature not in (b"SUPPORT", b"SUPPORT-INTERFACE"):
            raise WorkerError("Cura returned an unexpected feature in the negative layers of a raft slice.")
        # Cura also writes ordinary supports into the negative air-gap
        # layers ABOVE the raft. Those may not bypass the support switch
        # or use the raft bead's rules.
        if negative and z <= raft_heights[-1] + .005:
            order = raft_layers.setdefault(layer, len(raft_layers))
            if order >= len(raft_heights) or abs(z - raft_heights[order]) > .005:
                raise WorkerError("Cura raft deposition does not match the signed layer heights.")
            points = (start[0] + ox, start[1] + oy), (end[0] + ox, end[1] + oy)
            if tool != 0 or not 0 < z <= plate.height or not on_bed(points, raft_clearance):
                raise CuraPlacementError("Move the model so its signed Cura raft clears the bed edge and exclusion zones.")
            return
        if feature:
            if layer is None or not 0 < z <= plate.height:
                raise CuraPlacementError("Cura raft output exceeds the reviewed printable height or has no model layer.")
            if feature == b"WALL-OUTER":
                if abs(model_layers.setdefault(layer, z) - z) > .005:
                    raise WorkerError("Cura raft output used inconsistent heights on a model layer.")
        observe(tool, start, end, z, feature, None)

    report = inspect_cura_gcode_tools(path, _observe_object_wall=wall,
                                    **({"_observe_layer_flow": layers} if is_raft else {"_observe_flow": observe}))
    if is_raft:
        wall_heights = tuple(model_layers.values())
        if (len(raft_layers) != len(raft_heights) or 0 not in model_layers or wall_heights[0] <= raft_heights[-1]
                or any(a >= b for a, b in zip(wall_heights, wall_heights[1:]))):
            raise WorkerError("Cura did not generate the signed raft beneath an increasing model layer schedule.")
    if adhesion not in ("none", "raft") and moves < 3:
        raise CuraPlacementError("The prepared Cura plate has no verified room for its selected adhesion.")
    if adhesion in ("none", "raft") and not support_moves and moves:
        raise WorkerError("Cura returned unexpected adhesion with supports and adhesion turned off.")
    if any(count < 3 for count in walls) or set(report["deposition_moves"]) != {0}:
        raise CuraPlacementError("Cura did not produce verified T0 walls for every prepared model.")
    return walls


class CuraTowerDepositionError(WorkerError):
    """The native tower did not deposit for both logical tools."""


def audit_cura_prime_tower(path, region, *, offsets, clear_support=False):
    """Verify native tower deposition for both tools in the requested footprint."""
    from backend.core.slicer_cura_preview_contract import CURA_TOWER_DIAMETER_MM
    counts = [0, 0]
    lo, hi = [math.inf] * 2, [-math.inf] * 2

    def observe(tool, start, end):
        if tool not in (0, 1):
            raise WorkerError("Unexpected native Cura prime tower tool.")
        dx, dy = offsets[tool]
        for point in (start, end):
            for axis, value in enumerate((point[b"X"] + dx, point[b"Y"] + dy)):
                if not region[axis] - .3 <= value <= region[axis + 2] + .3:
                    raise WorkerError("Cura prime tower deposition did not match the requested position.")
                lo[axis] = min(lo[axis], value)
                hi[axis] = max(hi[axis], value)
        counts[tool] += 1
    def support(tool, start, end):
        from .cura_placed_plate import CuraTowerPlacementError

        # The planner checks model bounds only. Independently reject bases or
        # interfaces that grow out of those bounds into the tower reserve.
        points = tuple((p[b"X"] + offsets[tool][0], p[b"Y"] + offsets[tool][1]) for p in (start, end))
        if _segment_intersects_rect(*points, region):
            raise CuraTowerPlacementError("Move the Cura prime tower clear of generated supports.")

    inspect_cura_gcode_tools(path, _observe_tower=observe,
                           _support_tool=0 if clear_support else None,
                           _observe_support=support if clear_support else None)
    if min(counts) < 3:
        raise CuraTowerDepositionError("Requested Cura prime tower was not verified for both tools.")
    if any(hi[i] - lo[i] < CURA_TOWER_DIAMETER_MM - 2
           or abs(lo[i] + hi[i] - region[i] - region[i + 2]) > 2 for i in range(2)):
        raise WorkerError("Cura prime tower did not span its expected native centre and diameter.")
    return counts


class CuraSpiralPathError(WorkerError):
    """Cura did not produce one continuous rising vase perimeter."""


def audit_cura_spiral_vase(path, *, bottom_layers):
    """Verify signed Cura's positive-extrusion path, not just a setting or STL count.

    Cura can spiralize one island and leave another as a planar wall. Check
    every deposited wall for continuity across and within layers. Allow
    Cura's 0.001 mm coordinate rounding without treating short flat
    segments on a curved perimeter as another island.
    """
    if type(bottom_layers) is not int or not 1 <= bottom_layers <= 20:
        raise CuraSpiralPathError("Cura Spiral vase requires a signed solid bottom.")
    bottom_skin = False
    layer_seen = None
    tail = None
    layer_first_z = layer_last_z = None
    moves = rising = layers = 0

    def finish_layer():
        if moves < 2 or layer_last_z - layer_first_z < .001:
            raise CuraSpiralPathError("Cura produced a planar or incomplete vase perimeter.")

    def observe(tool, start, end, z, feature, layer):
        nonlocal bottom_skin, layer_seen, tail, layer_first_z, layer_last_z, moves, rising, layers
        if layer is None:
            return  # Signed start code or pre-layer adhesion.
        if tool != 0 or feature.startswith(b"SUPPORT"):
            raise CuraSpiralPathError("Cura Spiral vase cannot use support or another tool.")
        if layer < bottom_layers:
            if feature == b"SKIN":
                bottom_skin = True
            return
        if feature != b"WALL-OUTER" or (tail is not None and math.dist(start, tail) > .005):
            raise CuraSpiralPathError("Cura interrupted the single vase perimeter.")
        if layer_last_z is not None and z < layer_last_z - .001:
            raise CuraSpiralPathError("Cura lowered Z within the vase perimeter.")
        if layer_seen != layer:
            if layer_seen is not None:
                if layer != layer_seen + 1:
                    raise CuraSpiralPathError("Cura omitted a layer from the vase perimeter.")
                finish_layer()
            layer_seen = layer
            layer_first_z = layer_last_z if layer_last_z is not None else z
            moves = 0
            layers += 1
        if layer_last_z is not None and z > layer_last_z:
            rising += 1
        tail = end
        layer_last_z = z
        moves += 1

    inspect_cura_gcode_tools(path, _observe_layer_flow=observe)
    if not bottom_skin or layers < 2 or layer_seen is None or rising < 3:
        raise CuraSpiralPathError("Cura did not verify its solid bottom and continuous vase wall.")
    finish_layer()
