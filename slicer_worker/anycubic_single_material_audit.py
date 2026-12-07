"""Evidence of real positive-E XY deposition in a native single-material slice.

Slicer startup, a nonempty G-code header, G1 in comments, and stationary
purging are not evidence that a printable STL was actually sliced. This
fixture-only audit is independent of an eventual printer's firmware macros.
"""
import math
import re

from .runner import WorkerError

_MOVE = re.compile(r"^G0?[01](?:\s|$)", re.I)
_AXIS = re.compile(r"(?:^|\s)([XYE])([-+]?(?:\d+(?:\.\d*)?|\.\d+))(?=\s|$)", re.I)
_LIMIT = 64 * 1024 * 1024


def verify_single_material_deposition(gcode, *, minimum_moves=12):
    if (not isinstance(gcode, bytes) or not 0 < len(gcode) <= _LIMIT
            or type(minimum_moves) is not int or not 1 <= minimum_moves <= 1000):
        raise WorkerError("Invalid single-material native G-code audit.")
    try:
        lines = gcode.decode("utf-8").splitlines()
    except UnicodeDecodeError as exc:
        raise WorkerError("Native G-code must be UTF-8.") from exc
    if len(lines) > 1_500_000:
        raise WorkerError("Native G-code exceeds audit line budget.")

    absolute_extrusion = True
    absolute_xy = True
    last_e = 0.0
    x = y = 0.0
    moves = 0
    distance = 0.0
    for raw in lines:
        line = raw.split(";", 1)[0].strip().upper()
        if not line:
            continue
        cmd = line.split(None, 1)[0]
        if cmd == "M82":
            absolute_extrusion = True
        elif cmd == "M83":
            absolute_extrusion = False
        elif cmd == "G90":
            absolute_xy = True
        elif cmd == "G91":
            absolute_xy = False
        elif cmd == "G92":
            axes = {name: float(value) for name, value in _AXIS.findall(line)}
            if not all(math.isfinite(v) for v in axes.values()):
                raise WorkerError("Invalid native G-code coordinate.")
            last_e = axes.get("E", last_e)
            x = axes.get("X", x)
            y = axes.get("Y", y)
        elif _MOVE.match(line):
            axes = {name: float(value) for name, value in _AXIS.findall(line)}
            if not all(math.isfinite(v) for v in axes.values()):
                raise WorkerError("Invalid native G-code coordinate.")
            next_x = (axes["X"] if absolute_xy else x + axes["X"]) if "X" in axes else x
            next_y = (axes["Y"] if absolute_xy else y + axes["Y"]) if "Y" in axes else y
            displacement = math.hypot(next_x-x, next_y-y)
            if "E" in axes:
                amount = axes["E"]
                emitted = amount-last_e if absolute_extrusion else amount
                if absolute_extrusion:
                    last_e = amount
                if displacement >= 0.01 and 0 < emitted < 1000:
                    moves += 1
                    distance += displacement
            x, y = next_x, next_y
    if moves < minimum_moves or distance < 1:
        raise WorkerError("Native single-material G-code lacks deposited XY toolpaths.")
    return {"deposited_xy_moves": moves, "deposited_xy_distance_mm": round(distance, 3),
            "physical_printer_verified": False}
