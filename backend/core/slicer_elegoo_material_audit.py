"""Source-local native Elegoo CANVAS tool-deposition validation.

G-code is checked against the original owner-verified source geometry. Tools
must deposit within the assigned model's footprint, never just the wipe tower.
Facet-painted models additionally require actual base and painted-tool
extrusion; the source 3MF exporter separately validates their face masks.
"""
from .slicer_material_gcode_audit import MaterialGcodeAuditError
from .slicer_snapmaker_paint_audit import audit_snapmaker_painted_plate


def audit_elegoo_canvas_plate(output, source_models, native_tool_indices, *,
                              bed_width, bed_depth, tool_bindings=None,
                              printer_id=None, support_columns=None, max_sources=12):
    if (not isinstance(source_models, (list, tuple)) or
            not isinstance(native_tool_indices, (list, tuple)) or
            type(max_sources) is not int or max_sources not in (12, 16) or
            not 1 <= len(source_models) == len(native_tool_indices) <= max_sources):
        raise MaterialGcodeAuditError("Invalid Elegoo CANVAS source/material mapping.")
    if any(not isinstance(source, tuple) or len(source) != 2
           or not isinstance(source[0], dict) or not isinstance(source[1], bytes)
           for source in source_models):
        raise MaterialGcodeAuditError("Invalid Elegoo source-model identity.")
    paintings = [bool((item.get("colour_paint") or {}).get("regions"))
                 for item, _ in source_models]
    if len(source_models) == 1 and not paintings[0]:
        raise MaterialGcodeAuditError("Single-material jobs do not need CANVAS tool auditing.")
    if any(paintings):
        if not isinstance(tool_bindings, dict) or printer_id is None:
            raise MaterialGcodeAuditError(
                "Elegoo painted source requires explicit owned slot-to-tool assignments.")
        from .slicer_native_colour_bindings import native_colour_tool_maps
        from .slicer_material_routing import MaterialRoutingError
        try:
            paint_tools = native_colour_tool_maps(
                [item for item, _ in source_models],
                printer_id=printer_id, tool_bindings=tool_bindings)
        except (ValueError, MaterialRoutingError, TypeError) as exc:
            raise MaterialGcodeAuditError(
                "Invalid Elegoo facet-paint material assignment.") from exc
    else:
        paint_tools = [{} for _ in source_models]
    expected = []
    for (item, raw), tool, mapping, painted in zip(
            source_models, native_tool_indices, paint_tools, paintings):
        if (not isinstance(item, dict) or not isinstance(raw, bytes)
                or type(tool) is not int or not 0 <= tool < 16):
            raise MaterialGcodeAuditError("Invalid native Elegoo object/material identity.")
        selected = {tool} | set(mapping.values())
        if painted and len(selected) < 2:
            raise MaterialGcodeAuditError(
                "Native Elegoo colour painting must select a separate depositing material.")
        expected.append(selected)
    return audit_snapmaker_painted_plate(
        output, source_models, expected, bed_width=bed_width, bed_depth=bed_depth,
        max_native_tools=16, require_exclusive_tools=True, support_columns=support_columns)
