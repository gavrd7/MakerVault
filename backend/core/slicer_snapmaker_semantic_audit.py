"""G-code-only audit for offline Snapmaker native support/fuzzy paint.

The existing 3MF painter validates source-facet polygons and the exact U1
binary A/B checks their localized effects. Every server job must additionally
contain actual native positive-E semantic paths within its independently
positioned source model. No synthesized G-code or printer actions occur here.
"""
import io
import math
import re

from .slicer_material_gcode_audit import MaterialGcodeAuditError
from .slicer_prusa_spatial_layers import _bounds

_WORD = re.compile(r"(?:^|\s)([XYZE])\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?)",re.I)


def mixed_support_bounds(item, *, bed_width, bed_depth):
    """Resolve independent support columns for opposed horizontal ledge masks."""
    from .slicer_snapmaker_combined_audit import _polygon_bounds
    paint = item["support_paint"]
    if len(paint["regions"]) != 2 or abs(float(item.get("rotation_deg", 0))) > 1e-6:
        raise ValueError("Mixed U1 support verification needs two unrotated, separate ledge masks.")
    bounds = {}
    for region in paint["regions"]:
        isolated = {**paint, "regions": [{**region, "slot": 0}]}
        bounds[region["slot"]] = _polygon_bounds(
            {**item, "support_paint": isolated}, "support_paint",
            bed_width=bed_width, bed_depth=bed_depth)
    a, b = bounds[0], bounds[1]
    if min(a[1], b[1]) >= max(a[0], b[0]) and min(a[3], b[3]) >= max(a[2], b[2]):
        raise ValueError("Overlapping mixed U1 support columns cannot be independently verified.")
    return bounds


def audit_snapmaker_semantic_output(gcode, source, *, bed_width, bed_depth, kind):
    if (kind not in ("support_paint", "fuzzy_skin_paint") or
            not isinstance(gcode,bytes) or not 0<len(gcode)<=90*1024*1024):
        raise MaterialGcodeAuditError("Invalid native U1 semantic G-code audit.")
    try:
        xmin,xmax,ymin,ymax,zmin,zmax=_bounds(source,bed_width,bed_depth)
    except (ValueError,TypeError,OverflowError) as exc:
        raise MaterialGcodeAuditError("Native U1 semantic audit cannot position the source STL.") from exc
    if (not all(math.isfinite(v) for v in (xmin,xmax,ymin,ymax,zmin,zmax))
            or xmax-xmin<.1 or ymax-ymin<.1):
        raise MaterialGcodeAuditError("Invalid native U1 painted-source footprint.")
    xyz={"X":None,"Y":None,"Z":None}
    last_e=0.0
    absolute_e=True
    absolute_xyz=True
    feature=""
    regions = (source[0].get("support_paint") or {}).get("regions", [])
    blocker = kind == "support_paint" and regions and all(r["slot"] == 1 for r in regions)
    columns = (mixed_support_bounds(source[0], bed_width=bed_width, bed_depth=bed_depth)
               if kind == "support_paint" and {r["slot"] for r in regions} == {0, 1} else {})
    support_counts = [0, 0]
    qualified=0
    outer_moves=0
    try:
        # Keep the same transport byte cap as the worker but no arbitrary
        # G-code line-count restriction for densely painted build plates.
        for raw_line in io.BytesIO(gcode):
            if len(raw_line)>16384:
                raise MaterialGcodeAuditError("Native U1 G-code line exceeds source limits.")
            code, _, comment=raw_line.decode("utf-8").partition(";")
            note=comment.strip().lower()
            if note.startswith(("feature:","type:")):
                feature=note.partition(":")[2].strip()
            text=code.strip().upper()
            if not text:
                continue
            op=text.split(None,1)[0]
            if op in ("G90","G91"):
                absolute_xyz=(op=="G90")
                continue
            if op in ("M82","M83"):
                absolute_e=(op=="M82")
                continue
            if op not in ("G0","G00","G1","G01","G92"):
                continue
            values={k.upper():float(v) for k,v in _WORD.findall(text)}
            if any(not math.isfinite(v) for v in values.values()):
                raise MaterialGcodeAuditError("Nonfinite U1 toolpath coordinate.")
            if op=="G92":
                for key in xyz:
                    if key in values:
                        xyz[key]=values[key]
                last_e=values.get("E",last_e)
                continue
            previous=xyz.copy()
            for key in xyz:
                if key in values:
                    xyz[key]=(values[key] if absolute_xyz or previous[key] is None
                              else previous[key]+values[key])
            if "E" not in values:
                continue
            delta=values["E"]-last_e if absolute_e else values["E"]
            last_e=values["E"] if absolute_e else last_e+values["E"]
            if (op not in ("G1","G01") or delta<=1e-6 or
                    any(previous[key] is None or xyz[key] is None for key in xyz)):
                continue
            if not all((xmin-.5<=point["X"]<=xmax+.5 and
                        ymin-.5<=point["Y"]<=ymax+.5)
                       for point in (previous,xyz)):
                continue
            if not zmin-.01<=xyz["Z"]<=zmax+.5:
                continue
            xy_distance=math.hypot(xyz["X"]-previous["X"],xyz["Y"]-previous["Y"])
            if xy_distance<.001:
                continue
            if blocker:
                if feature in ("outer wall", "external perimeter"):
                    outer_moves += 1
            elif kind=="support_paint":
                if "support" in feature:
                    qualified+=1
                    for slot, (left, right, front, back, bottom, _) in columns.items():
                        if (xyz["Z"] <= bottom-.3 and
                                all(left <= p["X"] <= right and front <= p["Y"] <= back
                                    for p in (previous, xyz))):
                            support_counts[slot] += 1
            elif feature in ("outer wall","external perimeter"):
                outer_moves+=1
                if .01<=xy_distance<=1.25:
                    qualified+=1
    except UnicodeDecodeError:
        raise MaterialGcodeAuditError("Invalid Snapmaker semantic G-code encoding.") from None
    if columns and (support_counts[0] < 20 or support_counts[1] > support_counts[0]*.05):
        raise MaterialGcodeAuditError("U1 support extrusion did not follow the enforced and blocked regions.")
    if blocker:
        # A blocker covering the only overhang can legitimately remove every
        # support path. Still require real model extrusion in the source footprint.
        if outer_moves < 1:
            raise MaterialGcodeAuditError("No model walls in native U1 support-blocker output.")
        return {"native_semantic": "support_blocker", "sampled_outer_moves": outer_moves,
                "printer_submission_verified": False}
    if (qualified<20 or
            (kind=="fuzzy_skin_paint" and (outer_moves<40 or
             qualified<outer_moves*.03))):
        raise MaterialGcodeAuditError(
            "Official U1 did not deposit the requested native support/fuzzy texture on its model.")
    return {"native_semantic":kind,"positive_e_semantic_moves":qualified,
            "sampled_outer_moves":outer_moves,"printer_submission_verified":False}
