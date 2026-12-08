"""Resolve an ordered, owner-scoped native filament palette for future worker use.

This module prepares only verified native preset bytes and tool indices. It
never dispatches jobs, writes printer commands, or enables multi-material
execution; worker support and real-binary acceptance remain separate gates.
"""
import json
import math

from .slicer_material_routing import MaterialRoutingError, plan_material_routes
from .slicer_native_resolution import resolved_native_profile


MAX_NATIVE_TOOLS = 16
MAX_PALETTE_BYTES = 8 * 1024 * 1024


def _qualified_tool_limit(limit):
    """Validate a trusted, internal version-qualified tool count override."""
    if type(limit) is not int or not 2 <= limit <= 64:
        raise MaterialRoutingError("Invalid qualified native palette limit.")
    return limit


def _single_positive_diameter(profile_json):
    """Return the native declared diameter, or None when unavailable."""
    value = profile_json.get("filament_diameter")
    if not isinstance(value, list) or len(value) != 1:
        return None
    try:
        if isinstance(value[0], bool):
            return None
        number = float(value[0])
    except (ValueError, TypeError):
        return None
    return number if math.isfinite(number) and 1 <= number <= 3.5 else None


def resolve_native_material_palette(
    objects, *, printer_id, owner_id, engine, engine_version,
    topology, tool_bindings, native_filament_profiles,
    resolver=resolved_native_profile, maximum_tools=MAX_NATIVE_TOOLS,
):
    """Prepare validated palette bytes in exact zero-based native tool order.

    native_filament_profiles is a sequence of *selected* SlicerProfile records,
    including unused intermediate tool indices. Explicit bindings, not
    physical bay positions or colours, determine model-to-tool assignments.

    All selected native profiles must be owner-scoped, engine/version-matched,
    and structurally valid. Manual approval is not required. The resolved byte blobs are never persisted here.
    No assumption is made that the worker accepts more than one filament.
    """
    if engine not in {"orcaslicer", "bambustudio", "snapmakerorca", "elegooslicer", "anycubicslicernext"}:
        raise MaterialRoutingError("Native multi-filament palette is unavailable for this engine.")
    limit = _qualified_tool_limit(maximum_tools)
    if (not isinstance(native_filament_profiles, (list, tuple))
            or not 2 <= len(native_filament_profiles) <= limit):
        raise MaterialRoutingError("Select two to %d ordered native filament presets." % limit)
    routes = plan_material_routes(
        objects, printer_id=printer_id, topology=topology,
        tool_bindings=tool_bindings,
    )
    colour_maps = native_colour_tool_maps(
        objects, printer_id=printer_id, tool_bindings=tool_bindings,
        maximum_tools=limit)
    painted_tools = {tool for mapping in colour_maps for tool in mapping.values()}
    all_used_tools = {route.tool_index for route in routes} | painted_tools
    if not routes or len(all_used_tools) < 2:
        raise MaterialRoutingError("Multi-material preparation requires at least two used tools.")
    if any(route.tool_index >= len(native_filament_profiles) for route in routes):
        raise MaterialRoutingError("A model selects a native tool without a filament preset.")
    if any(tool >= len(native_filament_profiles) for tool in painted_tools):
        raise MaterialRoutingError("A painted region selects a tool without a native filament preset.")
    if set(tool_bindings.values()) != set(range(len(native_filament_profiles))):
        raise MaterialRoutingError("Every native tool must map to a compatible filament preset.")

    resolved = []
    diameters = []
    total_bytes = 0
    for profile in native_filament_profiles:
        if (getattr(profile, "owner_id", None) != owner_id
                or getattr(profile, "engine", None) != engine
                or getattr(profile, "engine_version", None) != engine_version
                or getattr(profile, "kind", None) != "filament"
                or getattr(profile, "status", None) not in {"candidate", "verified"}):
            raise MaterialRoutingError("A native filament preset is incompatible or missing.")
        try:
            raw = resolver(profile)
            obj = json.loads(raw)
        except (ValueError, TypeError, UnicodeDecodeError, OSError) as exc:
            raise MaterialRoutingError("Could not resolve the native filament preset.") from exc
        if not isinstance(raw, bytes) or not isinstance(obj, dict):
            raise MaterialRoutingError("Invalid resolved native filament preset.")
        diameter = _single_positive_diameter(obj)
        if diameter is None:
            raise MaterialRoutingError("Native filament diameter is missing or invalid.")
        diameters.append(diameter)
        total_bytes += len(raw)
        if total_bytes > MAX_PALETTE_BYTES:
            raise MaterialRoutingError("Native filament palette exceeds the size limit.")
        resolved.append(raw)
    if max(diameters) - min(diameters) > 0.001:
        raise MaterialRoutingError("Mixed filament diameters cannot share one slicing job.")

    return {
        "routes": tuple(routes),
        "native_tool_indices": tuple(route.tool_index for route in routes),
        "expected_tools": tuple(sorted(all_used_tools)),
        "filament_profiles": tuple(resolved),
        "topology": topology,
    }


