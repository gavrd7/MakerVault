"""Audit first outer-wall extrusion by layer on a selected vertical U1 face."""
import io
import math
import re

from .slicer_material_gcode_audit import MaterialGcodeAuditError
from .slicer_prusa_seam_audit import prusa_qualified_seam_direction
from .slicer_prusa_spatial_layers import _bounds

_WORD = re.compile(r"(?:^|\s)([XYZE])\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?)", re.I)


def audit_snapmaker_seam(gcode, source, *, bed_width, bed_depth, base_tool=None):
    """Check the base material perimeter on multi-tool jobs. Other colours can have independent seams."""
    if not isinstance(source, tuple) or len(source) != 2:
        raise MaterialGcodeAuditError("Invalid Snapmaker seam source model.")
    item, _mesh = source
    try:
        paint, direction = prusa_qualified_seam_direction(item, allow_blocker=True, allow_colour=base_tool is not None)
        blocker = paint["regions"][0]["slot"] == 1
        xmin, xmax, ymin, ymax, zmin, zmax = _bounds(
            source, bed_width, bed_depth)
    except (ValueError, TypeError, KeyError, OverflowError) as exc:
        raise MaterialGcodeAuditError(
            "Snapmaker native seam needs an upright, fingerprinted vertical wall."
        ) from exc
    if (not isinstance(gcode, bytes) or not 0 < len(gcode) <= 90*1024*1024
            or not all(math.isfinite(v) for v in
                       (xmin,xmax,ymin,ymax,zmin,zmax))
            or (xmax-xmin if direction in ("left", "right") else ymax-ymin) < 4 or zmax-zmin < 8):
        raise MaterialGcodeAuditError("Invalid native U1 seam source bounds.")
    xyz = {"X":None, "Y":None, "Z":None}
    active_tool = None
    prev_e = 0.
    abs_e, abs_xyz = True, True
    role = ""
    first_by_layer = {}
    try:
        for idx, raw in enumerate(io.BytesIO(gcode)):
            if idx >= 2_000_000 or len(raw) > 16384:
                raise MaterialGcodeAuditError("Native seam G-code audit exceeds bounds.")
            instruction, _, annotation = raw.decode("utf-8").partition(";")
            note = annotation.strip().lower()
            if note.startswith(("feature:", "type:")):
                role = note.partition(":")[2].strip()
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
                    not xmin-.5 <= xyz["X"] <= xmax+.5 or
                    not ymin-.5 <= xyz["Y"] <= ymax+.5 or
                    math.hypot(xyz["X"]-previous["X"],
                               xyz["Y"]-previous["Y"]) < .001):
                continue
            layer = round(xyz["Z"], 3)
            if layer not in first_by_layer:
                axis = "Y" if direction in ("front", "back") else "X"
                first_by_layer[layer] = (previous[axis] + xyz[axis]) / 2
    except UnicodeDecodeError:
        raise MaterialGcodeAuditError("Invalid native U1 seam G-code text.") from None
    sampled = len(first_by_layer)
    edge = {"front": ymin, "back": ymax, "left": xmin, "right": xmax}[direction]
    matches = sum(abs(value - edge) <= 1.5 for value in first_by_layer.values())
    if blocker and (sampled < 35 or matches > sampled * .20):
        raise MaterialGcodeAuditError("Native U1 seam starts remain on the blocked face.")
    if not blocker and (sampled < 35 or matches < math.ceil(sampled*.80)):
        raise MaterialGcodeAuditError(
            f"Native U1 {direction} seam enforcer did not move external-wall starts "
            "onto the painted model face.")
    return {"native_seam":direction, "sampled_layers":sampled,
            f"{direction}_external_wall_starts":matches,
            "printer_submission_verified":False}
