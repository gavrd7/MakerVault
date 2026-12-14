"""Safe, read-only STL bounding-box inspection for the Slicer workbench.

Separate from worker execution: this runs inside the existing Django API and
never runs a slicer, loads external files or infers a printer's usable volume.
A bounding box is only a geometric observation, not sliceability evidence.
"""
import math
import re
import struct

from .slicer_resource_budget import input_model_budget, memory_budget

MAX_INSPECTION_BYTES = 32 * 1024 * 1024
MAX_TRIANGLES = 500_000  # fallback when memory readings are unavailable
MAX_STL_TRIANGLES = 5_000_000  # match isolated STL validation ceiling
COORD_LIMIT_MM = 1_000_000
NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
VERTEX = re.compile(r"^vertex\s+("+NUMBER+r")\s+("+NUMBER+r")\s+("+NUMBER+r")$", re.I)
FACET = re.compile(r"^facet\s+normal\s+("+NUMBER+r")\s+("+NUMBER+r")\s+("+NUMBER+r")$", re.I)


class MeshInspectionError(ValueError):
    pass


def inspect_stl(raw):
    return _inspect_stl(raw, measure=True)


def validate_stl(raw):
    """Run the same admission checks without measuring unused bounds."""
    _inspect_stl(raw, measure=False)


def _inspect_stl(raw, *, measure):
    if not isinstance(raw, bytes) or not raw or len(raw) > input_model_budget():
        raise MeshInspectionError("STL is empty or exceeds the safe inspection limit.")
    lower = [float("inf")] * 3
    upper = [float("-inf")] * 3

    def vertex(values):
        for axis, value in enumerate(values):
            value = float(value)
            if not math.isfinite(value) or abs(value) > COORD_LIMIT_MM:
                raise MeshInspectionError("STL has non-finite or extreme coordinates.")
            lower[axis] = min(lower[axis], value)
            upper[axis] = max(upper[axis], value)

    face_budget = memory_budget(reserve_bytes=256 * 1024 * 1024, expansion_factor=256)
    if face_budget is None:
        face_budget = MAX_TRIANGLES
    face_budget = min(face_budget, MAX_STL_TRIANGLES)
    if len(raw) >= 84:
        n = struct.unpack_from("<I", raw, 80)[0]
        if 84 + 50 * n == len(raw) and n > face_budget:
            raise MeshInspectionError("STL triangle count exceeds safe preparation capacity.")
        if n > 0 and 84 + 50 * n == len(raw):
            # Binary coordinates are already floats. Check every field
            # before using min/max (which can otherwise conceal a later NaN)
            # without per-vertex slicing, float conversion, or callbacks.
            limit = COORD_LIMIT_MM
            distinct = False
            first = struct.unpack_from("<3f", raw, 96) if not measure else None
            for nx, ny, nz, ax, ay, az, bx, by, bz, cx, cy, cz, _ in struct.iter_unpack(
                "<12fH", memoryview(raw)[84:]
            ):
                if not (-limit <= nx <= limit and -limit <= ny <= limit and -limit <= nz <= limit):
                    raise MeshInspectionError("STL has invalid face normals.")
                if not (-limit <= ax <= limit and -limit <= ay <= limit and -limit <= az <= limit
                        and -limit <= bx <= limit and -limit <= by <= limit and -limit <= bz <= limit
                        and -limit <= cx <= limit and -limit <= cy <= limit and -limit <= cz <= limit):
                    raise MeshInspectionError("STL has non-finite or extreme coordinates.")
                if measure:
                    lower[0] = min(lower[0], ax, bx, cx)
                    lower[1] = min(lower[1], ay, by, cy)
                    lower[2] = min(lower[2], az, bz, cz)
                    upper[0] = max(upper[0], ax, bx, cx)
                    upper[1] = max(upper[1], ay, by, cy)
                    upper[2] = max(upper[2], az, bz, cz)
                elif not distinct:
                    distinct = (ax, ay, az) != first or (bx, by, bz) != first or (cx, cy, cz) != first
            if not measure:
                if not distinct:
                    raise MeshInspectionError("STL contains no printable dimensions.")
                return None
            if lower == upper:
                raise MeshInspectionError("STL contains no printable dimensions.")
            return _summary("binary", n, lower, upper)
    try:
        text = raw.decode("ascii")
    except UnicodeDecodeError:
        raise MeshInspectionError("STL must be valid binary or ASCII.") from None
    lines = (line.strip() for line in text.splitlines() if line.strip())
    if not next(lines, "").lower().startswith("solid"):
        raise MeshInspectionError("STL header is invalid.")
    state, triangles = "facet", 0
    for line in lines:
        if len(line) > 4096:
            raise MeshInspectionError("STL line exceeds inspection limit.")
        key = line.lower()
        if state == "facet" and key.startswith("endsolid"):
            if triangles < 1:
                raise MeshInspectionError("STL has no triangles.")
            state = "done"
        elif state == "facet" and (match := FACET.fullmatch(line)):
            for item in match.groups():
                x = float(item)
                if not math.isfinite(x) or abs(x) > COORD_LIMIT_MM:
                    raise MeshInspectionError("STL normal is invalid.")
            state = "outer"
        elif state == "outer" and key == "outer loop":
            state = "v1"
        elif state in {"v1", "v2", "v3"} and (match := VERTEX.fullmatch(line)):
            vertex(match.groups())
            state = {"v1": "v2", "v2": "v3", "v3": "endloop"}[state]
        elif state == "endloop" and key == "endloop":
            state = "endfacet"
        elif state == "endfacet" and key == "endfacet":
            triangles += 1
            if triangles > face_budget:
                raise MeshInspectionError("STL triangle count exceeds limit.")
            state = "facet"
        else:
            raise MeshInspectionError("STL facet syntax is invalid.")
    if state != "done" or lower == upper:
        raise MeshInspectionError("STL is incomplete or contains no printable dimensions.")
    return _summary("ascii", triangles, lower, upper) if measure else None


def _summary(kind, triangles, lower, upper):
    return {
        "format": kind,
        "triangles": triangles,
        "bounds_mm": {"min": [round(x, 3) for x in lower],
                      "max": [round(x, 3) for x in upper]},
        "size_mm": [round(high - low, 3) for low, high in zip(lower, upper)],
        "printer_fit": "not_checked",
    }
