"""Cura's verified rectangular build geometry and positioned STL hand-off."""
from dataclasses import dataclass
import json
import math
from pathlib import Path
import struct

from backend.core.slicer_cura_definitions import CuraDefinitionError, resolve_machine_definition
from backend.core.slicer_cura_settings_preview import _literal

from .cura_profile_binding import _effective_properties, _lineage
from .cura_resource_manifest import read_cura_resource_manifest
from .runner import WorkerError

_GEOMETRY_KEYS = (
    "machine_width", "machine_depth", "machine_height", "machine_shape",
    "machine_center_is_zero", "machine_disallowed_areas", "nozzle_disallowed_areas",
)
_FACET = struct.Struct("<12fH")
_MAX_FACES = 100_000
_TOLERANCE = 0.05


class CuraPlacementError(WorkerError):
    """Prepared models do not fit the signed build envelope."""


@dataclass(frozen=True)
class CuraPlate:
    width: float
    depth: float
    height: float
    centre_origin: bool
    exclusions: tuple

    def public(self):
        return {"size_mm": [self.width, self.depth], "height_mm": self.height,
                "center_origin": self.centre_origin}


def _areas(value, width, depth):
    if isinstance(value, str) and len(value) <= 4096:
        value = json.loads(value)
    if not isinstance(value, list) or len(value) > 16:
        raise WorkerError("Cura bed exclusion data is not supported.")
    for row in value:
        if (not isinstance(row, list) or not 3 <= len(row) <= 32
                or any(not isinstance(point, list) or len(point) != 2 or any(
                    type(v) not in (int, float) or not math.isfinite(v) or abs(v) > 2000
                    for v in point) for point in row)):
            raise WorkerError("Cura bed exclusion polygon is invalid.")
        # AABB is deliberately conservative; the native polygons stay in the
        # signed Cura definition, and are never replaced by these bounds.
        xs = [p[0] + width / 2 for p in row]
        ys = [p[1] + depth / 2 for p in row]
        yield (min(xs), min(ys), max(xs), max(ys))


def signed_cura_plate(runtime, version, machine):
    resources = Path(runtime) / "resources"
    index = read_cura_resource_manifest(runtime, version)
    try:
        definitions = _lineage(resources, index, machine)
        meta = resolve_machine_definition(machine, definitions)["metadata"]
        trains = meta.get("machine_extruder_trains")
        if meta.get("visible") is not True or not isinstance(trains, dict) or set(trains) != {"0"}:
            raise WorkerError("Prepared-plate preview requires an official single-extruder profile.")
        values = _effective_properties(definitions, {}, _GEOMETRY_KEYS)
        if values.get("machine_shape") != "rectangular":
            raise WorkerError("Prepared-plate preview requires a verified rectangular Cura bed.")
        width, depth, height = (_literal(values.get(name), "float") for name in _GEOMETRY_KEYS[:3])
        if not all(1 <= dim <= 1000 for dim in (width, depth, height)):
            raise WorkerError("Cura build dimensions are outside the supported preview bounds.")
        centre_origin = _literal(values.get("machine_center_is_zero"), "bool")
        exclusions = tuple(
            box for key in ("machine_disallowed_areas", "nozzle_disallowed_areas")
            for box in _areas(values.get(key), width, depth))
    except (CuraDefinitionError, json.JSONDecodeError, OSError, KeyError, TypeError, OverflowError, RecursionError) as exc:
        raise WorkerError("Cura’s signed build volume could not be resolved.") from exc
    return CuraPlate(width, depth, height, centre_origin, exclusions)


def native_placed_stl(plate, raw, *, remaining_faces=_MAX_FACES):
    """Validate each baked object separately, then convert corner to Cura XY."""
    if not isinstance(raw, bytes) or len(raw) < 84:
        raise WorkerError("Cura needs prepared binary STL geometry.")
    faces = struct.unpack_from("<I", raw, 80)[0]
    if not 0 < faces <= min(remaining_faces, _MAX_FACES) or len(raw) != 84 + faces * _FACET.size:
        raise WorkerError("The Cura preview plate exceeded its triangle budget.")
    result = bytearray(raw[:84])
    lower = [math.inf] * 3
    upper = [-math.inf] * 3
    dims = (plate.width, plate.depth, plate.height)
    for facet in _FACET.iter_unpack(memoryview(raw)[84:]):
        if not all(math.isfinite(value) for value in facet[:12]):
            raise WorkerError("The prepared Cura object contains nonfinite geometry.")
        values = list(facet)
        for i in (3, 6, 9):
            for axis in range(3):
                coord = facet[i + axis]
                if not -_TOLERANCE <= coord <= dims[axis] + _TOLERANCE:
                    raise CuraPlacementError("A model exceeds the signed Cura build volume.")
                lower[axis] = min(lower[axis], coord)
                upper[axis] = max(upper[axis], coord)
            # Cura meshes enter relative to the centre regardless of output
            # origin; MeshGroup adds half the bed size for corner origin.
            values[i] -= plate.width / 2
            values[i + 1] -= plate.depth / 2
        result.extend(_FACET.pack(*values))
    if abs(lower[2]) > _TOLERANCE:
        raise CuraPlacementError("Elevated objects are not supported by Cura prepared-plate preview.")
    for minx, miny, maxx, maxy in plate.exclusions:
        if lower[0] < maxx and upper[0] > minx and lower[1] < maxy and upper[1] > miny:
            raise CuraPlacementError("A model overlaps a signed Cura exclusion zone.")
    return bytes(result), faces
