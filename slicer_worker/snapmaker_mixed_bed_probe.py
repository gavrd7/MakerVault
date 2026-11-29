"""Offline native U1 heterogeneous build-plate proof, not printer certification."""
import math
import re

from .runner import WorkerError
from .material_gcode_audit import MOVE, E_AXIS

# Fixture-only positions, not a production printer or plate restriction.
POSITIONS = tuple((x, y) for y in (-72, -24, 24, 72)
                  for x in (-85, -51, -17, 17, 51, 85))

_WORD=re.compile(r"(?:^|\s)([XY])([-+]?(?:\d+(?:\.\d*)?|\.\d+))(?=\s|$)")


def verify_native_mixed_bed(gcode):
    """Require actual positive-E movement inside all source footprints.

    The fixture uses three different source STL meshes at independently
    fixed 3MF object transforms; G-code existence or one central object
    never qualifies an entire plate.
    """
    if not isinstance(gcode,bytes) or not 0<len(gcode)<=90*1024*1024:
        raise WorkerError("Invalid native U1 heterogeneous plate G-code.")
    centres=[(110+x,110+y) for x,y in POSITIONS]
    counts=[0]*len(centres)
    x=y=e=0.
    absolute_e=absolute_xyz=True
    try:
        lines=gcode.decode("utf-8").splitlines()
    except UnicodeDecodeError as exc:
        raise WorkerError("Invalid native U1 mixed-plate text.") from exc
    if len(lines)>2_000_000:
        raise WorkerError("Native U1 mixed-plate probe exceeds line budget.")
    for line in lines:
        code=line.partition(";")[0].strip().upper()
        if len(code)>16384:
            raise WorkerError("Native U1 mixed-bed G-code line too large.")
        if not code:
            continue
        command=code.split(None,1)[0]
        if command=="G90":
            absolute_xyz=True
            continue
        if command=="G91":
            absolute_xyz=False
            continue
        if command=="M82":
            absolute_e=True
            continue
        if command=="M83":
            absolute_e=False
            continue
        if command=="G92":
            xy={key:float(value) for key,value in _WORD.findall(code)}
            x=xy.get("X",x)
            y=xy.get("Y",y)
            match=E_AXIS.search(code)
            if match:
                e=float(match.group(1))
            continue
        if not MOVE.match(code):
            continue
        # G0 travel commands may carry E for calibration/retraction, but
        # they cannot establish actual deposited source material.
        xy={key:float(value) for key,value in _WORD.findall(code)}
        old_x,old_y=x,y
        x=(xy["X"] if absolute_xyz else x+xy["X"]) if "X" in xy else x
        y=(xy["Y"] if absolute_xyz else y+xy["Y"]) if "Y" in xy else y
        if not all(math.isfinite(v) for v in (x,y,e)):
            raise WorkerError("Native U1 mixed plate contains nonfinite coordinates.")
        match=E_AXIS.search(code)
        if match is None:
            continue
        value=float(match.group(1))
        if not math.isfinite(value):
            raise WorkerError("Native U1 mixed bed has invalid extrusion.")
        positive=(value-e if absolute_e else value)>1e-6
        e=value if absolute_e else e+value
        if command not in ("G1", "G01") or not positive or (x==old_x and y==old_y):
            continue
        for i,(cx,cy) in enumerate(centres):
            if (all(cx-11<=vx<=cx+11 and cy-11<=vy<=cy+11
                    for vx,vy in ((old_x,old_y),(x,y)))):
                counts[i]+=1
                break
    if any(value<20 for value in counts):
        raise WorkerError("Official U1 omitted real native extrusion from heterogeneous plate objects.")
    return {"native_mixed_bed":True,"source_objects":len(centres),
            "distinct_mesh_types":3,
            "positive_e_moves_per_source":counts,
            "printer_submission_verified":False}
