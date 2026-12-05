"""Map MakerVault semantic paint controls to official Anycubic Orca-family CLI presets.

All semantic facets are authored in the shared 3MF builder; this adapter
sets only the corresponding native process switches. It never rewrites
source geometry, user filament presets, printer macros or physical ACE
addresses. The caller separately verifies exact engine/version qualification.
"""
import json

from .slicer_snapmaker_adapter import semantic_channels
from .slicer_snapmaker_semantic_process import apply_semantic_modes


def qualified_two_model_support(objects):
    """Exact offline 2.0.0.7 shape: independent colour and manual enforcers."""
    if not isinstance(objects, list) or len(objects) != 2:
        return False
    try:
        from .slicer_support_painting import validate_support_paint
        from .slicer_colour_painting import validate_colour_paint
        for row in objects:
            colour = validate_colour_paint(row["colour_paint"])
            if (colour["version"] != 2 or not colour["regions"]
                    or row.get("modifier_volumes") or row.get("negative_volumes")
                    or row.get("process_overrides")
                    or (row.get("variable_layer_profile") or {}).get("bands")
                    or (row.get("seam_paint") or {}).get("regions")
                    or (row.get("fuzzy_skin_paint") or {}).get("regions")
                    or any((row.get(key) or {}).get("faces") for key in
                           ("colour_paint", "support_paint", "seam_paint", "fuzzy_skin_paint"))
                    or abs(float(row.get("rotation_deg", 0))) > 1e-6
                    or abs(float(row.get("z_mm", 0))) > 1e-6
                    or any(abs(float(v)) > 1e-6 for v in row.get("rotation_xyz_deg", [0, 0]))
                    or abs(float(row.get("scale_percent", 100)) - 100) > 1e-6
                    or any(abs(float(v)-100) > 1e-6 for v in row.get("scale_xyz_percent", [100]*3))):
                return False
            if (row.get("support_paint") or {}).get("regions"):
                support = validate_support_paint(row["support_paint"])
                if len(support["regions"]) != 1 or support["regions"][0]["slot"] != 0:
                    return False
                # The native evidence covers horizontal underside patches.
                from .slicer_snapmaker_combined_audit import _polygon_bounds
                for region in support["regions"]:
                    _polygon_bounds({**row, "support_paint": {**support, "regions": [region]}},
                                    "support_paint", bed_width=0, bed_depth=0)
        return any((row.get("support_paint") or {}).get("regions") for row in objects)
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return False


def validate_two_model_support_tools(objects, *, printer_id, bindings):
    from .slicer_native_colour_bindings import native_colour_tool_maps
    maps = native_colour_tool_maps(objects, printer_id=printer_id,
                                   tool_bindings=bindings, maximum_tools=4)
    selected = [{bindings[row["material_slot"]["slot_id"]], *mapping.values()}
                for row, mapping in zip(objects, maps)]
    if (len(bindings) != 4 or set(bindings.values()) != set(range(4))
            or any(len(tools) != 2 for tools in selected)
            or selected[0] & selected[1]):
        raise ValueError("Anycubic independent painted support requires two disjoint tools per model.")
    return selected


def map_anycubic_native_semantics(process_bytes, plate_objects, *, multi_model_qualified=False):
    """Return a process copy with native paint controls only when requested.

    Multi-model mapping is opt-in for a separately qualified plate shape.
    Source transforms, regional overrides and layer schedules remain subject
    to the caller's independent admission and output audits.
    """
    if not isinstance(plate_objects, list) or any(
            not isinstance(row, dict) for row in plate_objects):
        raise ValueError("Anycubic semantic mapping requires one native source model.")
    channels = set()
    for row in plate_objects:
        channels.update(semantic_channels(row))
    if not channels:
        return process_bytes
    if len(plate_objects) > (2 if multi_model_qualified is True else 1):
        raise ValueError("Anycubic semantic mapping requires one native source model or a qualified two-model plate.")
    try:
        native = json.loads(process_bytes)
    except (TypeError, ValueError, UnicodeError) as exc:
        raise ValueError("Invalid native Anycubic process profile.") from exc
    if not isinstance(native, dict):
        raise ValueError("Invalid native Anycubic process profile.")
    if not channels.issubset({"support_paint", "seam_paint", "fuzzy_skin_paint"}):
        raise ValueError("Unknown native Anycubic semantic channel.")
    # Keep the same tested Orca-family process values and selection criteria
    # used for the existing Snapmaker/Orca and Elegoo integrations.
    if len(plate_objects) == 2 and "support_paint" in channels:
        if not qualified_two_model_support(plate_objects):
            raise ValueError("Unqualified Anycubic two-model support combination.")
        native["support_on_build_plate_only"] = "0"
    apply_semantic_modes(native, plate_objects, channels)
    return json.dumps(native, separators=(",", ":")).encode("utf-8")


def map_anycubic_independent_layer_tower(process_bytes, plate_objects, *,
                                        explicit_tower=False):
    """Require a disabled tower for genuinely different two-model Z schedules.

    Native 2.0.0.7 offline A/B verified independent layer heights without a
    prime tower. Never silently override an explicit user tower request, and
    never change Orca-family engines or identical layer schedules.
    """
    from .slicer_snapmaker_adapter import independent_layer_schedules

    if not isinstance(plate_objects, list) or len(plate_objects) != 2 or any(
            not isinstance(row, dict) for row in plate_objects):
        raise ValueError("Anycubic independent layers require two native source models.")
    if not independent_layer_schedules(plate_objects):
        return process_bytes
    if explicit_tower:
        raise ValueError(
            "Anycubic independent model layer schedules cannot use a shared prime tower.")
    try:
        native = json.loads(process_bytes)
    except (TypeError, ValueError, UnicodeError) as exc:
        raise ValueError("Invalid native Anycubic process profile.") from exc
    if not isinstance(native, dict):
        raise ValueError("Invalid native Anycubic process profile.")
    if str(native.get("enable_prime_tower", "1")) != "0":
        raise ValueError(
            "Anycubic independent model layer schedules require the native prime tower disabled.")
    return process_bytes
