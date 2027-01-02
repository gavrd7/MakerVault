"""Snapmaker Orca integration contract built on MakerVault's existing Orca adapters.

Keep the upstream executable, official presets, and engine identity separate
from OrcaSlicer.  Shared JSON settings are reusable; native 3MF, U1 toolchanges,
paint and firmware submission require exact Snapmaker 2.4.1 fixture proof.
No code in this module downloads, builds, or launches a slicer.
"""
from .slicer_native_overrides import apply_orca_job_overrides
from .slicer_process_settings import apply_process_overrides

ENGINE = "snapmakerorca"
CATALOGUE_VERSION = "2.4.1"
UPSTREAM = "Snapmaker/OrcaSlicer"
PROFILE_FAMILY = "orca-json"

# Classification is a routing plan, *not* execution approval.
# Setting compatibility can be tested without claiming that the firmware
# implements any of these features or that a print may be submitted.
SHARED_MAPPINGS = {
    "profile_inheritance": "slicer_native_resolution.resolved_native_profile",
    "process_controls": "slicer_process_settings.apply_process_overrides",
    "build_plate": "slicer_native_overrides.apply_orca_job_overrides",
    "single_material_colour": "slicer_native_overrides.apply_orca_job_overrides",
    "model_placement": "slicer_plate_3mf",
    "layer_preview": "slicer_layer_preview",
    "mesh_thumbnails": "slicer_mesh_thumbnails",
    "material_topology": "slicer_material_routing",
}
VERIFIED_OFFLINE_FIXTURES = frozenset({
    "slice_stl", "slice_3mf", "multi_object", "per_object_wall_infill",
    "two_tool_deposition", "four_tool_deposition",
    "mixed_two_tool_object_wall_infill", "single_model_variable_layers",
    "single_model_axis_aligned_negative_box", "native_two_tool_prime_tower",
    "native_independent_toolhead_prime_volume",
    "single_model_native_component_colour_two_four",
    "single_model_native_support_enforcer", "single_model_native_fuzzy_paint",
    "single_model_native_front_seam_enforcer", "single_model_native_vertical_seam_enforcer",
    "single_model_native_support_blocker", "vertical_seam_blockers",
    "mixed_support_enforcer_and_blocker", "independent_variable_layer_schedules",
    "seam_with_support_and_fuzzy", "seam_with_primitive_cutters",
    "painted_model_groups", "painted_primitive_regions", "painted_variable_layers",
    "colour_support_fuzzy_native_region", "single_model_colour_support_fuzzy", "native_primitive_regions", "composite_negative_volumes",
})
PENDING_NATIVE_FIXTURES = frozenset({
    "physical_tool_change", "larger_painted_model_groups",
    "unqualified_semantic_combinations", "unqualified_modifier_combinations",
    "custom_prime_tower_settings", "custom_flushing", "physical_submission",
})


class SnapmakerMappingError(ValueError):
    pass


def mapping_contract(engine, version):
    """Describe deterministic shared routes without advertising engine readiness."""
    if engine != ENGINE or version not in {CATALOGUE_VERSION, "2.4.3"}:
        raise SnapmakerMappingError("Select the exact reviewed Snapmaker Orca profile catalogue.")
    verified = (VERIFIED_OFFLINE_FIXTURES if version == CATALOGUE_VERSION else
                frozenset({"slice_stl", "slice_3mf", "multi_object", "two_tool_deposition", "four_tool_deposition", "native_two_tool_prime_tower"}))
    pending = PENDING_NATIVE_FIXTURES | (VERIFIED_OFFLINE_FIXTURES - verified)
    return {
        "engine": ENGINE,
        "version": version,
        "upstream": UPSTREAM,
        "profile_family": PROFILE_FAMILY,
        "shared_routes": dict(SHARED_MAPPINGS),
        "pending_binary_fixtures": sorted(pending),
        "verified_offline_fixtures": sorted(verified),
        "native_execution_verified": True,
        "printer_submission_verified": False,
    }


SEMANTIC_KEYS = ("support_paint", "seam_paint", "fuzzy_skin_paint")


def semantic_channels(item):
    return tuple(key for key in SEMANTIC_KEYS if (item.get(key) or {}).get("regions"))


