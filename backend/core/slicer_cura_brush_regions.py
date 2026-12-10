"""Translate fingerprint-checked MakerVault brush regions to Cura CLI inputs.

Only this candidate adapter can join a painted STL to its regenerated
sidecars. No paths or encoded paint files come from the client. The caller
must establish model/paint ownership, expand any stored paint reference and
enforce the plate and feature-combination budgets independently.
"""
from dataclasses import dataclass
from math import hypot
import struct

from .slicer_cura_paint_texture import (
    CuraPaintError, _MAX_STL_FACES, encode_cura_face_paint,
)
from .slicer_mesh import inspect_stl
from .slicer_native_support_paint import _normal, native_combined_paint_triangles
from .slicer_placed_stl import build_placed_stl
from .slicer_resource_budget import plate_triangle_budget
from .slicer_plate_3mf import MAX_SOURCE_TOTAL, _triangles

_FIELDS = {"colour_paint": "extruder", "support_paint": "support", "seam_paint": "seam"}
_TOOL_STATE = {"4": 0, "8": 1, **{f"{tool - 2:X}C": tool for tool in range(2, 16)}}
_SURFACE_STATE = {"4": 1, "8": 2}
# Independently bound the incoming annotations and the actual polygon work.
# A tiny brush stroke on a large facet may contain many disjoint fragments.
_MAX_PATCH_VERTICES = 100_000
_MAX_CLIP_VERTEX_PASSES = 2_000_000


@dataclass(frozen=True)
class CuraPreparedBrushModel:
    stl: bytes
    uv: bytes
    png: bytes
    used_tools: frozenset[int]


def _brush_paints(item):
    if not isinstance(item, dict) or "paint_asset_id" in item:
        raise CuraPaintError("Cura needs expanded, owned brush annotations.")
    if item.get("fuzzy_skin_paint"):
        raise CuraPaintError("Cura has no native fuzzy-skin paint channel.")
    active, position = {}, {}
    vertices = 0
    for key, val in item.items():
        if key not in _FIELDS:
            position[key] = val
            continue
        if val is None:
            continue
        if (not isinstance(val, dict) or type(val.get("version")) is not int
                or val["version"] != 2 or not isinstance(val.get("regions"), list)
                or "faces" in val):
            raise CuraPaintError("Cura brush paint requires version-two surface regions.")
        if not val["regions"]:
            continue
        for region in val["regions"]:
            if not isinstance(region, dict) or not isinstance(region.get("patches"), list):
                raise CuraPaintError("Invalid Cura brush region.")
            for patch in region["patches"]:
                if (not isinstance(patch, dict) or type(patch.get("face")) is not int
                        or not isinstance(patch.get("polygon"), list)):
                    raise CuraPaintError("Invalid Cura brush patch.")
                vertices += len(patch["polygon"])
                if vertices > _MAX_PATCH_VERTICES:
                    raise CuraPaintError("Cura painting exceeds the total brush vertex limit for this model.")
        active[key] = val
    if not active:
        raise CuraPaintError("Cura needs at least one painted surface region.")
    return active, position


def _zero_area_faces(triangles):
    """Identify only empty facets whose omission keeps the placement bounds."""
    empty = set()
    for index, face in enumerate(triangles):
        length = hypot(*_normal(face))
        if length == 0:
            empty.add(index)
        elif length <= 1e-10:
            raise CuraPaintError("Cura painting cannot reliably map a nearly collapsed STL triangle.")
    if not empty:
        return empty
    lower, upper = [float("inf")] * 3, [float("-inf")] * 3
    for index, face in enumerate(triangles):
        if index in empty:
            continue
        for point in face:
            for axis, value in enumerate(point):
                lower[axis] = min(lower[axis], value)
                upper[axis] = max(upper[axis], value)
    if any(not lower[axis] <= value <= upper[axis]
           for index in empty for point in triangles[index] for axis, value in enumerate(point)):
        raise CuraPaintError("Empty STL facets change the model bounds; Cura cannot remove them without shifting placement.")
    return empty


