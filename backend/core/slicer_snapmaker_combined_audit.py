"""Offline source-local dual support/fuzzy acceptance for official Snapmaker U1.

This is the source-verified extension of MakerVault's existing 3MF semantic
painter, not a substitute slicer. The pinned v2.4.1 binary separately proved
native manual supports beneath an annotated down-facing ledge and selective
short fuzzy outer walls on a disjoint vertical face in the SAME project.
Each production G-code job must exhibit both effects in its actual annotated
source regions, not merely contain suitable role comments elsewhere.
"""
import io
import math
import re

from .slicer_material_gcode_audit import MaterialGcodeAuditError
from .slicer_support_painting import validate_support_paint
from .slicer_semantic_painting import validate_semantic_paint

_WORD = re.compile(
    r"(?:^|\s)([XYZE])\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?)",
    re.I,
)


def _polygon_bounds(item, key, *, bed_width, bed_depth):
    """Require one bounded V2 polygon region in the original source axes."""
    try:
        validated = (validate_support_paint(item[key]) if key == "support_paint"
                     else validate_semantic_paint(item[key], "fuzzy"))
        if validated["version"] != 2 or len(validated["regions"]) != 1:
            raise ValueError()
        region = validated["regions"][0]
        if region["slot"] != 0 or not 1 <= len(region["patches"]) <= 12:
            raise ValueError()
        axis = [[], [], []]
        for patch in region["patches"]:
            for point in patch["polygon"]:
                if len(point) != 3:
                    raise ValueError()
                for n, value in enumerate(point):
                    if not math.isfinite(float(value)) or abs(float(value)) > 2000:
                        raise ValueError()
                    axis[n].append(float(value))
        if len(axis[0]) < 3:
            raise ValueError()
        dx, dy, dz = (max(v)-min(v) for v in axis)
        if key == "support_paint":
            # A single physical downward-facing horizontal patch, not an
            # arbitrary side wall mistakenly interpreted as manual support.
            if dz > .05 or dx < 3 or dy < 3:
                raise ValueError()
        else:
            # One or two native vertical side triangles; do not classify
            # top skin or a flat polygon as selective wall fuzzy.
            if dz < 3 or max(dx,dy) < 3 or min(dx,dy) > .05:
                raise ValueError()
        return (
            min(axis[0])+bed_width/2+float(item.get("x_mm",0)),
            max(axis[0])+bed_width/2+float(item.get("x_mm",0)),
            min(axis[1])+bed_depth/2+float(item.get("y_mm",0)),
            max(axis[1])+bed_depth/2+float(item.get("y_mm",0)),
            min(axis[2]),max(axis[2]),
        )
    except (ValueError,KeyError,TypeError,OverflowError,AttributeError) as exc:
        raise MaterialGcodeAuditError(
            "Native U1 combined support/fuzzy requires V2 disjoint source patches."
        ) from exc


