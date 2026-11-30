"""Prove source-local Snapmaker semantic masks do not cross-credit neighbours.

The old blanket 1 mm AABB separation rejected unrelated painted surfaces on
complex/concave models.  Only the deposited semantic target columns matter.
All coordinates use the same 3MF transform as the native plate exporter.
"""
import math
from .slicer_plate_3mf import _transform
from .slicer_support_painting import validate_support_paint
from .slicer_semantic_painting import validate_semantic_paint

KEYS = ("support_paint", "seam_paint", "fuzzy_skin_paint")


def _target_bounds(item, key, width, depth):
    data = item.get(key) or {}
    if not data.get("regions"):
        return []
    validated = (validate_support_paint(data) if key == "support_paint"
                 else validate_semantic_paint(data, "seam" if key == "seam_paint" else "fuzzy"))
    matrix = tuple(float(v) for v in _transform(item, width/2, depth/2).split())
    targets = []
    for region in validated["regions"]:
        for patch in region["patches"]:
            points = []
            for vertex in patch["polygon"]:
                if len(vertex) != 3:
                    raise ValueError("Invalid semantic surface point.")
                points.append(tuple(
                    matrix[9+axis] + sum(matrix[axis+3*i]*vertex[i] for i in range(3))
                    for axis in range(3)))
            if len(points) < 3 or any(not math.isfinite(v) for point in points for v in point):
                raise ValueError("Invalid native semantic target placement.")
            box = [(min(point[a] for point in points),
                    max(point[a] for point in points)) for a in range(3)]
            if key == "support_paint":
                # Native support can grow downward from the annotated ledge.
                box[2] = (0.0, max(0.0,box[2][1]))
            targets.append(box)
    return targets


def validate_separate_semantic_targets(sources, *, bed_width, bed_depth):
    """Require independent native audit regions, not separated source AABBs."""
    previous = {key:[] for key in KEYS}
    for index,(item, _mesh) in enumerate(sources):
        for key in KEYS:
            for box in _target_bounds(item,key,bed_width,bed_depth):
                for other_index, other in previous[key]:
                    if other_index == index:
                        continue
                    if all(min(box[axis][1],other[axis][1]) + .25 >
                           max(box[axis][0],other[axis][0])
                           for axis in range(3)):
                        raise ValueError("Two native semantic masks overlap; G-code cannot independently prove them.")
                previous[key].append((index,box))
    return True
