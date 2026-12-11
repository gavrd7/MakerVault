"""Worker-only experimental CuraEngine offline STL runner.

This module is NOT exposed by service.py, engine_registry.py, or the web API.
A real deployment must first add an administrator-approved, digest-verified
CuraEngine binary and its matching Cura resource bundle to the worker store.

The isolated container provides the actual OS sandbox. This runner adds
bounded inputs, explicit settings scopes, a hard timeout and G-code checks.
"""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess

from backend.core.slicer_cura_preview_contract import CURA_SPARSE_INFILL_PATTERNS, CURA_TOWER_VOLUME_MAX_MM3

from .runner import (
    MAX_GCODE_BYTES, MAX_MODEL_BYTES, DEFAULT_TIMEOUT_SECONDS,
    MAX_NATIVE_SLICE_TIMEOUT_SECONDS, WorkerError, _output_path, _regular_file,
)
from .stl_validation import validate_stl, StlValidationError
from .cura_gcode_audit import audit_cura_offline_gcode
from .cura_runtime_libraries import verify_staged_cura_libraries

_MODEL = re.compile(r"^(?:input|model_[1-9][0-9]?)\.stl$")
_DEFINITION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}\.def\.json$")
_SETTING = re.compile(r"^[a-z][a-z0-9_]{0,119}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
# A small, inspected subset for *offline basic-slice fixtures*. Do not turn
# this into a general user-facing settings escape hatch. Full Cura setting
# stacks and scripts require their own native validation and provenance.
_SIMPLE_SETTINGS = frozenset({
    "layer_height", "layer_height_0", "wall_line_count", "infill_sparse_density",
    "speed_print", "speed_travel", "material_print_temperature",
    "material_bed_temperature", "material_bed_temperature_layer_0",
    "material_print_temperature_layer_0", "material_initial_print_temperature",
    "material_final_print_temperature", "cool_min_temperature", "support_enable", "support_type",
    "adhesion_type", "machine_width", "machine_depth", "machine_height",
    "machine_center_is_zero", "machine_extruder_count",
    "material_diameter", "retraction_enable", "retraction_amount",
    "magic_fuzzy_skin_enabled", "magic_spiralize", "smooth_spiralized_contours", "adaptive_layer_height_enabled",
    "adaptive_layer_height_variation", "prime_tower_enable",
    "prime_tower_position_x", "prime_tower_position_y",
    "prime_tower_min_volume", "prime_tower_wipe_enabled", "material_standby_temperature",
    "wall_line_width_0", "wall_line_width_x", "machine_nozzle_size", "skin_line_width",
    "roofing_line_width", "flooring_line_width",
    "infill_line_width", "infill_sparse_thickness", "infill_pattern", "infill_line_distance", "infill_angles",
})
_NOZZLE_ADHESION_BOUNDS = {
    "skirt_brim_line_width": (.1, 2),
    "top_layers": (0, 20),
    "bottom_layers": (0, 20),
    "initial_bottom_layers": (0, 20),
    "initial_layer_line_width_factor": (1, 200),
    "skirt_line_count": (0, 20),
    "skirt_height": (1, 20),
    "skirt_gap": (0, 30),
    "skirt_brim_minimal_length": (0, 1000),
    "brim_width": (0, 30),
    "brim_gap": (0, 5),
    "brim_line_count": (0, 100),
    "raft_airgap": (0, 1),
    "layer_0_z_overlap": (0, .5),
    "raft_interface_layers": (1, 4),
    "raft_surface_layers": (1, 4),
    **{f"raft_{stage}_{key}": bounds for stage in ("base", "interface", "surface")
       for key, bounds in {"thickness": (.04, 1.2), "line_width": (.1, 2), "line_spacing": (.1, 4),
                           "margin": (0, 30), "smoothing": (0, 10), "wall_count": (0, 5),
                           "flow": (50, 150), "infill_overlap_mm": (0, .5)}.items()},
    "raft_interface_z_offset": (0, 0),
    "raft_surface_z_offset": (0, 0),
}
_NOZZLE_SUPPORT_NUMBERS = {
    "support_line_width": (.1, 2),
    "support_infill_rate": (0, 100),
    "support_line_distance": (0, 20),
    "support_initial_layer_line_distance": (0, 20),
    "support_infill_sparse_thickness": (.04, .8),
    "support_angle": (0, 89),
    "support_top_distance": (0, 2),
    "support_bottom_distance": (0, 2),
    "support_xy_distance": (0, 5),
    "support_xy_distance_overhang": (0, 5),
    "support_offset": (0, 5),
    "support_wall_count": (0, 5),
    "support_tree_angle": (20, 85),
    "support_tree_angle_slow": (13, 57),
    "support_tree_tip_diameter": (.2, 4),
    "support_tree_top_rate": (10, 30),
    "support_brim_line_count": (0, 100),
    **{f"support_{side}_{key}": bounds
       for side in ("roof", "bottom")
       for key, bounds in {"height": (0, 8), "line_width": (.1, 2),
                           # Two grid directions at 1% density on a .8 mm signed nozzle.
                           "line_distance": (0, 160)}.items()},
}
_NOZZLE_ENUMS = {
    "brim_location": ("outside",),
    "ironing_pattern": ("zigzag",),
    "z_seam_type": ("back", "shortest", "random"),
    "z_seam_position": ("back",),
    "z_seam_corner": ("z_seam_corner_weighted",),
    "support_structure": ("normal", "tree"),
    "support_type": ("everywhere", "buildplate"),
    "support_tree_rest_preference": ("graceful", "buildplate"),
    "support_pattern": ("zigzag",),
    "support_roof_pattern": ("grid",),
    "support_bottom_pattern": ("grid",),
}
_NOZZLE_SUPPORT_FLAGS = frozenset({"support_roof_enable", "support_bottom_enable", "support_brim_enable"})
_NOZZLE_IRON_FLAGS = frozenset({"ironing_enabled", "ironing_only_highest_layer", "ironing_monotonic"})
_NOZZLE_IRON_NUMBERS = {
    "ironing_line_spacing": (.1, .1), "ironing_flow": (10, 10),
    "ironing_inset": (0, 2), "speed_ironing": (1 / 3, 500 / 3),
}
_NOZZLE_SEAM_FLAGS = frozenset({"z_seam_relative", "z_seam_on_vertex", "layer_start_at_z_seam"})
_NOZZLE_EXTERIOR_PATTERNS = frozenset({"roofing_pattern", "flooring_pattern", "top_bottom_pattern_0"})
_NOZZLE_EXTERIOR_FLAGS = frozenset({"roofing_monotonic", "flooring_monotonic"})
_NOZZLE_EXTERIOR_BOUNDS = {
    "roofing_layer_count": (1, 1), "flooring_layer_count": (1, 1),
    "roofing_line_width": (.1, 2), "flooring_line_width": (.1, 2),
    "roofing_material_flow": (100, 100), "flooring_material_flow": (100, 100),
    "speed_roofing": (1, 250), "speed_flooring": (1, 250),
}
_NOZZLE_PLATE_SPEED_BOUNDS = {
    **dict.fromkeys(("speed_wall_0", "speed_wall_x", "speed_infill", "speed_wall_0_roofing",
                     "speed_wall_x_roofing", "speed_wall_0_flooring", "speed_wall_x_flooring",
                     "speed_print_layer_0"), (5, 150)),
    "speed_travel_layer_0": (10, 300),
}
_NOZZLE_PATH_BOUNDS = {**_NOZZLE_PLATE_SPEED_BOUNDS, **_NOZZLE_EXTERIOR_BOUNDS, **_NOZZLE_ADHESION_BOUNDS, **_NOZZLE_SUPPORT_NUMBERS, **_NOZZLE_IRON_NUMBERS,
                       "z_seam_x": (0, 0), "z_seam_y": (10, 1000)}
CURA_OBJECT_EXTERNAL_FUZZY = {
    "magic_fuzzy_skin_enabled": True,
    "magic_fuzzy_skin_outside_only": True,
    "magic_fuzzy_skin_thickness": .3,
    "magic_fuzzy_skin_point_dist": .8,
}
_SIMPLE_SETTINGS |= frozenset(CURA_OBJECT_EXTERNAL_FUZZY)
_SIMPLE_SETTINGS |= (frozenset(_NOZZLE_PATH_BOUNDS) | frozenset(_NOZZLE_ENUMS) | _NOZZLE_SUPPORT_FLAGS
                     | _NOZZLE_IRON_FLAGS | _NOZZLE_SEAM_FLAGS | _NOZZLE_EXTERIOR_FLAGS | _NOZZLE_EXTERIOR_PATTERNS)

# CuraEngine CLI supports a mesh-specific -s context after -l.
# These native geometry roles are exploratory until real cutter and support
# semantics are confirmed; they are never enabled by the HTTP service.
_MESH_FLAGS = frozenset({"cutting_mesh", "infill_mesh", "anti_overhang_mesh", "support_mesh"})


def _checked_literal(key, value):
    if not isinstance(key, str) or key not in _SIMPLE_SETTINGS or not _SETTING.fullmatch(key):
        raise WorkerError("Unsupported Cura offline setting.")
    if key == "material_standby_temperature" and (
            type(value) not in (int, float) or not 0 <= value <= 350):
        raise WorkerError("Invalid Cura standby temperature.")
    if key == "prime_tower_min_volume" and (
            type(value) not in (int, float) or not 0 <= value <= CURA_TOWER_VOLUME_MAX_MM3):
        raise WorkerError("Invalid Cura prime tower minimum volume.")
    if key == "prime_tower_wipe_enabled" and type(value) is not bool:
        raise WorkerError("Invalid Cura prime tower wipe.")
    if key in ("wall_line_width_0", "wall_line_width_x", "machine_nozzle_size", "skin_line_width",
               "roofing_line_width", "flooring_line_width", "infill_line_width", "infill_sparse_thickness", "infill_line_distance"):
        lower, upper = ((0, 1000) if key == "infill_line_distance" else
                        (.04, .8) if key == "infill_sparse_thickness" else (.1, 2))
        if type(value) not in (int, float) or not math.isfinite(value) or not lower <= value <= upper:
            raise WorkerError("Cura path width, spacing or height is outside the reviewed literal bounds.")
    if key in CURA_OBJECT_EXTERNAL_FUZZY and (
            (type(value) is not bool if key == "magic_fuzzy_skin_enabled" else
             type(value) is not type(CURA_OBJECT_EXTERNAL_FUZZY[key]) or value != CURA_OBJECT_EXTERNAL_FUZZY[key])):
        raise WorkerError("Unsupported Cura external fuzzy-skin literal.")
    if key in _NOZZLE_PATH_BOUNDS:
        lower, upper = _NOZZLE_PATH_BOUNDS[key]
        is_count = key.endswith(("_count", "_layers")) or key == "skirt_height"
        if ((type(value) is not int if is_count else type(value) not in (int, float))
                or not math.isfinite(value) or not lower <= value <= upper):
            raise WorkerError("Cura path setting is outside the reviewed literal bounds.")
    if ((key in _NOZZLE_IRON_FLAGS and type(value) is not bool)
            or (key == "ironing_monotonic" and value is not False)):
        raise WorkerError("Unsupported Cura top-surface ironing setting.")
    if key in _NOZZLE_SEAM_FLAGS and (type(value) is not bool or (key != "z_seam_relative" and value)):
        raise WorkerError("Unsupported Cura native seam flag.")
    if ((key in _NOZZLE_ENUMS and value not in _NOZZLE_ENUMS[key])
            or (key in _NOZZLE_SUPPORT_FLAGS and type(value) is not bool)):
        raise WorkerError("Unsupported Cura nozzle witness setting.")
    if ((key in _NOZZLE_EXTERIOR_PATTERNS and value not in ("lines", "concentric", "zigzag"))
            or (key in _NOZZLE_EXTERIOR_FLAGS and (type(value) is not bool
                                                 or (key == "flooring_monotonic" and value)))):
        raise WorkerError("Unsupported Cura native exterior surface literal.")
    if key == "infill_pattern" and value not in CURA_SPARSE_INFILL_PATTERNS:
        raise WorkerError("Unsupported Cura nozzle witness infill pattern.")
    if key == "infill_angles":
        if value not in ("[]", "[0]", "[0,60,120]"):
            raise WorkerError("Unsupported Cura nozzle witness infill angles.")
        return key + "=" + value
    if type(value) is bool:
        literal = "true" if value else "false"
    elif type(value) in (int, float) and math.isfinite(value):
        literal = str(value)
    elif type(value) is str and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", value):
        literal = value
    else:
        raise WorkerError("Cura offline setting value is not a bounded literal.")
    return key + "=" + literal


def _digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _regular_definition(resource_root, definition, expected_sha, parent_hashes=None):
    if not isinstance(definition, str) or not _DEFINITION.fullmatch(definition):
        raise WorkerError("Invalid Cura definition identity.")
    if not isinstance(expected_sha, str) or not _SHA.fullmatch(expected_sha):
        raise WorkerError("Invalid Cura definition digest.")
    root = Path(resource_root)
    if not root.is_absolute() or root.is_symlink() or not root.is_dir():
        raise WorkerError("Cura definition bundle is unavailable.")
    resolved_root = root.resolve(strict=True)
    # Both the resource root and definitions directory must be managed by an
    # administrator. Reject symlinks even when the referenced bytes match.
    definitions = root / "definitions"
    candidate = definitions / definition
    if definitions.is_symlink() or candidate.is_symlink() or not candidate.is_file():
        raise WorkerError("Cura definition is missing or unsafe.")
    if not candidate.resolve(strict=True).is_relative_to(resolved_root):
        raise WorkerError("Cura definition escaped its resource root.")
    size = candidate.stat().st_size
    if not 0 < size <= 1024 * 1024 or _digest(candidate) != expected_sha:
        raise WorkerError("Cura definition digest mismatch.")
    if parent_hashes is None:
        parent_hashes = {}
    if not isinstance(parent_hashes, dict) or len(parent_hashes) > 12:
        raise WorkerError("Invalid Cura parent definition manifest.")
    visited = set()
    current = candidate
    for _depth in range(12):
        if current.name in visited:
            raise WorkerError("Cura machine definition inheritance cycle.")
        visited.add(current.name)
        try:
            source = json.loads(current.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, ValueError):
            raise WorkerError("Malformed Cura machine definition.") from None
        if (not isinstance(source, dict) or type(source.get("version")) is not int
                or source["version"] != 2 or not isinstance(source.get("name"), str)):
            raise WorkerError("Unsupported Cura machine definition.")
        parent = source.get("inherits")
        if parent is None:
            return candidate
        if not isinstance(parent, str) or not _DEFINITION.fullmatch(parent + ".def.json"):
            raise WorkerError("Invalid Cura inherited definition identifier.")
        filename = parent + ".def.json"
        digest = parent_hashes.get(filename)
        if not isinstance(digest, str) or not _SHA.fullmatch(digest):
            raise WorkerError("Unverified Cura inherited definition.")
        current = definitions / filename
        if (current.is_symlink() or not current.is_file()
                or not current.resolve(strict=True).is_relative_to(resolved_root)
                or not 0 < current.stat().st_size <= 1024 * 1024
                or _digest(current) != digest):
            raise WorkerError("Cura inherited definition digest mismatch.")
    raise WorkerError("Cura definition ancestry exceeds the depth limit.")


def cura_offline_command(binary, workdir, resource_root, *,
                         definition, definition_sha256, binary_sha256,
                         settings=None, extra_models=(), extruder_count=1,
                         parent_hashes=None, extruder_settings=None,
                         loader_mode=None, library_hashes=None,
                         mesh_settings=None, _preserve_placement=False, _first_tool=0, _infill_region_density=None, _queued_job=False):
    """Prepare a single-model fixture command; does not execute anything.

    The expected hashes must originate from the installed, reviewed worker
    release manifest, never the end-user payload.
    """
    binary = Path(binary)
    workdir = Path(workdir)
    if not binary.is_absolute() or binary.is_symlink() or not binary.is_file() or not os.access(binary, os.X_OK):
        raise WorkerError("Approved CuraEngine executable is unavailable.")
    if not isinstance(binary_sha256, str) or not _SHA.fullmatch(binary_sha256):
        raise WorkerError("Invalid CuraEngine executable digest.")
    if _digest(binary) != binary_sha256:
        raise WorkerError("CuraEngine executable digest mismatch.")
    if not workdir.is_absolute() or workdir.is_symlink() or not workdir.is_dir():
        raise WorkerError("Cura offline scratch directory is invalid.")
    from .resource_budget import model_input_budget
    model_limit = model_input_budget() if _queued_job else MAX_MODEL_BYTES
    model = _regular_file(workdir, "input.stl", model_limit)
    try:
        validate_stl(model.read_bytes())
    except StlValidationError:
        raise WorkerError("Cura offline STL model is invalid.") from None
    if type(extruder_count) is not int or not 1 <= extruder_count <= 16:
        raise WorkerError("Invalid Cura extruder count.")
    if type(_first_tool) is not int or not 0 <= _first_tool < extruder_count:
        raise WorkerError("Invalid Cura first model tool.")
    if not isinstance(extra_models, (tuple, list)) or len(extra_models) > 11:
        raise WorkerError("Invalid Cura offline model list.")
    seen = {"input.stl"}
    validated_models = []
    for entry in extra_models:
        if (not isinstance(entry, (tuple, list)) or len(entry) != 2
                or type(entry[0]) is not str or not _MODEL.fullmatch(entry[0])
                or entry[0] in seen or type(entry[1]) is not int
                or not 0 <= entry[1] < extruder_count):
            raise WorkerError("Invalid Cura offline mesh assignment.")
        seen.add(entry[0])
        candidate = _regular_file(workdir, entry[0], model_limit)
        try:
            validate_stl(candidate.read_bytes())
        except StlValidationError:
            raise WorkerError("Cura offline STL model is invalid.") from None
        validated_models.append((candidate, entry[1]))
    _output_path(workdir)
    definition_path = _regular_definition(resource_root, definition, definition_sha256,
                                          parent_hashes=parent_hashes)
    if settings is None:
        settings = {}
    if not isinstance(settings, dict) or len(settings) > len(_SIMPLE_SETTINGS):
        raise WorkerError("Cura offline settings are invalid.")
    if any(not isinstance(key, str) for key in settings):
        raise WorkerError("Invalid Cura offline setting key.")
    if "material_standby_temperature" in settings:
        raise WorkerError("Cura standby must be scoped to a native tool.")
    if "machine_extruder_count" in settings:
        if type(settings["machine_extruder_count"]) is not int or settings["machine_extruder_count"] != extruder_count:
            raise WorkerError("Cura machine extruder count does not match the fixture.")
    if loader_mode is None:
        if library_hashes is not None:
            raise WorkerError("Cura libraries require an explicit reviewed loader mode.")
        command = [str(binary), "slice", "--force-read-parent", "-j", str(definition_path)]
    elif loader_mode == "system-elf":
        # Cura 5.14 ships a relative PT_INTERP with an outdated compatibility
        # libc. Invoke the pinned worker OS loader with only the verified
        # signed-release application libs, never an arbitrary search path.
        loader = verify_staged_cura_libraries(binary.parent, library_hashes)
        command = [*loader, str(binary), "slice", "--force-read-parent", "-j", str(definition_path)]
    else:
        raise WorkerError("Unsupported Cura runtime loader mode.")
    # Inherit Cura defaults from the checked machine definition; these
    # overrides are strictly literal and are not Cura/Uranium expressions.
    for key in sorted(settings):
        command.extend(("-s", _checked_literal(key, settings[key])))
    if _preserve_placement:
        # Transforms are already baked from the editor. Do not apply native
        # shrinkage a second time or switch into sequential print planning.
        command.extend(("-s", "print_sequence=all_at_once",
                        "-s", "material_shrinkage_percentage_xy=100",
                        "-s", "material_shrinkage_percentage_z=100"))
    # CuraEngine's -s target is context-sensitive. Extruder settings belong
    # after -eN and before selecting a mesh with -l.
    if extruder_settings is None:
        extruder_settings = {}
    if not isinstance(extruder_settings, dict) or len(extruder_settings) > extruder_count:
        raise WorkerError("Invalid Cura extruder settings map.")
    if any(type(index) is not int or not 0 <= index < extruder_count
           for index in extruder_settings):
        raise WorkerError("Invalid Cura extruder settings index.")
    for index in sorted(extruder_settings):
        scoped = extruder_settings[index]
        if not isinstance(scoped, dict) or len(scoped) > len(_SIMPLE_SETTINGS):
            raise WorkerError("Invalid Cura extruder settings.")
        if any(type(key) is not str for key in scoped):
            raise WorkerError("Invalid Cura extruder setting key.")
        command.append("-e" + str(index))
        for key in sorted(scoped):
            if key == "machine_extruder_count":
                raise WorkerError("Cura extruder cannot override machine topology.")
            command.extend(("-s", _checked_literal(key, scoped[key])))
    if mesh_settings is None:
        mesh_settings = {}
    if (not isinstance(mesh_settings, dict) or len(mesh_settings) > len(seen)
            or any(type(name) is not str or name not in seen for name in mesh_settings)):
        raise WorkerError("Invalid Cura native per-mesh settings map.")
    for name, overrides in mesh_settings.items():
        if not isinstance(overrides, dict) or not overrides:
            raise WorkerError("Unsupported Cura native per-mesh settings.")
        keys = overrides.keys()
        density_keys = {"infill_pattern", "infill_sparse_density", "infill_line_distance"}
        fuzzy_keys = keys & CURA_OBJECT_EXTERNAL_FUZZY.keys()
        shell_keys = keys & {"top_layers", "bottom_layers", "initial_bottom_layers"}
        if not keys.isdisjoint({"wall_line_count", "support_enable", *density_keys, *fuzzy_keys, *shell_keys}):
            walls = overrides.get("wall_line_count")
            density = overrides.get("infill_sparse_density")
            if (not _preserve_placement or extruder_count != 1 or _infill_region_density is not None
                    or keys - {"wall_line_count", "support_enable"} - fuzzy_keys - shell_keys not in (set(), density_keys)
                    or any(type(overrides[k]) is not int or not 0 <= overrides[k] <= 20 for k in shell_keys)
                    or overrides.get("bottom_layers") != overrides.get("initial_bottom_layers")
                    or (fuzzy_keys and not (
                        overrides.get("magic_fuzzy_skin_enabled") is True and fuzzy_keys == CURA_OBJECT_EXTERNAL_FUZZY.keys()
                        and all(type(overrides[k]) is type(v) and overrides[k] == v for k, v in CURA_OBJECT_EXTERNAL_FUZZY.items())
                        or fuzzy_keys == {"magic_fuzzy_skin_enabled"} and overrides["magic_fuzzy_skin_enabled"] is False
                    ))
                    or ("support_enable" in keys and type(overrides["support_enable"]) is not bool)
                    or ("wall_line_count" in keys and (type(walls) is not int or not 1 <= walls <= 12))
                    or (density_keys <= keys and (
                        type(density) not in (int, float) or not (density == 0 or 1 <= density <= 100)))):
                raise WorkerError("Unsupported Cura native printable model settings.")
            for key, value in overrides.items():
                _checked_literal(key, value)
            continue
        if keys - _MESH_FLAGS or any(type(value) is not bool for value in overrides.values()):
            raise WorkerError("Unsupported Cura native per-mesh modifier settings.")
        # Cura 5.14 removes cutting_mesh from an extruder-tagged cutter after
        # carving, treating the intersection as a new printable. Keep the
        # no-support cutter non-printing through the later model pass.
        subtractive = _preserve_placement and overrides == {"cutting_mesh": True, "anti_overhang_mesh": True}
        if not subtractive and sum(bool(overrides.get(key)) for key in (
                "cutting_mesh", "infill_mesh", "anti_overhang_mesh")) > 1:
            raise WorkerError("Conflicting Cura native nonprinting mesh roles.")
    if _infill_region_density is not None:
        from backend.core.slicer_cura_preview_contract import MAX_CURA_CUTTERS, preview_infill_density
        density = preview_infill_density(_infill_region_density)
        # The sole infill region is always last. Every previous auxiliary
        # mesh must be an independently scoped, non-printing negative cutter.
        if (not _preserve_placement or extruder_count != 1
                or not 1 <= len(validated_models) <= 1 + MAX_CURA_CUTTERS
                or mesh_settings != {path.name: {"cutting_mesh": True, "anti_overhang_mesh": True}
                                     for path, _ in validated_models[:-1]}):
            raise WorkerError("Cura infill modifiers require one separately scoped mesh after any cutters.")
        # Cura CLI does not run Uranium's formula for infill_line_distance.
        # A reviewed 0.4 mm grid uses two lines per period. Zero walls and
        # skin layers prevent the region from generating extra interior walls.
        # At 100%, use adjacent lines at full width. Grid crossings count
        # the same material twice and would not produce a solid raster.
        full = density == 100
        pattern = "lines" if full else "grid"
        distance = 0.4 if full else round(80 / density, 6) if density else 0
        infill_controls = ("infill_mesh=true", "wall_line_count=0", "top_layers=0", "bottom_layers=0",
                           f"infill_pattern={pattern}", "infill_line_width=0.4",
                           f"infill_sparse_density={density}", f"infill_line_distance={distance}")
    else:
        infill_controls = ()

    def append_mesh_scope(filename):
        if _preserve_placement:
            command.extend(("-s", "center_object=false",
                            "-s", "mesh_position_x=0", "-s", "mesh_position_y=0",
                            "-s", "mesh_position_z=0"))
        for key, value in sorted(mesh_settings.get(filename, {}).items()):
            command.extend(("-s", _checked_literal(key, value) if key not in _MESH_FLAGS
                            else key + "=" + ("true" if value else "false")))
    if extruder_count == 1:
        command.extend(("-l", str(model)))
    else:
        command.extend((f"-e{_first_tool}", "-l", str(model)))
    append_mesh_scope("input.stl")
    for candidate, extruder in validated_models:
        command.extend(("-e" + str(extruder), "-l", str(candidate)))
        append_mesh_scope(candidate.name)
        if candidate == validated_models[-1][0]:
            for control in infill_controls:
                command.extend(("-s", control))
    command.extend(("-o", str(workdir / "output.gcode")))
    return command


def run_cura_offline(binary, workdir, resource_root, *,
                     definition, definition_sha256, binary_sha256,
                     settings=None, extra_models=(), extruder_count=1,
                     parent_hashes=None, extruder_settings=None,
                     loader_mode=None, library_hashes=None,
                     mesh_settings=None, _preserve_placement=False, _first_tool=0,
                     _infill_region_density=None, timeout_seconds=DEFAULT_TIMEOUT_SECONDS,
                     _runtime_lease_fd=None, _queued_job=False):
    """Run only a manually provisioned, pinned CuraEngine offline fixture.

    The normal MakerVault authenticated service deliberately does not expose
    this yet. Physical printer submission is never performed.
    """
    if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= MAX_NATIVE_SLICE_TIMEOUT_SECONDS:
        raise WorkerError("Invalid CuraEngine timeout.")
    command = cura_offline_command(
        binary, workdir, resource_root, definition=definition,
        definition_sha256=definition_sha256, binary_sha256=binary_sha256,
        settings=settings, extra_models=extra_models, extruder_count=extruder_count,
        parent_hashes=parent_hashes, extruder_settings=extruder_settings,
        loader_mode=loader_mode, library_hashes=library_hashes,
        mesh_settings=mesh_settings, _preserve_placement=_preserve_placement, _first_tool=_first_tool,
        _infill_region_density=_infill_region_density, _queued_job=_queued_job,
    )
    scratch = Path(workdir)
    # Cura's native machine definitions inherit from definitions/, while
    # referenced extruder train definitions reside in extruders/. Restrict
    # search directories to these exact reviewed release-local directories.
    resource_path = Path(resource_root)
    definitions_path = resource_path / "definitions"
    extruders_path = resource_path / "extruders"
    if definitions_path.is_symlink() or not definitions_path.is_dir() or extruders_path.is_symlink():
        raise WorkerError("Unsafe Cura native definition search directories.")
    search_paths = [str(definitions_path)]
    if extruders_path.exists():
        if not extruders_path.is_dir():
            raise WorkerError("Malformed Cura native extruder resource directory.")
        search_paths.append(str(extruders_path))
    proc = None
    try:
        proc = subprocess.Popen(
            command, cwd=str(scratch),
            env={
                "HOME": str(scratch), "TMPDIR": str(scratch),
                "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
                "PATH": "/usr/bin:/bin",
                # CuraEngine resolves inherited definition IDs relative to
                # this administrator-provisioned, version-matched folder.
                "CURA_ENGINE_SEARCH_PATH": os.pathsep.join(search_paths),
            },
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
            pass_fds=() if _runtime_lease_fd is None else (_runtime_lease_fd,),
        )
        try:
            proc.communicate(timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate()
            raise WorkerError("CuraEngine offline slice timed out.") from None
        if proc.returncode != 0:
            raise WorkerError("CuraEngine offline slice failed.")
        from .resource_budget import gcode_output_budget
        output = _regular_file(scratch, "output.gcode", gcode_output_budget() if _queued_job else MAX_GCODE_BYTES)
        audit = audit_cura_offline_gcode(output)
        return {
            "status": "completed",
            "gcode_path": str(output),
            "bytes": output.stat().st_size,
            "audit": audit,
        }
    except OSError as exc:
        raise WorkerError("Could not launch the approved CuraEngine fixture.") from exc
