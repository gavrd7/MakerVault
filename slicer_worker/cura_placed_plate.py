"""Cura's verified rectangular build geometry and positioned STL hand-off."""
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import struct

from backend.core.slicer_cura_preview_contract import (
    CURA_TOWER_BASE_RADIUS_MM, CURA_TOWER_DIAMETER_MM, CURA_TOWER_FOOTPRINT_MM,
    CURA_INFILL_MODIFIER_SHAPES, CURA_NEGATIVE_CUTTER_SHAPES, MAX_CURA_CUTTERS, MAX_PLATE_MODELS, preview_tower_position,
)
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
    tools: int = 1
    tool_offsets: tuple = ()
    tower_qualified: bool = False
    cutters_qualified: bool = False
    infill_qualified: bool = False
    brush_qualified: bool = False
    colour_qualified: bool = False
    colour_tower_qualified: bool = False
    colour_support_qualified: bool = False
    seam_infill_qualified: bool = False
    support_infill_qualified: bool = False
    seam_support_infill_qualified: bool = False
    seam_cutters_qualified: bool = False
    seam_cutters_infill_qualified: bool = False
    two_model_brush_qualified: bool = False
    multi_model_brush_limit: int = 0
    colour_pair_qualified: bool = False
    colour_pair_tower_qualified: bool = False
    colour_pair_support_qualified: bool = False
    colour_support_tower_qualified: bool = False
    colour_pair_support_tower_qualified: bool = False
    multi_model_colour_support_limit: int = 0
    mixed_model_colour_support_qualified: bool = False
    colour_plain_companions_qualified: bool = False
    colour_support_companions_qualified: bool = False
    multi_model_colour_limit: int = 0
    rounded_cutters_infill_qualified: bool = False
    rounded_seam_cutters_qualified: bool = False
    rounded_seam_cutters_infill_qualified: bool = False

    object_wall_qualified: bool = False
    manual_support_cutter_qualified: bool = False
    auto_blocker_cutter_qualified: bool = False
    auto_enforcer_cutter_qualified: bool = False
    standby_qualified: bool = False

    def public(self):
        # Use the same conservative bounds as placement admission. Only the
        # visible portion is drawn; off-bed geometry remains in the audit.
        visible_exclusions = []
        for x0, y0, x1, y1 in self.exclusions:
            x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, self.width), min(y1, self.depth)
            if x0 < x1 and y0 < y1:
                visible_exclusions.append([x0, y0, x1, y1])
        return {"size_mm": [self.width, self.depth], "height_mm": self.height,
                "center_origin": self.centre_origin,
                **({"exclusion_rects_mm": visible_exclusions} if visible_exclusions else {}),
                **({"tools": self.tools} if self.tools == 2 else {}),
                **({"tool_standby": True} if self.standby_qualified else {}),
                **({"tower_width_mm": CURA_TOWER_FOOTPRINT_MM} if self.tower_qualified else {}),
                **({"negative_cutter_limit": MAX_CURA_CUTTERS,
                    "negative_cutter_shapes": list(CURA_NEGATIVE_CUTTER_SHAPES)} if self.cutters_qualified else {}),
                **({"rounded_cutters_infill": True} if self.rounded_cutters_infill_qualified else {}),
                **({"infill_modifier": True,
                    "infill_modifier_shapes": list(CURA_INFILL_MODIFIER_SHAPES)} if self.infill_qualified else {}),
                **({"object_walls": True} if self.object_wall_qualified else {}),
                **({"brush_modes": ["seam", "support"]} if self.brush_qualified else {}),
                **({"seam_infill": True} if self.seam_infill_qualified else {}),
                **({"support_infill": True} if self.support_infill_qualified else {}),
                **({"seam_support_infill": True} if self.seam_support_infill_qualified else {}),
                **({"auto_blocker_cutter": True} if self.auto_blocker_cutter_qualified else {}),
                **({"auto_enforcer_cutter": True} if self.auto_enforcer_cutter_qualified else {}),
                **({"manual_support_cutter": True} if self.manual_support_cutter_qualified else {}),
                **({"seam_cutters": True} if self.seam_cutters_qualified else {}),
                **({"rounded_seam_cutters": True} if self.rounded_seam_cutters_qualified else {}),
                **({"rounded_seam_cutters_infill": True} if self.rounded_seam_cutters_infill_qualified else {}),
                **({"seam_cutters_infill": True} if self.seam_cutters_infill_qualified else {}),
                **({"two_model_brush": True} if self.two_model_brush_qualified else {}),
                **({"multi_model_brush_limit": self.multi_model_brush_limit} if self.multi_model_brush_limit else {}),
                **({"colour_brush": True} if self.colour_qualified else {}),
                **({"colour_tower": True} if self.colour_tower_qualified else {}),
                **({"colour_support": True} if self.colour_support_qualified else {}),
                **({"colour_pair": True} if self.colour_pair_qualified else {}),
                **({"colour_pair_tower": True} if self.colour_pair_tower_qualified else {}),
                **({"colour_pair_support": True} if self.colour_pair_support_qualified else {}),
                **({"colour_support_tower": True} if self.colour_support_tower_qualified else {}),
                **({"colour_pair_support_tower": True} if self.colour_pair_support_tower_qualified else {}),
                **({"multi_model_colour_support_limit": self.multi_model_colour_support_limit}
                   if self.multi_model_colour_support_limit else {}),
                **({"mixed_model_colour_support": True} if self.mixed_model_colour_support_qualified else {}),
                **({"colour_plain_companions": True} if self.colour_plain_companions_qualified else {}),
                **({"colour_support_companions": True} if self.colour_support_companions_qualified else {}),
                **({"multi_model_colour_limit": self.multi_model_colour_limit} if self.multi_model_colour_limit else {})}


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