def ordered_material_profile_ids(bindings, slot_profiles, *, main_profile_id,
                                 maximum_tools=MAX_NATIVE_TOOLS):
    """Return native filament preset IDs in exact tool order, not bay order."""
    limit = _qualified_tool_limit(maximum_tools)
    if (not isinstance(bindings, list) or not isinstance(slot_profiles, list)
            or not 2 <= len(bindings) <= limit
            or len(slot_profiles) != len(bindings)):
        raise MaterialRoutingError(
            "Choose 2–%d mapped tools and matching native filament presets." % limit)
    mapping = {}
    for row in bindings:
        if (not isinstance(row, dict) or set(row) != {"slot_id", "tool_index"}
                or not isinstance(row["slot_id"], str)
                or not isinstance(row["tool_index"], int)
                or isinstance(row["tool_index"], bool)
                or row["slot_id"] in mapping):
            raise MaterialRoutingError("Invalid or duplicate material tool mapping.")
        mapping[row["slot_id"]] = row["tool_index"]
    tools = sorted(mapping.values())
    if tools != list(range(len(bindings))):
        raise MaterialRoutingError("Native tool indices must form a contiguous sequence starting at zero.")
    profiles = {}
    for row in slot_profiles:
        if (not isinstance(row, dict) or set(row) != {"slot_id", "profile_id"}
                or row["slot_id"] not in mapping
                or row["slot_id"] in profiles):
            raise MaterialRoutingError("Each physical slot needs one unique native filament preset.")
        profiles[row["slot_id"]] = row["profile_id"]
    if len(profiles) != len(mapping):
        raise MaterialRoutingError("Every mapped tool needs a matching native filament preset.")
    slots_by_tool = {tool:slot for slot, tool in mapping.items()}
    ordered = tuple(profiles[slots_by_tool[index]] for index in range(len(bindings)))
    if str(ordered[0]) != str(main_profile_id):
        raise MaterialRoutingError("Logical tool 0 must match the selected main filament preset.")
    return ordered


def native_colour_tool_maps(objects, *, printer_id, tool_bindings,
                            maximum_tools=MAX_NATIVE_TOOLS):
    """Compatibility wrapper for the shared ORM-free native colour binder."""
    from .slicer_native_colour_bindings import native_colour_tool_maps as bind
    return bind(objects, printer_id=printer_id, tool_bindings=tool_bindings,
                maximum_tools=maximum_tools)


def prepare_multimaterial_plate(
    objects_with_stl, *, bed_width, bed_depth, printer_id, owner_id,
    engine, engine_version, topology, tool_bindings, native_filament_profiles,
    resolver=resolved_native_profile, maximum_tools=MAX_NATIVE_TOOLS,
    bed_origin=(0, 0), excluded_rects=(),
):
    """Prepare a native multi-filament 3MF and ordered palette for offline review.

    This function has NO scheduling or printer-submission side effects. The
    firmware's physical slot-to-tool command semantics, purge behaviour,
    painting and actual toolchange compatibility must be validated separately.
    """
    from .slicer_plate_3mf import build_plate_3mf

    if not isinstance(objects_with_stl, (list, tuple)) or not objects_with_stl:
        raise MaterialRoutingError("A multi-material plate needs models.")
    # The caller has already planned and verified the exact engine palette.
    # Larger Anycubic source sets are only for the separately reviewed 9–16
    # logical-tool path; leave all other engine limits untouched.
    maximum_sources = (200 if engine == "snapmakerorca" else
                       16 if engine == "anycubicslicernext" and isinstance(tool_bindings, dict) and len(tool_bindings) > 8 else 12)
    if len(objects_with_stl) > maximum_sources or any(
        not isinstance(pair, tuple) or len(pair) != 2
        or not isinstance(pair[0], dict) or not isinstance(pair[1], bytes)
        for pair in objects_with_stl
    ):
        raise MaterialRoutingError("Invalid multi-material plate geometry.")
    objects = [item for item, _raw in objects_with_stl]
    result = resolve_native_material_palette(
        objects, printer_id=printer_id, owner_id=owner_id,
        engine=engine, engine_version=engine_version,
        topology=topology, tool_bindings=tool_bindings,
        native_filament_profiles=native_filament_profiles,
        resolver=resolver, maximum_tools=maximum_tools,
    )
    colour_tools = native_colour_tool_maps(
        objects, printer_id=printer_id, tool_bindings=tool_bindings,
        maximum_tools=maximum_tools)
    builder = build_plate_3mf
    if engine in {"snapmakerorca", "anycubicslicernext"} and any(
            obj.get("modifier_volumes") for obj in objects):
        # Shared source-verified nonprinting-volume builder. Anycubic's
        # native research conversion can now consume this exact output;
        # execution admission still independently rejects mixed colour
        # plus modifiers until its official native regional-effect gate.
        from .slicer_modifier_3mf import export_modifier_3mf_fixture
        builder = export_modifier_3mf_fixture
    project = builder(
        objects_with_stl, bed_width=bed_width, bed_depth=bed_depth,
        native_tool_indices=result["native_tool_indices"],
        native_colour_tools=colour_tools,
        **({"bed_origin": bed_origin, "excluded_rects": excluded_rects}
           if builder is build_plate_3mf and (bed_origin != (0, 0) or excluded_rects) else {}),
    )
    return {
        "model_3mf": project,
        "filament_profiles": result["filament_profiles"],
        "native_tool_indices": result["native_tool_indices"],
        "expected_tools": result["expected_tools"],
        "topology": result["topology"],
        "printer_submission_verified": False,
    }
