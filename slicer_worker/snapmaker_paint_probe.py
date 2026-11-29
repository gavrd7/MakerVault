"""Strict G-code deposition evidence for the MakerVault U1 painted-cube fixture.

This audits native T0..Tn positive-E XY movement *inside one model*, not
purge-tower changes or the existence of metadata. It does not prove physical
colour boundaries or firmware handling and does not enable print submission.
"""
import re

from .runner import WorkerError
from .material_gcode_audit import TOOL, MOVE, E_AXIS


_COORD = re.compile(r"(?:^|\\s)([XY])([-+]?(?:\\d+(?:\\.\\d*)?|\\.\\d+))(?=\\s|$)")


def verify_native_painted_cube(raw_gcode, tool_count):
    if type(tool_count) is not int or tool_count not in (2, 4):
        raise WorkerError("Invalid U1 painted native tool-count fixture.")
    if (not isinstance(raw_gcode, bytes) or
            not 0 < len(raw_gcode) <= 64 * 1024 * 1024):
        raise WorkerError("Invalid U1 painted native G-code.")
    try:
        lines = raw_gcode.decode("utf-8").splitlines()
    except UnicodeDecodeError as exc:
        raise WorkerError("Native U1 paint G-code must be UTF-8.") from exc
    active = None
    x = y = 0.0
    absolute_e = absolute_xyz = True
    previous = {}
    hits = {i: 0 for i in range(tool_count)}
    for raw in lines:
        code = raw.partition(";", 1)[0].strip().upper()
        selection = TOOL.fullmatch(code)
        if selection:
            active = int(selection.group(1))
            continue
        command = code.split(None, 1)[0] if code else ""
        if command == "G90":
            absolute_xyz = True
        elif command == "G91":
            absolute_xyz = False
        elif command == "M82":
            absolute_e = True
        elif command == "M83":
            absolute_e = False
        elif command == "G92":
            xy = {name: float(value) for name, value in _COORD.findall(code)}
            x, y = xy.get("X", x), xy.get("Y", y)
            if active is not None:
                match = E_AXIS.search(code)
                if match:
                    previous[active] = float(match.group(1))
        elif MOVE.match(code):
            xy = {name: float(value) for name, value in _COORD.findall(code)}
            old_x, old_y = x, y
            x = (xy["X"] if absolute_xyz else old_x + xy["X"]) if "X" in xy else old_x
            y = (xy["Y"] if absolute_xyz else old_y + xy["Y"]) if "Y" in xy else old_y
            extrusion = E_AXIS.search(code)
            if extrusion is None or active not in hits or not xy:
                continue
            value = float(extrusion.group(1))
            before = previous.get(active, 0)
            depositing = value > (before + 1e-6 if absolute_e else 1e-6)
            if absolute_e:
                previous[active] = value
            # This is the bounded 20 mm cube centred at X=75, Y=110,
            # not the toolchange tower. Both endpoints must be in the cube
            # to exclude a travel crossing the footprint.
            if depositing and all(
                64 <= vx <= 86 and 99 <= vy <= 121
                for vx, vy in ((old_x, old_y), (x, y))
            ):
                hits[active] += 1
    if any(hits[i] < 20 for i in range(tool_count)):
        raise WorkerError(
            "U1 painted native fork lacks substantial model-region extrusion from every requested tool."
        )
    return {"u1_painted_model_tool_moves": hits,
            "painted_native_tools": list(hits)}