# Only exact signed builds and printers with verified native spatial
# deposition qualify. Related printer names and newer versions do not inherit it.
_CURA_514_SHA256 = "988a2a67cce7ee7b9b9a843aad65ec4754d2ceb0a72e70eeaf884b995b75990f"
_MANUAL_SUPPORT_CUTTER_NATIVE = {
    ("5.14.0", machine): _CURA_514_SHA256
    for machine in ("creality_ender3", "creality_ender3v2neo")
}
_AUTO_BLOCKER_CUTTER_NATIVE = {
    ("5.14.0", machine): _CURA_514_SHA256
    for machine in ("creality_ender3", "creality_ender3v2neo")
}
_AUTO_ENFORCER_CUTTER_NATIVE = {
    ("5.14.0", machine): _CURA_514_SHA256
    for machine in ("creality_ender3", "creality_ender3v2neo")
}
_DUAL_NATIVE_PREVIEW = {
    ("5.14.0", machine): _CURA_514_SHA256
    for machine in ("ultimaker_s3", "ultimaker_s5", "ultimaker_s7", "ultimaker_s8", "ultimaker3", "ultimaker3_extended")
}
_NEGATIVE_NATIVE_PREVIEW = {
    ("5.14.0", machine): _CURA_514_SHA256
    for machine in ("creality_ender3", "creality_ender3v2neo", "anycubic_kobra",
                    "snapmaker2_A250", "creality_k1max")
}


_INFILL_NATIVE_PREVIEW = {
    ("5.14.0", machine): _CURA_514_SHA256
    for machine in ("creality_ender3", "creality_ender3v2neo", "anycubic_kobra",
                    "snapmaker2_A250", "creality_k1max")
}


# Mixed rounded geometry is qualified separately. Future additions to
# either standalone capability do not imply that the combination works.
_ROUNDED_INFILL_NATIVE_PREVIEW = {
    ("5.14.0", machine): _CURA_514_SHA256
    for machine in ("creality_ender3", "creality_ender3v2neo", "anycubic_kobra",
                    "snapmaker2_A250", "creality_k1max")
}


_ROUNDED_SEAM_NATIVE_PREVIEW = {
    ("5.14.0", machine): _CURA_514_SHA256
    for machine in ("creality_ender3", "creality_ender3v2neo")
}


_ROUNDED_SEAM_INFILL_NATIVE_PREVIEW = {
    ("5.14.0", machine): _CURA_514_SHA256
    for machine in ("creality_ender3", "creality_ender3v2neo")
}


