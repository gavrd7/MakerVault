"""Auditable native Elegoo support blockers using source-facet coordinates.

Only actual positive-E support paths below the user-painted underside are
checked. This is a G-code exclusion test, not a firmware or print-quality
claim; the native CLI still owns support generation.
"""
import io
import math
import re
from collections import defaultdict

from .slicer_material_gcode_audit import MaterialGcodeAuditError
from .slicer_plate_3mf import _transform
from .slicer_prusa_spatial_layers import _bounds
from .slicer_support_painting import validate_support_paint

_WORD = re.compile(
    r"(?:^|\s)([XYZE])\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?)",
    re.I,
)
_GRID = 8.0
_MAX_BUCKET_ENTRIES = 750_000


def _blocked_columns(source, width, depth, *, slot=1):
    item, _raw = source
    paint = validate_support_paint(item.get("support_paint"))
    if paint["version"] != 2 or not paint["regions"] or any(
            region["slot"] != slot for region in paint["regions"]):
        raise MaterialGcodeAuditError("Elegoo support-region audit needs one V2 paint mode.")
    values = [float(value) for value in _transform(item, width / 2, depth / 2).split()]
    if len(values) != 12 or not all(map(math.isfinite, values)):
        raise MaterialGcodeAuditError("Invalid native Elegoo painted source transform.")
    buckets = defaultdict(list)
    total = 0
    for region in paint["regions"]:
        for patch in region["patches"]:
            world = [
                tuple(values[9 + k] + sum(values[3*j + k] * p[j] for j in range(3))
                      for k in range(3))
                for p in patch["polygon"]
            ]
            if not all(math.isfinite(value) for p in world for value in p):
                raise MaterialGcodeAuditError("Nonfinite native Elegoo support paint coordinates.")
            xs, ys, zs = ([point[axis] for point in world] for axis in range(3))
            if max(zs) - min(zs) > 0.05:
                raise MaterialGcodeAuditError("Elegoo support blockers require a horizontal underside.")
            xmin, xmax, ymin, ymax = min(xs), max(xs), min(ys), max(ys)
            zlimit = min(zs) - 0.3
            # A thin painted strip has no independently observable interior
            # support column; don't certify a physical suppression from it.
            if xmax - xmin < 0.8 or ymax - ymin < 0.8 or zlimit < 0.3:
                raise MaterialGcodeAuditError("Native support blocker is too small to audit.")
            rect = (xmin + .25, xmax - .25, ymin + .25, ymax - .25, zlimit)
            for cell_x in range(math.floor(xmin / _GRID), math.floor(xmax / _GRID) + 1):
                for cell_y in range(math.floor(ymin / _GRID), math.floor(ymax / _GRID) + 1):
                    buckets[(cell_x, cell_y)].append(rect)
                    total += 1
                    if total > _MAX_BUCKET_ENTRIES:
                        raise MaterialGcodeAuditError("Elegoo support blocker exceeds spatial audit budget.")
    return buckets


def audit_elegoo_support_blocker(gcode, source, *, bed_width, bed_depth):
    if (not isinstance(gcode, bytes) or not 0 < len(gcode) <= 90 * 1024 * 1024
            or not isinstance(source, tuple) or len(source) != 2
            or not isinstance(source[0], dict) or not isinstance(source[1], bytes)):
        raise MaterialGcodeAuditError("Invalid native Elegoo support blocker audit request.")
    try:
        buckets = _blocked_columns(source, bed_width, bed_depth)
        xmin, xmax, ymin, ymax, zmin, zmax = _bounds(source, bed_width, bed_depth)
    except (TypeError, ValueError, OverflowError, KeyError) as exc:
        raise MaterialGcodeAuditError("Invalid native Elegoo blocker source geometry.") from exc
    xyz = {"X": None, "Y": None, "Z": None}
    absolute_xyz = absolute_e = True
    last_e = 0.0
    role = ""
    blocked_support = 0
    model_paths = 0
    try:
        for line in io.BytesIO(gcode):
            if len(line) > 16384:
                raise MaterialGcodeAuditError("Native support blocker G-code line exceeds bounds.")
            command, _, comment = line.decode("utf-8").partition(";")
            note = comment.strip().lower()
            if note.startswith(("feature:", "type:")):
                role = note.partition(":")[2].strip()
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
                raise MaterialGcodeAuditError("Nonfinite native Elegoo support path.")
            if op == "G92":
                xyz.update({key: values[key] for key in xyz if key in values})
                last_e = values.get("E", last_e)
                continue
            previous = xyz.copy()
            for key in xyz:
                if key in values:
                    xyz[key] = values[key] if absolute_xyz or previous[key] is None else previous[key] + values[key]
            if "E" not in values:
                continue
            delta = values["E"] - last_e if absolute_e else values["E"]
            last_e = values["E"] if absolute_e else last_e + values["E"]
            if (op not in ("G1", "G01") or delta <= 1e-6
                    or any(previous[k] is None or xyz[k] is None for k in xyz)
                    or previous["X"] == xyz["X"] and previous["Y"] == xyz["Y"]):
                continue
            x = (previous["X"] + xyz["X"]) / 2
            y = (previous["Y"] + xyz["Y"]) / 2
            z = xyz["Z"]
            if ("support" in role and z >= zmin
                    and (cell := buckets.get((math.floor(x / _GRID), math.floor(y / _GRID))))):
                if any(left <= x <= right and front <= y <= back and z < ceiling
                       for left, right, front, back, ceiling in cell):
                    blocked_support += 1
            if (xmin - .5 <= x <= xmax + .5 and ymin - .5 <= y <= ymax + .5
                    and zmin <= z <= zmax + .5 and role in ("outer wall", "external perimeter")):
                model_paths += 1
    except UnicodeDecodeError:
        raise MaterialGcodeAuditError("Invalid native Elegoo support-blocker G-code encoding.") from None
    if blocked_support:
        raise MaterialGcodeAuditError(
            "Native Elegoo support deposition remains beneath a blocked source region.")
    if model_paths < 20:
        raise MaterialGcodeAuditError(
            "Elegoo support-blocker G-code lacks sufficient deposited model walls.")
    return {
        "native_support_blocker": True,
        "support_moves_beneath_blocked_source": 0,
        "source_model_outer_wall_moves": model_paths,
        "printer_submission_verified": False,
    }