def independent_layer_schedules(plate_objects):
    """Different explicit Z ranges cannot share the U1 native prime tower."""
    from .slicer_variable_layers import validate_variable_layer_profile
    schedules = set()
    for item in plate_objects:
        profile = item.get("variable_layer_profile") or {"version": 1, "bands": []}
        bands = validate_variable_layer_profile(profile)["bands"]
        schedules.add(tuple((b["from_mm"], b["to_mm"], b["layer_mm"]) for b in bands))
    return len(schedules) > 1


def check_profile_compatibility(printer, process, filament):
    """Require exact native machine identity; never match by printer brand."""
    import json
    try:
        machine = json.loads(printer)
        native_process = json.loads(process)
        native_filament = json.loads(filament)
    except (ValueError, TypeError, UnicodeDecodeError) as exc:
        raise SnapmakerMappingError("Invalid native Snapmaker preset JSON.") from exc
    if not all(isinstance(v, dict) for v in (machine, native_process, native_filament)):
        raise SnapmakerMappingError("Invalid native Snapmaker preset objects.")
    machine_name = machine.get("name")
    if not isinstance(machine_name, str) or not machine_name:
        raise SnapmakerMappingError("Native Snapmaker machine name is missing.")
    for kind, candidate in (("process", native_process), ("filament", native_filament)):
        allowed = candidate.get("compatible_printers") or []
        if not isinstance(allowed, list) or any(not isinstance(v, str) for v in allowed):
            raise SnapmakerMappingError("Invalid native Snapmaker compatibility declaration.")
        if allowed and machine_name not in allowed:
            raise SnapmakerMappingError(
                "The selected Snapmaker " + kind + " preset is not compatible with this native printer. "
                "Choose a matching " + kind + " preset for the selected printer and nozzle."
            )