_BRUSH_NATIVE_PREVIEW = {
    ("5.14.0", machine): _CURA_514_SHA256
    for machine in ("creality_ender3", "creality_ender3v2neo", "anycubic_kobra",
                    "snapmaker2_A250", "creality_k1max")
}


# Certify each composition separately from brush-only, multi-model and
# cutter capabilities. An installed build must match the native witness.
_BRUSH_INFILL_NATIVE_PREVIEW = {
    ("5.14.0", "anycubic_kobra"): (_CURA_514_SHA256, frozenset({"seam", "support", "seam+support"})),
    ("5.14.0", "snapmaker2_A250"): (_CURA_514_SHA256, frozenset({"seam", "support", "seam+support"})),
    ("5.14.0", "creality_k1max"): (_CURA_514_SHA256, frozenset({"seam", "support", "seam+support"})),
}

_COLOUR_NATIVE_PREVIEW = {
    ("5.14.0", machine): _CURA_514_SHA256
    for machine in ("ultimaker_s3", "ultimaker_s5", "ultimaker_s7", "ultimaker_s8", "ultimaker3", "ultimaker3_extended")
}


_COLOUR_TOWER_NATIVE_PREVIEW = {
    ("5.14.0", machine): _CURA_514_SHA256
    for machine in ("ultimaker_s3", "ultimaker_s5", "ultimaker_s7", "ultimaker_s8", "ultimaker3", "ultimaker3_extended")
}


def _matches_appimage(runtime, receipt, expected):
    if not expected or not receipt:
        return False
    source = Path(runtime) / "source-receipt.json"
    if source.is_file() and not source.is_symlink():
        with source.open("rb") as stream:
            raw = stream.read(8193)
        if 0 < len(raw) <= 8192 and hashlib.sha256(raw).hexdigest() == receipt:
            identity = json.loads(raw)
            return isinstance(identity, dict) and identity.get("appimage_sha256") == expected
    return False


def _qualified_tool_count(runtime, version, machine, receipt, trains):
    if isinstance(trains, dict) and set(trains) == {"0"}:
        return 1
    if (isinstance(trains, dict) and set(trains) == {"0", "1"}
            and _matches_appimage(runtime, receipt, _DUAL_NATIVE_PREVIEW.get((version, machine)))):
        return 2
    raise WorkerError("This Cura build and printer do not have qualified native tool routing.")

