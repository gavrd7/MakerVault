"""Translate the Workbench's non-printing world volumes into bounded STL cutters."""
import math
import struct

from .slicer_cura_preview_contract import MAX_CURA_CUTTERS
from .slicer_modifier_3mf import negative_primitive_faces

CURA_CUTTER_SHAPES = frozenset({"box", "cylinder"})


def cura_cutter_stls(volumes, bed):
    """Convert already validated independent primitives without re-centring them."""
    if not 1 <= len(volumes) <= MAX_CURA_CUTTERS:
        raise ValueError("Cura preview supports one or two negative cutters.")
    width, depth = bed
    cutters = []
    for volume in volumes:
        if (volume.get("kind") != "negative" or volume.get("settings")
                or volume.get("shape") not in CURA_CUTTER_SHAPES
                or volume.get("coordinate_space") != "world"):
            raise ValueError("Cura preview supports only independent box or cylinder negative cutters.")
        faces = negative_primitive_faces(volume, None)
        data = bytearray(b"MakerVault Cura negative cutter".ljust(80, b"\0"))
        data.extend(struct.pack("<I", len(faces)))
        for face in faces:
            coords = tuple(v + (width / 2, depth / 2, 0)[i]
                           for point in face for i, v in enumerate(point))
            if any(not math.isfinite(v) or abs(v) > 2000 for v in coords):
                raise ValueError("Cura negative cutter is outside the supported build coordinates.")
            data.extend(struct.pack("<12fH", 0, 0, 0, *coords, 0))
        cutters.append(bytes(data))
    return tuple(cutters)