def audit_snapmaker_support_fuzzy(gcode, source, *, bed_width, bed_depth):
    """Count only positive-E native support and tiny outer-wall paths."""
    if (not isinstance(gcode,bytes) or not 0<len(gcode)<=90*1024*1024
            or not isinstance(source,tuple) or len(source)!=2):
        raise MaterialGcodeAuditError("Invalid U1 support/fuzzy model-region audit.")
    item,_mesh=source
    if not isinstance(item,dict):
        raise MaterialGcodeAuditError("Invalid U1 combined source.")
    try:
        if (not math.isfinite(float(item.get("rotation_deg",0))) or
                abs(float(item.get("z_mm",0)))>.000001 or
                abs(float(item.get("scale_percent",100))-100)>.000001 or
                any(abs(float(v))>.000001
                    for v in item.get("rotation_xyz_deg",[0,0])) or
                any(abs(float(v)-100)>.000001
                    for v in item.get("scale_xyz_percent",[100,100,100]))):
            raise ValueError()
    except (ValueError,TypeError,OverflowError):
        raise MaterialGcodeAuditError(
            "Native U1 combined semantic effect requires upright unscaled model."
        ) from None
    # Evaluate deposition in the same local XY axes as the original facet masks.
    angle = math.radians(float(item.get("rotation_deg", 0)))
    cx, cy = bed_width/2+float(item.get("x_mm", 0)), bed_depth/2+float(item.get("y_mm", 0))
    cosine, sine = math.cos(angle), math.sin(angle)
    def local(point):
        dx, dy = point["X"]-cx, point["Y"]-cy
        return {"X":cx+cosine*dx+sine*dy, "Y":cy-sine*dx+cosine*dy}
    support=_polygon_bounds(item,"support_paint",bed_width=bed_width,bed_depth=bed_depth)
    fuzzy=_polygon_bounds(item,"fuzzy_skin_paint",bed_width=bed_width,bed_depth=bed_depth)
    if (not all(math.isfinite(v) for v in support+fuzzy) or
            (support[4] > fuzzy[5]+1 or fuzzy[4] < support[4]-.5)):
        raise MaterialGcodeAuditError("Unqualified native U1 support/fuzzy facet geometry.")
    xyz={"X":None,"Y":None,"Z":None}
    last_e=0.
    absolute_e=absolute_xyz=True
    feature=""
    support_moves=fuzzy_moves=0
    try:
        for line in io.BytesIO(gcode):
            if len(line)>16384:
                raise MaterialGcodeAuditError("U1 combined native G-code exceeds bounds.")
            instruction,_,comment=line.decode("utf-8").partition(";")
            comment=comment.strip().lower()
            if comment.startswith(("feature:","type:")):
                feature=comment.partition(":")[2].strip()
            text=instruction.strip().upper()
            if not text:
                continue
            op=text.split(None,1)[0]
            if op in ("G90","G91"):
                absolute_xyz=op=="G90"
                continue
            if op in ("M82","M83"):
                absolute_e=op=="M82"
                continue
            if op not in ("G0","G00","G1","G01","G92"):
                continue
            values={k.upper():float(v) for k,v in _WORD.findall(text)}
            if any(not math.isfinite(v) for v in values.values()):
                raise MaterialGcodeAuditError("Nonfinite native U1 semantic G-code coordinate.")
            if op=="G92":
                xyz.update({k:v for k,v in values.items() if k in xyz})
                last_e=values.get("E",last_e)
                continue
            prev=xyz.copy()
            for axis in xyz:
                if axis in values:
                    xyz[axis] = (values[axis] if absolute_xyz or prev[axis] is None
                                 else prev[axis]+values[axis])
            if "E" not in values:
                continue
            delta=values["E"]-last_e if absolute_e else values["E"]
            last_e=values["E"] if absolute_e else last_e+values["E"]
            if (op not in ("G1","G01") or delta<=1e-6 or
                    any(prev[k] is None or xyz[k] is None for k in xyz)):
                continue
            distance=math.hypot(xyz["X"]-prev["X"],xyz["Y"]-prev["Y"])
            if distance<.01:
                continue
            if "support" in feature and (
                    all(support[0]-1.5<=p["X"]<=support[1]+1.5 and
                        support[2]-1.5<=p["Y"]<=support[3]+1.5
                        for p in (local(prev),local(xyz))) and
                    0<=xyz["Z"]<=support[4]-.3):
                support_moves+=1
            if (feature in ("outer wall","external perimeter") and
                    distance<=1.25 and
                    all(fuzzy[0]-1.2<=p["X"]<=fuzzy[1]+1.2 and
                        fuzzy[2]-1.2<=p["Y"]<=fuzzy[3]+1.2
                        for p in (local(prev),local(xyz))) and
                    fuzzy[4]+.3<=xyz["Z"]<=fuzzy[5]-.3):
                fuzzy_moves+=1
    except UnicodeDecodeError:
        raise MaterialGcodeAuditError("Invalid native U1 semantic G-code text.") from None
    if support_moves<20 or fuzzy_moves<80:
        raise MaterialGcodeAuditError(
            "Native U1 did not retain BOTH painted supports and fuzzy skin "
            "on the requested source regions.")
    return {"native_semantic":"support_fuzzy",
            "localized_support_positive_e_moves":support_moves,
            "localized_fuzzy_short_outer_e_moves":fuzzy_moves,
            "printer_submission_verified":False}
