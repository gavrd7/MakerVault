"""Model-local multi-tool finite-facet classification for Prusa native paint."""
import math
from .prusa_curved_surface import _surface_tree, _near_signed_faces
from .prusa_colour_gcode_audit import PAINTED_STATES
from .prusa_material_validation import PAINT
from .runner import WorkerError


def inspect_multi_surface(faces, points, tools):
    """Build signed one-versus-rest spatial indexes for every assigned tool."""
    groups={t:[] for t in (0,*tools)}
    if not 1<=len(faces)<=300000:
        raise WorkerError("Native multi-swatch surface exceeds audit budget.")
    for face in faces:
        state=face.get(PAINT)
        label=0 if state is None or state=="4" else PAINTED_STATES.get(state)
        if label not in groups:
            raise WorkerError("Unexpected signed native surface tool.")
        tri=tuple(points[int(face.get(k))] for k in ("v1","v2","v3"))
        if any(not math.isfinite(n) for p in tri for n in p):
            raise WorkerError("Nonfinite native multi-swatch triangle.")
        groups[label].append(tri)
    if any(not groups[t] for t in tools):
        raise WorkerError("Native multi-swatch source omitted requested facets.")
    return {t:_surface_tree(groups[t],[
        face for other, group in groups.items() if other!=t for face in group])
        for t in groups if groups[t]}


def classify_multi_surface(indexes, midpoint):
    candidates=[]
    for label, tree in indexes.items():
        other, own=_near_signed_faces(tree,midpoint)
        if own<=.85 and other-own>=.17:
            candidates.append(label)
    return candidates[0] if len(candidates)==1 else None


def audit_multi_surface_counts(counts, tools):
    for tool in tools:
        correct=counts[tool][tool]
        if correct<8 or any(n>max(2,correct//20)
                           for label,n in counts[tool].items() if label!=tool):
            raise WorkerError("Native multi-swatch deposition differs from signed facets.")
    for other, regions in counts.items():
        if other not in (0,*tools) and any(n>2 for n in regions.values()):
            raise WorkerError("Unassigned tool deposited on multi-swatch model.")