def signed_cura_plate(runtime, version, machine, *, receipt=None):
    resources = Path(runtime) / "resources"
    index = read_cura_resource_manifest(runtime, version)
    try:
        definitions = _lineage(resources, index, machine)
        meta = resolve_machine_definition(machine, definitions)["metadata"]
        trains = meta.get("machine_extruder_trains")
        if meta.get("visible") is not True:
            raise WorkerError("Prepared-plate preview requires an official visible printer profile.")
        tool_count = _qualified_tool_count(runtime, version, machine, receipt, trains)
        cutters_qualified = tool_count == 1 and _matches_appimage(
            runtime, receipt, _NEGATIVE_NATIVE_PREVIEW.get((version, machine)),
        )
        infill_qualified = tool_count == 1 and _matches_appimage(
            runtime, receipt, _INFILL_NATIVE_PREVIEW.get((version, machine)),
        )
        brush_qualified = tool_count == 1 and _matches_appimage(
            runtime, receipt, _BRUSH_NATIVE_PREVIEW.get((version, machine)),
        )
        colour_qualified = tool_count == 2 and _matches_appimage(
            runtime, receipt, _COLOUR_NATIVE_PREVIEW.get((version, machine)),
        )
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
        offsets = ()
        tower_qualified = False
        if tool_count == 2:
            keys = ("prime_tower_size", "prime_tower_base_size")
            tower_settings = _effective_properties(definitions, {}, keys)
            tower_qualified = not centre_origin and (
                tower_settings.get(keys[0]) == CURA_TOWER_DIAMETER_MM
                and tower_settings.get(keys[1]) == CURA_TOWER_BASE_RADIUS_MM
            )
            flag = "machine_use_extruder_offset_to_offset_coords"
            effective = _effective_properties(definitions, {}, (flag,))
            compensated = _literal(effective.get(flag), "bool")
            if compensated:
                axes = ("machine_nozzle_offset_x", "machine_nozzle_offset_y")
                scoped = []
                for tool in ("0", "1"):
                    train = _lineage(resources, index, trains[tool], train=True)
                    raw_offsets = _effective_properties(definitions, train, axes)
                    offset = tuple(_literal(raw_offsets.get(axis), "float") for axis in axes)
                    if any(abs(value) > 100 for value in offset):
                        raise WorkerError("Unqualified Cura tool-coordinate offset.")
                    scoped.append(offset)
                offsets = tuple(scoped)
            else:
                offsets = ((0, 0), (0, 0))
    except (CuraDefinitionError, json.JSONDecodeError, OSError, KeyError, TypeError, OverflowError, RecursionError) as exc:
        raise WorkerError("Cura’s signed build volume could not be resolved.") from exc
    colour_tower = colour_qualified and tower_qualified and _matches_appimage(
        runtime, receipt, _COLOUR_TOWER_NATIVE_PREVIEW.get((version, machine)),
    )
    colour_pair = colour_qualified and (version, machine) == ("5.14.0", "ultimaker_s5")
    ender_brush_infill = (brush_qualified and infill_qualified and version == "5.14.0"
                          and machine in ("creality_ender3", "creality_ender3v2neo"))
    appimage, modes = _BRUSH_INFILL_NATIVE_PREVIEW.get((version, machine), (None, ()))
    if not (brush_qualified and infill_qualified and _matches_appimage(runtime, receipt, appimage)):
        modes = ()
    seam_cutters = (brush_qualified and cutters_qualified and version == "5.14.0"
                    and machine in ("creality_ender3", "creality_ender3v2neo"))
    support_cutter = brush_qualified and cutters_qualified and _matches_appimage(
        runtime, receipt, _MANUAL_SUPPORT_CUTTER_NATIVE.get((version, machine)),
    )
    rounded_infill = cutters_qualified and infill_qualified and _matches_appimage(
        runtime, receipt, _ROUNDED_INFILL_NATIVE_PREVIEW.get((version, machine)),
    )
    rounded_seam = seam_cutters and _matches_appimage(
        runtime, receipt, _ROUNDED_SEAM_NATIVE_PREVIEW.get((version, machine)),
    )
    rounded_seam_infill = rounded_seam and rounded_infill and ender_brush_infill and _matches_appimage(
        runtime, receipt, _ROUNDED_SEAM_INFILL_NATIVE_PREVIEW.get((version, machine)),
    )
    return CuraPlate(width, depth, height, centre_origin, exclusions, tool_count,
                     offsets, tower_qualified, cutters_qualified, infill_qualified, brush_qualified,
                     colour_qualified, colour_tower,
                     colour_qualified and version == "5.14.0" and machine == "ultimaker_s5",
                     standby_qualified=(tool_count == 2 and (version, machine) == ("5.14.0", "ultimaker_s5")
                                        and _matches_appimage(runtime, receipt, _CURA_514_SHA256)),
                     object_wall_qualified=(tool_count == 1 and version == "5.14.0"
                                            and _matches_appimage(runtime, receipt, _CURA_514_SHA256)),
                     rounded_cutters_infill_qualified=rounded_infill,
                     seam_infill_qualified=ender_brush_infill or "seam" in modes,
                     support_infill_qualified=ender_brush_infill or "support" in modes,
                     seam_support_infill_qualified=ender_brush_infill or "seam+support" in modes,
                     seam_cutters_qualified=seam_cutters,
                     manual_support_cutter_qualified=support_cutter,
                     auto_blocker_cutter_qualified=brush_qualified and cutters_qualified and _matches_appimage(
                         runtime, receipt, _AUTO_BLOCKER_CUTTER_NATIVE.get((version, machine)),
                     ),
                     auto_enforcer_cutter_qualified=brush_qualified and cutters_qualified and _matches_appimage(
                         runtime, receipt, _AUTO_ENFORCER_CUTTER_NATIVE.get((version, machine)),
                     ),
                     rounded_seam_cutters_qualified=rounded_seam,
                     seam_cutters_infill_qualified=ender_brush_infill and cutters_qualified,
                     rounded_seam_cutters_infill_qualified=rounded_seam_infill,
                     two_model_brush_qualified=ender_brush_infill,
                     multi_model_brush_limit=MAX_PLATE_MODELS if ender_brush_infill else 0,
                     colour_pair_qualified=colour_pair,
                     colour_pair_tower_qualified=colour_pair and colour_tower,
                     colour_pair_support_qualified=colour_pair,
                     colour_support_tower_qualified=colour_pair and colour_tower,
                     colour_pair_support_tower_qualified=colour_pair and colour_tower,
                     multi_model_colour_support_limit=MAX_PLATE_MODELS if colour_pair else 0,
                     mixed_model_colour_support_qualified=colour_pair,
                     colour_plain_companions_qualified=colour_pair,
                     colour_support_companions_qualified=colour_pair,
                     multi_model_colour_limit=MAX_PLATE_MODELS if colour_pair else 0)


