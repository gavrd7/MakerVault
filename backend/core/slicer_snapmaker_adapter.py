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
PENDING_NATIVE_FIXTURES = frozenset({
    "slice_stl", "slice_3mf", "multi_object", "multi_tool", "tool_change",
    "colour_paint", "support_paint", "seam_paint", "fuzzy_skin_paint",
    "variable_layer_profile", "modifier_volumes", "negative_volumes",
    "prime_tower", "physical_submission",
})


class SnapmakerMappingError(ValueError):
    pass


def mapping_contract(engine, version):
    """Describe deterministic shared routes without advertising engine readiness."""
    if engine != ENGINE or version != CATALOGUE_VERSION:
        raise SnapmakerMappingError("Select the exact reviewed Snapmaker Orca profile catalogue.")
    return {
        "engine": ENGINE,
        "version": version,
        "upstream": UPSTREAM,
        "profile_family": PROFILE_FAMILY,
        "shared_routes": dict(SHARED_MAPPINGS),
        "pending_binary_fixtures": sorted(PENDING_NATIVE_FIXTURES),
        "native_execution_verified": False,
        "printer_submission_verified": False,
    }


def prepare_job_profiles(*, engine, version, process, filament, plate,
                         plate_objects, process_overrides, printer_profile=None):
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
    # Avoid silently discarding edits until the fork's native 3MF contract is
    # qualified. Single-material appearance colour is independently allowed.
    for item in plate_objects:
        if any(item.get(key) for key in (
            "colour_paint", "support_paint", "seam_paint",
            "fuzzy_skin_paint", "variable_layer_profile", "modifier_volumes"
        )):
            raise SnapmakerMappingError(
                "Snapmaker Orca native painting/modifier export requires a verified fixture."
            )
    try:
        derived_process, derived_filament = apply_orca_job_overrides(
            process, filament, plate, plate_objects, printer_profile=printer_profile
        )
        derived_process = apply_process_overrides(
            derived_process, process_overrides or {}
        )
    except (ValueError, TypeError, UnicodeDecodeError) as exc:
        raise SnapmakerMappingError(str(exc)) from exc
    return derived_process, derived_filament
