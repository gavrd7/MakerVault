"""Native Elegoo two-face source-local CANVAS colour acceptance.

A multicolour model can print T0/T1 successfully while painting the wrong
wall. Compare two source-identical 3MFs with paint on opposite cube faces and
require the native painted tool to migrate between the actual wall footprints.
"""
import io
import math
import re

from .runner import WorkerError

_WORD = re.compile(
    r"(?:^|\s)([XYZE])\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?)", re.I)


def count_native_painted_face_moves(gcode):
    if not isinstance(gcode, bytes) or not 0 < len(gcode) <= 90 * 1024 * 1024:
        raise WorkerError("Invalid Elegoo native painted-wall G-code.")
    # The official 20-mm source cube is at plate centre minus 35 mm in X,
    # with the front/back walls at Y=100 and Y=120 respectively.
    rects = {"front": (64., 86., 98., 103.),
             "back": (64., 86., 117., 122.)}
    counts = {"front": 0, "back": 0}
    xyz = {"X": None, "Y": None}
    absolute_xyz = absolute_e = True
    e_by_tool = {}
    tool = None
    try:
        for raw in io.BytesIO(gcode):
            if len(raw) > 16384:
                raise WorkerError("Elegoo painted-wall command exceeds line budget.")
            command = raw.decode("utf-8").partition(";")[0].strip().upper()
            if not command:
                continue
            opcode = command.split(None, 1)[0]
            if opcode in ("T0", "T1"):
                tool = int(opcode[1:])
                continue
            if opcode in ("G90", "G91"):
                absolute_xyz = opcode == "G90"
                continue
            if opcode in ("M82", "M83"):
                absolute_e = opcode == "M82"
                continue
            if opcode not in ("G0", "G00", "G1", "G01", "G92"):
                continue
            values = {key.upper(): float(value)
                      for key, value in _WORD.findall(command)}
            if any(not math.isfinite(value) for value in values.values()):
                raise WorkerError("Nonfinite native Elegoo colour toolpath.")
            if opcode == "G92":
                xyz.update({key: values[key] for key in xyz if key in values})
                if tool is not None and "E" in values:
                    e_by_tool[tool] = values["E"]
                continue
            old = xyz.copy()
            for axis in xyz:
                if axis in values:
                    xyz[axis] = (values[axis] if absolute_xyz or old[axis] is None
                                 else old[axis] + values[axis])
            if "E" not in values or tool is None:
                continue
            prior = e_by_tool.get(tool, 0.)
            extruded = values["E"] - prior if absolute_e else values["E"]
            e_by_tool[tool] = values["E"] if absolute_e else prior + values["E"]
            if (opcode not in ("G1", "G01") or tool != 1 or extruded <= 1e-6
                    or any(xyz[k] is None or old[k] is None for k in xyz)
                    or (xyz["X"] == old["X"] and xyz["Y"] == old["Y"])):
                continue
            for name, (xmin, xmax, ymin, ymax) in rects.items():
                if all(xmin <= point["X"] <= xmax and ymin <= point["Y"] <= ymax
                       for point in (xyz, old)):
                    counts[name] += 1
    except UnicodeDecodeError as exc:
        raise WorkerError("Invalid native Elegoo colour G-code encoding.") from exc
    return counts


def verify_native_paint_face_swap(front_gcode, back_gcode):
    before = count_native_painted_face_moves(front_gcode)
    after = count_native_painted_face_moves(back_gcode)
    if (before["front"] < 20 or after["back"] < 20
            or before["back"] > max(5, before["front"] // 10)
            or after["front"] > max(5, after["back"] // 10)):
        raise WorkerError(
            "Official Elegoo CANVAS painted tool did not follow the source-local front/back facet swap.")
    return {"front_painted": before, "back_painted": after,
            "native_face_tool_assignment_verified": True,
            "printer_hardware_verified": False}
