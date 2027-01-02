"""Conservative, bounded advisory for disconnected deposited layer regions.

This is not a slicer's support generator or a printability certificate.
Coarse cell coverage deliberately overestimates contact, and any ambiguous
or incomplete path input is skipped rather than blocking an otherwise valid
job. Real supports, rafts, designed supports and anchored bridges participate
in the contact map. No commands or user settings are changed.
"""
import math
from collections import defaultdict, deque

from .slicer_preview import generated_preview
from .slicer_preview_features import overview_family

MAX_SOURCE = 4 * 1024 * 1024
MAX_STEPS = 350_000
CELL = 1.0
CONTACT_DEPTH = 1.2  # Includes normal support-interface gaps.
MIN_CANDIDATE_CELLS = 5
NEIGHBOURS = [(dx, dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)]


def _unchecked(reason):
    return {"status": "not_checked", "reason": reason}


def _model_role(role):
    name = str(role).lower()
    return (overview_family(role) in ("shell", "skin", "inner")
            or ("infill" in name or "perimeter" in name or "wall" in name
                or "bridge" in name or "skin" in name)
            and not any(x in name for x in ("support", "tower", "skirt", "brim", "raft", "purge")))


def audit_generated_printability(raw):
    """Report possible fully detached deposition islands, never fail slicing."""
    if not isinstance(raw, bytes) or not raw or len(raw) > MAX_SOURCE:
        return _unchecked("source_budget")
    try:
        text = raw.decode("utf-8")
        if any(len(line)>4096 for line in text.splitlines()):
            return _unchecked("unsupported_source")
        preview = generated_preview(text)
        if preview["sampled"] or not preview["complete"] or preview["unresolved_arc_moves"]:
            return _unchecked("incomplete_toolpaths")
        heights = preview["layers"]
        if len(heights)<2 or heights[0] > 1.0:
            return _unchecked("layer_geometry")
        # Non-planar/vase-style very closely-spaced deposition heights are
        # not equivalent to ordinary discrete prior layers.
        if any(0 < b-a < .04-1e-6 for a,b in zip(heights,heights[1:])):
            return _unchecked("non_discrete_layers")
        layers = defaultdict(lambda: [set(), set()])
        steps_total = 0
        for x1,y1,x2,y2,z,role,*_ in preview["segments"]:
            if not all(math.isfinite(n) and abs(n)<=2000 for n in (x1,y1,x2,y2,z)):
                return _unchecked("coordinate_bounds")
            steps = max(1,math.ceil(math.hypot(x2-x1,y2-y1)/(CELL/2)))
            steps_total += steps+1
            if steps_total>MAX_STEPS:
                return _unchecked("path_budget")
            cells,model = layers[z]
            candidate = _model_role(role)
            for i in range(steps+1):
                t=i/steps
                cell=(math.floor((x1+(x2-x1)*t)/CELL),math.floor((y1+(y2-y1)*t)/CELL))
                cells.add(cell)
                if candidate:
                    model.add(cell)
        if not any(model for _,model in layers.values()):
            return _unchecked("unknown_native_roles")
        history=deque()
        previous_counts=defaultdict(int)
        warnings=[]
        count=0
        for z in heights:
            cells, model = layers[z]
            while history and z-history[0][0]>CONTACT_DEPTH+1e-6:
                _, expired=history.popleft()
                for cell in expired:
                    previous_counts[cell]-=1
                    if previous_counts[cell]==0:
                        del previous_counts[cell]
            remaining=set(cells)
            if z>1.0 and model:
                while remaining:
                    start=remaining.pop()
                    pending=[start]
                    anchored=False
                    candidate_count=0
                    while pending:
                        x,y=pending.pop()
                        candidate_count+=(x,y) in model
                        for dx,dy in NEIGHBOURS:
                            neighbour=(x+dx,y+dy)
                            if neighbour in previous_counts:
                                anchored=True
                            if neighbour in remaining:
                                remaining.remove(neighbour)
                                pending.append(neighbour)
                    if not anchored and candidate_count>=MIN_CANDIDATE_CELLS:
                        count+=1
                        if len(warnings)<12:
                            warnings.append(round(z,3))
            history.append((z,cells))
            for cell in cells:
                previous_counts[cell]+=1
        return {"status":"warning" if count else "no_warning_detected",
                "possible_floating_regions":count, "layers_mm":sorted(set(warnings))}
    except (ValueError, TypeError, KeyError, OverflowError, UnicodeError):
        return _unchecked("unsupported_source")


def printability_for_asset(asset):
    """Only surface the bounded server result for the exact generated file."""
    metadata = asset.metadata or {}
    report = metadata.get("printability")
    if (metadata.get("generated_by") != "makervault-slicer"
            or not isinstance(report, dict) or report.get("sha256") != asset.sha256):
        return None
    status = report.get("status")
    if status == "not_checked":
        return {"status": status}
    if status not in ("warning", "no_warning_detected"):
        return None
    layers = report.get("layers_mm")
    if not isinstance(layers, list) or len(layers)>12 or (status=="warning" and not layers) or any(
            type(z) not in (int,float) or not 0<=z<=2000 or not math.isfinite(z)
            for z in layers):
        return None
    return {"status": status, "layers_mm": layers}
