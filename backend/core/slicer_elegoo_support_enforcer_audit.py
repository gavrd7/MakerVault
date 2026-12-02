"""Source-local G-code audit for Elegoo native manual support enforcers.

Count actual positive-E support lines strictly beneath user-painted horizontal
source facets. Neither generated supports elsewhere on the plate nor a tool
selection/purge tower can stand in for an enforcer. The unchanged native
Elegoo CLI remains responsible for generating every toolpath.
"""
import io
import math

from .slicer_elegoo_support_blocker_audit import _blocked_columns, _GRID, _WORD
from .slicer_material_gcode_audit import MaterialGcodeAuditError
from .slicer_prusa_spatial_layers import _bounds


def audit_elegoo_support_enforcer(gcode, source, *, bed_width, bed_depth,\n                                  nozzle_xy_offset=(0.0, 0.0)):
    if (not isinstance(gcode, bytes) or not 0 < len(gcode) <= 90 * 1024 * 1024
            or not isinstance(source, tuple) or len(source) != 2
            or not isinstance(source[0], dict) or not isinstance(source[1], bytes)):
        raise MaterialGcodeAuditError("Invalid Elegoo support-enforcer audit request.")
    if (not isinstance(nozzle_xy_offset, tuple) or len(nozzle_xy_offset) != 2\n            or any(type(v) not in (int, float) or not math.isfinite(v)\n                   or abs(v) > 25 for v in nozzle_xy_offset)):\n        raise MaterialGcodeAuditError("Invalid native support nozzle offset.")\n    try:\n        columns = _blocked_columns(source, bed_width, bed_depth, slot=0)
        xmin, xmax, ymin, ymax, zmin, zmax = _bounds(source, bed_width, bed_depth)
    except (TypeError, ValueError, OverflowError, KeyError) as exc:
        raise MaterialGcodeAuditError(
            "Invalid Elegoo support-enforcer source geometry.") from exc
    xyz = {"X": None, "Y": None, "Z": None}
    abs_xyz = abs_e = True
    e_by_tool = {}
    active_tool = 0
    role = ""
    painted_support_moves = model_wall_moves = 0
    try:
        for raw in io.BytesIO(gcode):
            if len(raw) > 16384:
                raise MaterialGcodeAuditError("Elegoo support-enforcer G-code line exceeds bounds.")
            line, _, note = raw.decode("utf-8").partition(";")
            note = note.strip().lower()
            if note.startswith(("feature:", "type:")):
                role = note.partition(":")[2].strip()
            code = line.strip().upper()
            if not code:
                continue
            op = code.split(None, 1)[0]
            if op.startswith("T") and op[1:].isdigit():
                active_tool = int(op[1:])
                continue
            if op in ("G90", "G91"):
                abs_xyz = op == "G90"
                continue
            if op in ("M82", "M83"):
                abs_e = op == "M82"
                continue
            if op not in ("G0", "G00", "G1", "G01", "G92"):
                continue
            values = {key: float(value) for key, value in _WORD.findall(code)}
            if any(not math.isfinite(value) for value in values.values()):
                raise MaterialGcodeAuditError("Nonfinite Elegoo support-enforcer G-code coordinate.")
            if op == "G92":
                xyz.update({key: values[key] for key in xyz if key in values})
                if "E" in values:
                    e_by_tool[active_tool] = values["E"]
                continue
            old = xyz.copy()
            for key in xyz:
                if key in values:
                    xyz[key] = values[key] if abs_xyz or old[key] is None else old[key] + values[key]
            if "E" not in values:
                continue
            previous_e = e_by_tool.get(active_tool, 0.0)
            delta = values["E"] - previous_e if abs_e else values["E"]
            e_by_tool[active_tool] = values["E"] if abs_e else previous_e + values["E"]
            if (op not in ("G1", "G01") or delta <= 1e-6
                    or any(old[key] is None or xyz[key] is None for key in xyz)
                    or old["X"] == xyz["X"] and old["Y"] == xyz["Y"]):
                continue
            # The official CC2 profile may encode G-code carriage positions\n            # rather than deposited nozzle coordinates. Convert both segment\n            # endpoints before comparing with the original painted polygons.\n            old_x, old_y = old["X"] + nozzle_xy_offset[0], old["Y"] + nozzle_xy_offset[1]\n            new_x, new_y = xyz["X"] + nozzle_xy_offset[0], xyz["Y"] + nozzle_xy_offset[1]\n            if (role in ("outer wall", "external perimeter")
                    and xmin - .5 <= new_x <= xmax + .5
                    and ymin - .5 <= new_y <= ymax + .5
                    and zmin <= xyz["Z"] <= zmax + .5):
                model_wall_moves += 1
            if "support" not in role:
                continue
            mx = (old_x + new_x) / 2
            my = (old_y + new_y) / 2
            if not zmin <= xyz["Z"] <= zmax:
                continue
            bucket = columns.get((math.floor(mx / _GRID), math.floor(my / _GRID)), ())
            if any(left <= mx <= right and front <= my <= back
                   and zmin <= xyz["Z"] < ceiling
                   and left <= old_x <= right and front <= old_y <= back
                   and left <= new_x <= right and front <= new_y <= back
                   for left, right, front, back, ceiling in bucket):
                painted_support_moves += 1
    except UnicodeDecodeError:
        raise MaterialGcodeAuditError("Invalid Elegoo support-enforcer G-code encoding.") from None
    if painted_support_moves < 20 or model_wall_moves < 20:
        raise MaterialGcodeAuditError(
            "Native Elegoo manual support did not deposit under the painted source underside.")
    return {
        "native_support_enforcer": True,
        "painted_underside_support_e_moves": painted_support_moves,
        "source_model_outer_wall_moves": model_wall_moves,
        "printer_submission_verified": False,
    }