def prepare_cura_brush_model(item, source, *, bed_width, bed_depth,
                             tool_count, base_tool, colour_tool_indices=None):
    """Return a placement-baked model and matching binary UV/PNG sidecars.

    Colour mapping is explicit native tool identity, not RGB, a printer bay,
    or a palette index. The common clipping code preserves geometric coverage
    and emits independent channel tags for overlapping brush modes.
    """
    if (type(tool_count) is not int or not 1 <= tool_count <= 16
            or type(base_tool) is not int or not 0 <= base_tool < tool_count):
        raise CuraPaintError("Cura brush model needs a valid native tool assignment.")
    paints, placement = _brush_paints(item)
    colour = paints.get("colour_paint")
    if colour is not None and (not isinstance(colour_tool_indices, dict)
            or any(type(slot) is not int or type(tool) is not int or not 0 <= tool < tool_count
                   for slot, tool in colour_tool_indices.items())):
        raise CuraPaintError("Cura colour painting needs validated native tool assignments.")
    if not isinstance(source, bytes) or not 0 < len(source) <= MAX_SOURCE_TOTAL:
        raise CuraPaintError("The original STL exceeds MakerVault’s 128 MiB source file limit.")
    face_budget = min(_MAX_STL_FACES, plate_triangle_budget())
    # A binary STL can be rejected before allocating or scanning its facets.
    count = struct.unpack_from("<I", source, 80)[0] if len(source) >= 84 else 0
    if count > face_budget and len(source) == 84 + 50 * count:
        raise CuraPaintError(f"Cura painting can prepare up to {face_budget:,} STL triangles; "
                             f"this model has {count:,}.")
    inspected = inspect_stl(source)
    if not 1 <= inspected["triangles"] <= face_budget:
        raise CuraPaintError(f"Cura painting can prepare up to {face_budget:,} STL triangles; "
                             f"this model has {inspected['triangles']:,}.")
    triangles = list(_triangles(source, inspected_format=inspected["format"]))
    if len(triangles) != inspected["triangles"]:
        raise CuraPaintError("Cura brush input no longer matches the inspected STL facet count.")
    empty_faces = _zero_area_faces(triangles)
    clipped = native_combined_paint_triangles(
        triangles, paints.get("support_paint"), paints.get("seam_paint"),
        colour=colour, colour_tool_indices=colour_tool_indices, clipping_budget=_MAX_CLIP_VERTEX_PASSES,
        omit_empty_faces=empty_faces, union_support_patches=True,
    )
    if not 1 <= len(clipped) <= face_budget:
        raise CuraPaintError("Cura brush tessellation exceeds the preview triangle budget.")
    binary = bytearray(b"MakerVault Cura brush facets".ljust(80, b"\0"))
    binary.extend(struct.pack("<I", len(clipped)))
    by_mode = {_FIELDS[key]: {} for key in paints}
    for index, (face, tags) in enumerate(clipped):
        binary.extend(struct.pack("<12fH", 0, 0, 0, *(coord for point in face for coord in point), 0))
        for name, state in tags.items():
            if name == "paint_color":
                mode, mapping = "extruder", _TOOL_STATE
            elif name == "paint_supports":
                mode, mapping = "support", _SURFACE_STATE
            elif name == "paint_seam":
                mode, mapping = "seam", _SURFACE_STATE
            else:
                raise CuraPaintError("Unexpected Cura brush tessellation channel.")
            if mode not in by_mode or state not in mapping:
                raise CuraPaintError("Unexpected Cura brush tessellation state.")
            by_mode[mode][index] = mapping[state]

    # The shared transform preserves facet order and vertex winding. Only
    # the paint annotations already consumed above leave the model options;
    # unrelated unsupported modifiers and process overrides still fail.
    placed = build_placed_stl([(placement, bytes(binary))], bed_width=bed_width, bed_depth=bed_depth)
    if struct.unpack_from("<I", placed, 80)[0] != len(clipped):
        raise CuraPaintError("Cura brush placement changed the tessellation.")
    sidecars = encode_cura_face_paint(
        placed, tool_count=tool_count, base_tool=base_tool, by_mode=by_mode,
    )
    used_tools = frozenset({base_tool, *by_mode.get("extruder", {}).values()})
    return CuraPreparedBrushModel(placed, sidecars.uv, sidecars.png, used_tools)
