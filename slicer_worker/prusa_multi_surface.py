"""Source-authenticated, model-local multi-material surface deposition auditor.

Use one indexed triangle tree per printable ModelPart, not a full copy of
the source mesh for each swatch. Every deposited segment is attributed to
exactly one unambiguous signed finite triangle and its native tool number.
"""
import math

from .prusa_colour_gcode_audit import PAINTED_STATES
from .prusa_curved_surface import _point_triangle_dist2, _distance_bbox2
from .prusa_material_validation import PAINT
from .runner import WorkerError


def inspect_multi_surface(faces, points, tools):
    if (not isinstance(tools, (tuple,list)) or len(tools)<2 or
            len(set(tools))!=len(tools) or
            any(type(t) is not int or t not in PAINTED_STATES.values()
                for t in tools) or not 1<=len(faces)<=300000):
        raise WorkerError("Invalid native multi-swatch surface tool set.")
    labels={0,*tools}
    found={t:0 for t in tools}
    top_tools=set()
    entries=[]
    for face in faces:
        state=face.get(PAINT)
        # Native state 4 is an explicitly selected base tool (T0), not T1.
        label=0 if state in (None,"4") else PAINTED_STATES.get(state)
        if label not in labels:
            raise WorkerError("Unsigned tool on native multi-swatch source.")
        try:
            tri=tuple(points[int(face.get(k))] for k in ("v1","v2","v3"))
        except (ValueError, TypeError, IndexError, KeyError):
            raise WorkerError("Invalid signed multi-swatch triangle indices.") from None
        if (len(set(tri))!=3 or
                any(not math.isfinite(n) or abs(n)>2000 for p in tri for n in p)):
            raise WorkerError("Invalid signed native multi-swatch triangle.")
        a,b,c=tri
        e1=tuple(b[i]-a[i] for i in range(3))
        e2=tuple(c[i]-a[i] for i in range(3))
        normal=(e1[1]*e2[2]-e1[2]*e2[1],
                e1[2]*e2[0]-e1[0]*e2[2],
                e1[0]*e2[1]-e1[1]*e2[0])
        norm2=sum(v*v for v in normal)
        if norm2<1e-16:
            raise WorkerError("Degenerate native multi-swatch triangle area.")
        # A selected *upward* source facet can require top-solid material
        # evidence. A vertical painted wall cannot: native top-solid infill
        # sometimes uses its adjacent wall's tool within a plain top face.
        # Keep its surface-colour audit confined to exterior perimeters;
        # the independent typed-volume auditor checks all infill paths.
        if label in found and normal[2]>0 and normal[2]**2>.49*norm2:
            top_tools.add(label)
        bounds=tuple((min(p[axis] for p in tri), max(p[axis] for p in tri))
                     for axis in range(3))
        entries.append((label,tri,bounds))
        if label in found:
            found[label]+=1
    if any(not n for n in found.values()):
        raise WorkerError("Native multi-swatch project omitted selected facets.")

    def build(rows):
        bounds=tuple((min(e[2][a][0] for e in rows),
                      max(e[2][a][1] for e in rows)) for a in range(3))
        if len(rows)<=16:
            return bounds,None,None,tuple(rows)
        axis=max(range(3), key=lambda a:bounds[a][1]-bounds[a][0])
        rows.sort(key=lambda e:e[2][axis][0]+e[2][axis][1])
        cut=len(rows)//2
        return bounds,build(rows[:cut]),build(rows[cut:]),None
    return {"tree":build(entries),"tools":tuple(tools),
            "labels":labels,"top_tools":frozenset(top_tools)}


def classify_multi_surface(source,point,*,limit=.85,margin=.17):
    """Nearest signed 3D triangle must uniquely own the material region."""
    nearest={label:limit*limit for label in source["labels"]}
    stack=[source["tree"]]
    while stack:
        bounds,left,right,rows=stack.pop()
        if _distance_bbox2(point,bounds)>max(nearest.values()):
            continue
        if rows is None:
            stack.extend((left,right))
            continue
        for label,triangle,box in rows:
            if _distance_bbox2(point,box)>=nearest[label]:
                continue
            distance=_point_triangle_dist2(point,triangle)
            if distance<nearest[label]:
                nearest[label]=distance
    distances=sorted((math.sqrt(d),label) for label,d in nearest.items())
    if (len(distances)>1 and distances[0][0]<limit and
            distances[1][0]-distances[0][0]>=margin):
        return distances[0][1]
    return None


def audit_multi_surface_counts(counts,tools):
    """Reject missing selected extrusion and colour leakage on other facets."""
    for tool in tools:
        correct=counts[tool][tool]
        if correct<8 or any(n>max(2,correct//20)
                           for label,n in counts[tool].items() if label!=tool):
            raise WorkerError("Native multi-swatch positive-E deposition differs from signed facets: "+
                              repr({"tool":tool,"correct":correct,"regions":counts}))
    for other,regions in counts.items():
        if other not in (0,*tools) and any(n>2 for n in regions.values()):
            raise WorkerError("Unselected tool deposited on signed multi-swatch source.")
