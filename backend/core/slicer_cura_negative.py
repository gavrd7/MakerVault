"""Translate the Workbench's non-printing world volumes into bounded STL meshes."""
import math
import struct

from .slicer_cura_preview_contract import (
    CURA_BASE_CUTTER_SHAPES, CURA_INFILL_MODIFIER_SHAPES, MAX_CURA_CUTTERS, preview_infill_density,
)
from .slicer_modifier_3mf import negative_primitive_faces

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


def cura_cutter_stls(volumes, bed, *, shapes=CURA_BASE_CUTTER_SHAPES):
    """Convert already validated independent primitives without re-centring them."""
    if not 1 <= len(volumes) <= MAX_CURA_CUTTERS:
        raise ValueError("Cura preview supports one or two negative cutters.")
    for volume in volumes:
        if (volume.get("kind") != "negative" or volume.get("settings")
                or volume.get("shape") not in shapes
                or volume.get("coordinate_space") != "world"):
            raise ValueError("That negative cutter shape is not qualified for the selected Cura profiles and edits.")
    return tuple(_region_stl(volume, bed) for volume in volumes)


def cura_infill_region(volumes, bed, *, shapes=CURA_INFILL_MODIFIER_SHAPES):
    """One independent closed primitive overrides only sparse infill density."""
    if len(volumes) != 1:
        raise ValueError("Cura preview supports one regional infill modifier.")
    volume, = volumes
    settings = volume.get("settings", {})
    if "wall_loops" in settings:
        raise ValueError("Cura does not support regional wall loops. Its volume roles add interior walls instead.")
    if (volume.get("kind") != "modifier" or volume.get("shape") not in shapes
            or volume.get("coordinate_space") != "world" or set(settings) != {"sparse_infill_density"}):
        raise ValueError("Cura preview supports only sparse infill density on a qualified closed modifier.")
    return _region_stl(volume, bed), preview_infill_density(settings["sparse_infill_density"])


def qualify_support_cutter(bed, models, brush, cutters, *, expected_mode=None):
    from slicer_worker.cura_brush_sidecars import SUPPORT_CUTTER_CAPABILITIES, validate_support_cutter

    if len(models) != 1 or len(cutters) != 1:
        raise ValueError("Cura support paint needs one model and one negative box or cylinder.")
    mode = validate_support_cutter(models[0], *brush[:2], cutters[0],
                                   automatic=brush[3], expected_mode=expected_mode)
    if bed.get(SUPPORT_CUTTER_CAPABILITIES[mode]) is not True:
        raise ValueError("This signed Cura runtime does not qualify this support paint and cutter scope.")
    return mode


def prepare_cura_volumes(raw, printable_ids, bed, *, brush_mode=None, automatic=False):
    """Canonicalise one single-tool plate's volumes for preview and SliceJob."""
    from .slicer_api import _validate_independent_plate_volumes

    if (len(printable_ids) != 1 or bed.get("tools", 1) != 1
            or not isinstance(raw, list) or not 1 <= len(raw) <= MAX_CURA_CUTTERS + 1):
        raise ValueError("Cura plate volumes require one model and a qualified single-tool profile.")
    volumes = _validate_independent_plate_volumes(raw, printable_ids)
    cutters = [row for row in volumes if row["kind"] == "negative"]
    regions = [row for row in volumes if row["kind"] == "modifier"]
    if len(cutters) + len(regions) != len(volumes):
        raise ValueError("Cura supports negative cutters and a sparse infill modifier only.")
    if cutters and bed.get("negative_cutter_limit") != MAX_CURA_CUTTERS:
        raise ValueError("Negative cutters require one model on a qualified single-tool Cura printer.")
    if regions and bed.get("infill_modifier") is not True:
        raise ValueError("Infill modifiers require one model on a qualified single-tool Cura printer.")
    wire = {}
    if cutters:
        if brush_mode == "support":
            capabilities = (("auto_blocker_cutter", "auto_enforcer_cutter") if automatic
                            else ("manual_support_cutter",))
            if (not any(bed.get(key) is True for key in capabilities) or regions or len(cutters) != 1
                    or cutters[0].get("shape") not in CURA_BASE_CUTTER_SHAPES):
                raise ValueError("Cura support paint requires a qualified scope with one disjoint negative box or cylinder and no infill modifier.")
            wire["cutters"] = cura_cutter_stls(cutters, bed["size_mm"], shapes=CURA_BASE_CUTTER_SHAPES)
            return volumes, wire
        if brush_mode is not None:
            capability = "rounded_seam_cutters_infill" if regions else "rounded_seam_cutters"
            base_shapes_only = brush_mode != "seam" or bed.get(capability) is not True
        else:
            base_shapes_only = regions and bed.get("rounded_cutters_infill") is not True
        shapes = CURA_BASE_CUTTER_SHAPES if base_shapes_only else bed.get(
            "negative_cutter_shapes", CURA_BASE_CUTTER_SHAPES,
        )
        wire["cutters"] = cura_cutter_stls(cutters, bed["size_mm"], shapes=shapes)
    if regions:
        wire["infill"] = cura_infill_region(regions, bed["size_mm"], shapes=bed.get("infill_modifier_shapes", ("box",)))
    return volumes, wire
