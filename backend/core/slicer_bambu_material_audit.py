"""Check model-local Bambu AMS outer-wall tool use before storing a slice."""

import io
import json
import math
import re

from .slicer_prusa_spatial_layers import _bounds
from .slicer_profiles import SlicerProfileError

_WORD = re.compile(rb"(?:^|\s)([XYZE])([-+]?(?:\d+(?:\.\d*)?|\.\d+))(?=\s|$)")
_TOOL = re.compile(rb"(?:T([0-9]{1,2})|M621\s+S([0-9]{1,2})A)(?:\s|$)")
_WALLS = {b"outer wall", b"external perimeter", b"overhang wall"}
_MOVES = {b"G0", b"G00", b"G1", b"G01", b"G2", b"G02", b"G3", b"G03"}


def audit_bambu_assigned_walls(gcode, sources, tools, *, printer, bed_width, bed_depth):
    """Match positive exterior extrusion to unambiguous source footprints.

    Ignore prime-tower and purge/brush commands. The Bambu firmware startup
    can load the first AMS slot via M621 rather than an ordinary T command;
    calibration tokens such as T1000 are not filament assignments.
    """
    try:
        native = json.loads(printer)
        offset = native.get("extruder_offset", ["0x0"])
        if isinstance(offset, str):
            offset = [offset]
        if not isinstance(offset, list) or len(offset) != 1:
            raise ValueError
        dx, dy = (float(v) for v in offset[0].split("x"))
        if not all(math.isfinite(v) and abs(v) <= 200 for v in (dx, dy)):
            raise ValueError
        bounds = [_bounds(source, bed_width, bed_depth) for source in sources]
    except (ValueError, TypeError, AttributeError, OverflowError) as exc:
        raise SlicerProfileError("Bambu assigned-model coordinates could not be verified.") from exc
    if not isinstance(gcode, bytes) or len(bounds) != len(tools) or not 2 <= len(tools) <= 200:
        raise SlicerProfileError("Invalid Bambu assigned-model audit input.")
    tool = None
    xyz = [None, None, None]
    last_e = 0.0
    relative_xyz = relative_e = False
    role = b""
    deposits = [0] * len(bounds)
    for raw in io.BytesIO(gcode):
        code, _, comment = raw.partition(b";")
        note = comment.strip().lower()
        if note.startswith((b"type:", b"feature:")):
            role = note.partition(b":")[2].strip()
        code = code.strip().upper()
        if not code:
            continue
        matched = _TOOL.fullmatch(code)
        if matched:
            tool = int(matched[1] or matched[2])
            continue
        command = code.split(None, 1)[0]
        if command in (b"G90", b"G91"):
            relative_xyz = command == b"G91"
        elif command in (b"M82", b"M83"):
            relative_e = command == b"M83"
        elif command in _MOVES or command == b"G92":
            axes = {k: float(v) for k, v in _WORD.findall(code)}
            if any(not math.isfinite(v) for v in axes.values()):
                raise SlicerProfileError("Invalid Bambu native extrusion coordinates.")
            previous = xyz[:]
            for i, axis in enumerate((b"X", b"Y", b"Z")):
                if axis in axes:
                    xyz[i] = (previous[i] or 0) + axes[axis] if relative_xyz and command != b"G92" else axes[axis]
            if b"E" not in axes:
                continue
            extrusion = axes[b"E"] - (0 if relative_e else last_e)
            if not relative_e or command == b"G92":
                last_e = axes[b"E"]
            if (command == b"G92" or role not in _WALLS or extrusion <= 1e-6
                    or None in previous or None in xyz or xyz[:2] == previous[:2]):
                continue
            matches = [
                i for i, (x1, x2, y1, y2, z1, z2) in enumerate(bounds)
                if z1 - .3 <= xyz[2] <= z2 + .3
                and all(x1 - .4 <= x + dx <= x2 + .4 and y1 - .4 <= y + dy <= y2 + .4
                        for x, y, _z in (previous, xyz))
            ]
            if len(matches) != 1:
                continue
            i = matches[0]
            if tool != tools[i]:
                raise SlicerProfileError(
                    "Bambu used the wrong filament on an assigned model wall. No G-code was saved.")
            deposits[i] += 1
    if not all(deposits):
        raise SlicerProfileError("Bambu output did not verify every assigned model's wall placement and filament.")
    return deposits
