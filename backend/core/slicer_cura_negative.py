"""Translate the Workbench's non-printing world volumes into bounded STL cutters."""
import math
import struct

from .slicer_cura_preview_contract import MAX_CURA_CUTTERS, preview_infill_density
from .slicer_modifier_3mf import negative_primitive_faces

CURA_CUTTER_SHAPES = frozenset({"box", "cylinder"})


def _region_stl(volume, bed):
    width, depth = bed
    fits = (width / 2, depth / 2, 0)
    faces = negative_primitive_faces(volume, None)
    data = bytearray(b"MakerVault Cura modifier volume".ljust(80, b"\0"))
    data.extend(struct.pack("<I", len(faces)))
    for face in faces:
        coords = tuple(v + fits[i] for point in face for i, v in enumerate(point))
        if any(not math.isfinite(v) or abs(v) > 2000 for v in coords):
            raise ValueError("Cura volume is outside the supported build coordinates.")
        data.extend(struct.pack("<12fH", 0, 0, 0, *coords, 0))
    return bytes(data)


def cura_cutter_stls(volumes, bed):
    """Convert already validated independent primitives without re-centring them."""
    if not 1 <= len(volumes) <= MAX_CURA_CUTTERS:
        raise ValueError("Cura preview supports one or two negative cutters.")
    for volume in volumes:
        if (volume.get("kind") != "negative" or volume.get("settings")
                or volume.get("shape") not in CURA_CUTTER_SHAPES
                or volume.get("coordinate_space") != "world"):
            raise ValueError("Cura preview supports only independent box or cylinder negative cutters.")
    return tuple(_region_stl(volume, bed) for volume in volumes)


def cura_infill_region(volumes, bed):
    """One independent box may override only the shared sparse-infill control."""
    if len(volumes) != 1:
        raise ValueError("Cura preview supports one box infill modifier.")
    volume, = volumes
    settings = volume.get("settings", {})
    if "wall_loops" in settings:
        raise ValueError("Cura does not support regional wall loops. Its volume roles add interior walls instead.")
    if (volume.get("kind") != "modifier" or volume.get("shape") != "box"
            or volume.get("coordinate_space") != "world" or set(settings) != {"sparse_infill_density"}):
        raise ValueError("Cura preview supports only sparse infill density on a box modifier.")
    return _region_stl(volume, bed), preview_infill_density(settings["sparse_infill_density"])