def prepare_job_profiles(*, engine, version, process, filament, plate,
                         plate_objects, process_overrides, printer_profile=None, printer=None,
                         native_painted=False, native_semantic=None, native_multitool=False):
    """Apply existing MakerVault editor controls to ephemeral native JSON.

    This is the native-setting preparation step, not an executable slicing
    permission. Stored profile bytes are never modified. Material palette,
    U1 toolhead topology and painting require a separate audited worker route.
    """
    mapping_contract(engine, version)
    if not isinstance(plate_objects, list) or len(plate_objects) > 200:
        raise SnapmakerMappingError("Invalid Snapmaker plate objects.")
    if any(not isinstance(item, dict) for item in plate_objects):
        raise SnapmakerMappingError("Invalid Snapmaker plate object.")
    if native_semantic == "plate":
        modes = {key for obj in plate_objects for key in semantic_channels(obj)}
        if not modes or not 1 <= len(plate_objects) <= 200:
            raise SnapmakerMappingError("Invalid native Snapmaker semantic painting request.")
    else:
        modes = ({"support_paint", "fuzzy_skin_paint"} if native_semantic == "support_fuzzy"
                 else {native_semantic} if native_semantic else set())
        if modes and (len(plate_objects) != 1 or modes != set(semantic_channels(plate_objects[0]))):
            raise SnapmakerMappingError("Invalid native Snapmaker semantic painting request.")
    # Avoid silently discarding edits until the fork's native 3MF contract is
    # qualified. Single-material appearance colour is independently allowed.
    if printer is not None:
        check_profile_compatibility(printer, process, filament)
    for item in plate_objects:
        # A draft may contain empty annotation containers after a user
        # opens and closes a standard MakerVault tool. Only actual native
        # edits should block a slice; never drop populated paint/band/volume
        # geometry without an exact official-binary acceptance fixture.
        actual_paint = any(
            isinstance(item.get(key), dict) and (
                item[key].get("faces") or item[key].get("regions"))
            for key in ("colour_paint", "support_paint", "seam_paint", "fuzzy_skin_paint")
            if not (native_painted and key == "colour_paint") and
               key not in modes
        )
        # Single-material local positive box modifiers and one independent
        # negative box passed the official U1 2.4.1 native worker and
        # corresponding regional deposition audits. The dedicated modifier
        # validator still rejects unqualified volumes and combinations.
        if native_painted and (
                not 1 <= len(plate_objects) <= 200 or
                not any((obj.get("colour_paint") or {}).get("regions") for obj in plate_objects) or
                (item.get("colour_paint") or {}).get("faces")):
            raise SnapmakerMappingError("Unqualified Snapmaker native painted project.")
        if actual_paint:
            raise SnapmakerMappingError(
                "Snapmaker Orca native painting requires a verified fixture."
            )
        # The exact official v2.4.1 U1 CLI applied two independent
        # layer_config_ranges.xml bands (0.12/0.24mm). Shared execution
        # admission still restricts this to one upright/unscaled model;
        # the existing post-slice G-code audit checks both actual heights.
    try:
        derived_process, derived_filament = apply_orca_job_overrides(
            process, filament, plate, plate_objects, printer_profile=printer_profile
        )
        derived_process = apply_process_overrides(
            derived_process, process_overrides or {}
        )
    except (ValueError, TypeError, UnicodeDecodeError) as exc:
        raise SnapmakerMappingError(str(exc)) from exc
    if native_semantic:
        # Source-native pinned U1 A/B compared unchanged 3MF geometry with
        # and without native annotations. Map onto existing Orca process JSON:
        # manual supports only from paint_supports=4; painted-only fuzzy
        # requires "none" (not disabled_fuzzy), plus native nonzero amplitude.
        import json
        try:
            mapped = json.loads(derived_process)
            if not isinstance(mapped, dict):
                raise ValueError("Invalid native process object.")
            from .slicer_snapmaker_semantic_process import apply_semantic_modes
            apply_semantic_modes(mapped, plate_objects, modes)
            derived_process = json.dumps(
                mapped,ensure_ascii=False,separators=(",",":")).encode("utf-8")
        except (ValueError,TypeError,UnicodeDecodeError) as exc:
            raise SnapmakerMappingError("Invalid Snapmaker native semantic process settings.") from exc
    if any(isinstance(item.get("variable_layer_profile"), dict) and
           item["variable_layer_profile"].get("bands") for item in plate_objects):
        from .slicer_variable_layers import validate_orca_variable_support_compatibility
        try:
            validate_orca_variable_support_compatibility(derived_process, True)
            if (native_multitool or native_painted) and independent_layer_schedules(plate_objects):
                import json
                mapped = json.loads(derived_process)
                mapped["enable_prime_tower"] = "0"
                derived_process = json.dumps(mapped, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        except ValueError as exc:
            raise SnapmakerMappingError(str(exc)) from exc
    # The official 2.4.1 CLI calls normalize_fdm() for each preset before
    # combining machine and process. Its wipe_tower_filament branch dereferences
    # nozzle_diameter unconditionally (PrintConfig.cpp:7892-7897), which
    # SIGSEGVs for native U1 process presets without the machine's nozzle vector.
    # Keep this correction ephemeral, bound to the exact selected machine.
    derived_process, derived_filament = prepare_native_cli_compatibility(
        printer, derived_process, derived_filament
    )
    return derived_process, derived_filament


def native_tool_topology(resolved_printer):
    """Read native tool count from the resolved Snapmaker printer preset.

    The official U1 0.4 nozzle child exposes four nozzle diameters while its
    fdm_U1 parent contains five defaults. The child override, not a global
    'four colour' assumption or parent array, is authoritative.
    This reports slicer tools only; it never establishes physical routing.
    """
    import json
    import math
    try:
        native = json.loads(resolved_printer)
    except (TypeError, ValueError, UnicodeDecodeError) as exc:
        raise SnapmakerMappingError("Invalid resolved Snapmaker machine preset.") from exc
    if not isinstance(native, dict):
        raise SnapmakerMappingError("Invalid resolved Snapmaker machine preset.")
    nozzles = native.get("nozzle_diameter")
    if not isinstance(nozzles, list) or not 1 <= len(nozzles) <= 64:
        raise SnapmakerMappingError("Snapmaker native nozzle topology is missing.")
    try:
        diameters = tuple(float(v) for v in nozzles if not isinstance(v, bool))
    except (ValueError, TypeError, OverflowError) as exc:
        raise SnapmakerMappingError("Invalid native nozzle diameter.") from exc
    if len(diameters) != len(nozzles) or any(
        not math.isfinite(d) or not 0 < d <= 5 for d in diameters
    ):
        raise SnapmakerMappingError("Invalid native nozzle diameter.")
    mmu = native.get("single_extruder_multi_material")
    if mmu not in (None, "0", "1", 0, 1, False, True):
        raise SnapmakerMappingError("Unrecognized native material changer flag.")
    return {
        "native_tool_count": len(diameters),
        "nozzle_diameters_mm": list(diameters),
        "topology": "single_nozzle_changer" if str(mmu) in ("1", "True")
                    else "independent_toolheads" if len(diameters) > 1
                    else "single_nozzle",
        "physical_tool_mapping_verified": False,
        "printer_submission_verified": False,
    }

def prepare_native_cli_compatibility(printer, process, filament):
    """Prepare ephemeral Snapmaker 2.4.1 JSON for its unmodified CLI.

    The fork independently normalizes each imported profile before merging
    machine settings. Supplying the selected native nozzle vector only where
    wipe_tower_filament demands it avoids an upstream null dereference without
    changing any stored preset, printing settings, or actual nozzle topology.
    """
    import json
    try:
        original = [json.loads(process), json.loads(filament)]
    except (ValueError, TypeError, UnicodeDecodeError) as exc:
        raise SnapmakerMappingError("Invalid Snapmaker native CLI preset.") from exc
    if not all(isinstance(row, dict) for row in original):
        raise SnapmakerMappingError("Invalid Snapmaker native CLI preset.")
    if not any("wipe_tower_filament" in row and "nozzle_diameter" not in row
               for row in original):
        return process, filament
    if printer is None:
        raise SnapmakerMappingError("Snapmaker CLI requires the exact selected machine nozzle configuration.")
    topology = native_tool_topology(printer)
    nozzles = topology["nozzle_diameters_mm"]
    fixed = []
    for raw, row in zip((process, filament), original):
        if "wipe_tower_filament" in row and "nozzle_diameter" not in row:
            row["nozzle_diameter"] = list(nozzles)
            encoded = json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            if len(encoded) > 1024 * 1024:
                raise SnapmakerMappingError("Snapmaker native CLI preset exceeds the approved size.")
            fixed.append(encoded)
        else:
            fixed.append(raw)
    return tuple(fixed)


def prepare_native_multitool_palette(printer, process, filament_profiles):
    """Validate an owned ordered U1 palette against the exact native machine.

    The existing MakerVault material router supplies ordered profile bytes,
    tool identities and 3MF geometry; this adapter only checks fork-specific
    native compatibility and applies the proven transient CLI repair. It
    never infers physical head identity from the spool bay or swatch RGB.
    """
    import json
    if (not isinstance(filament_profiles, (list, tuple))
            or not 2 <= len(filament_profiles) <= 16):
        raise SnapmakerMappingError("Snapmaker native palette requires two to sixteen selected tools.")
    native = native_tool_topology(printer)
    # The selected preset, not a hardcoded U1 four-nozzle assumption, limits
    # palette preparation. Slice admission still independently gates unverified
    # topologies to the 2-4 tool native G-code acceptance evidence.
    if native["topology"] != "independent_toolheads" or len(filament_profiles) > native["native_tool_count"]:
        raise SnapmakerMappingError("Native material palette exceeds the machine's independent nozzle topology.")
    try:
        machine = json.loads(printer)
    except (ValueError, TypeError, UnicodeDecodeError) as exc:
        raise SnapmakerMappingError("Invalid native Snapmaker printer preset.") from exc
    machine_name = machine.get("name")
    if not isinstance(machine_name, str) or not machine_name:
        raise SnapmakerMappingError("Native Snapmaker printer identity is missing.")
    resolved = []
    for raw in filament_profiles:
        try:
            material = json.loads(raw)
        except (ValueError, TypeError, UnicodeDecodeError) as exc:
            raise SnapmakerMappingError("Invalid native Snapmaker filament preset.") from exc
        if not isinstance(material, dict):
            raise SnapmakerMappingError("Invalid native Snapmaker filament preset.")
        allowed = material.get("compatible_printers") or []
        if (not isinstance(allowed, list) or any(not isinstance(v, str) for v in allowed)
                or (allowed and machine_name not in allowed)):
            raise SnapmakerMappingError(
                "A Snapmaker native tool filament is not compatible with the selected printer."
            )
        _process, updated = prepare_native_cli_compatibility(printer, process, raw)
        resolved.append(updated)
    return tuple(resolved)