def native_placed_stl(plate, raw, *, remaining_faces=_MAX_FACES, xy_bounds=None,
                      xyz_bounds=None, nonprinting=False, face_limit=_MAX_FACES):
    """Validate each baked object separately, then convert corner to Cura XY."""
    if not isinstance(raw, bytes) or len(raw) < 84:
        raise WorkerError("Cura needs prepared binary STL geometry.")
    faces = struct.unpack_from("<I", raw, 80)[0]
    if not 0 < faces <= min(remaining_faces, face_limit) or len(raw) != 84 + faces * _FACET.size:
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
    if not nonprinting and abs(lower[2]) > _TOLERANCE:
        raise CuraPlacementError("Elevated objects are not supported by Cura prepared-plate preview.")
    for minx, miny, maxx, maxy in plate.exclusions:
        if lower[0] < maxx and upper[0] > minx and lower[1] < maxy and upper[1] > miny:
            raise CuraPlacementError("A model overlaps a signed Cura exclusion zone.")
    if xyz_bounds is not None:
        xyz_bounds.append((tuple(lower), tuple(upper)))
    if xy_bounds is not None:
        # Match G-code coordinates, not STL input coordinates.
        ox = plate.width / 2 if plate.centre_origin else 0
        oy = plate.depth / 2 if plate.centre_origin else 0
        xy_bounds.append((lower[0] - ox, lower[1] - oy, upper[0] - ox, upper[1] - oy))
    return bytes(result), faces


class CuraVolumePlacementError(CuraPlacementError):
    """A volume does not overlap the printable model within the signed bed."""


def check_volume_overlap(cutter, model, *, infill=False):
    lo, hi = cutter
    low, high = model
    if not all(min(hi[i], high[i]) - max(lo[i], low[i]) > _TOLERANCE for i in range(3)):
        raise CuraVolumePlacementError("The Cura volume must overlap the printable model.")
    if not infill and all(lo[i] <= low[i] + _TOLERANCE and hi[i] >= high[i] - _TOLERANCE for i in range(3)):
        # This pinches off the unsafe no-op/empty case for first qualification.
        raise CuraVolumePlacementError("The cutter envelope covers the entire printable model.")


class CuraTowerPlacementError(CuraPlacementError):
    """The optional tower is not usable at the requested position."""


def native_prime_tower(plate, position, model_bounds):
    """Convert the Workbench lower-left reserve to Cura's right/front anchor."""
    if not plate.tower_qualified or plate.tools != 2 or plate.centre_origin:
        raise CuraTowerPlacementError("Prime towers are not qualified for this Cura printer.")
    xy = preview_tower_position(position)
    x, y = xy["x"], xy["y"]
    width = CURA_TOWER_FOOTPRINT_MM
    clearance = 4
    guard = (x - clearance, y - clearance, x + width + clearance, y + width + clearance)
    if (guard[0] < 0 or guard[1] < 0 or guard[2] > plate.width or guard[3] > plate.depth
            or any(guard[0] < b[2] and guard[2] > b[0] and guard[1] < b[3] and guard[3] > b[1]
                   for b in (*model_bounds, *plate.exclusions))):
        raise CuraTowerPlacementError("Move the Cura prime tower away from models and bed exclusion zones.")
    radius = CURA_TOWER_BASE_RADIUS_MM
    native = (x + radius + CURA_TOWER_DIAMETER_MM, y + radius)
    return native, (x, y, x + width, y + width)
