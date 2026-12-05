"""Source-local offline Anycubic logical-tool validation before G-code storage.

The existing engine-neutral spatial extrusion auditor is already used by
Elegoo and Snapmaker, so Anycubic reuses it rather than rewriting geometry or
inventing an Anycubic-specific toolpath interpretation. This proves virtual
tool deposition, not physical ACE slot routing or printer compatibility.
"""
from .slicer_material_gcode_audit import MaterialGcodeAuditError
from .slicer_elegoo_material_audit import audit_elegoo_canvas_plate


def audit_anycubic_native_plate(output, sources, tools, *, version,
                               bed_width, bed_depth, tool_bindings, printer_id,
                               reviewed_schema=False, reviewed_expansion=False,
                               reviewed_full_expansion=False, reviewed_independent_support=False):
    if version != "2.0.0.7" and reviewed_schema is not True:
        raise MaterialGcodeAuditError("Anycubic native material audit requires a qualified reviewed exact version.")
    maximum = (16 if reviewed_full_expansion is True else 8) if reviewed_expansion is True else 4
    if (not isinstance(tools,(list,tuple)) or not 1 <= len(tools) <= (16 if maximum == 16 else 12)
            or any(type(tool) is not int or not 0 <= tool < maximum for tool in tools)
            or not isinstance(tool_bindings,dict)
            or not 2 <= len(tool_bindings) <= maximum
            or set(tool_bindings.values()) != set(range(len(tool_bindings)))):
        raise MaterialGcodeAuditError("Anycubic logical material mappings are unqualified.")
    support_columns = None
    if len(sources) == 2 and any((item.get("support_paint") or {}).get("regions")
                                 for item, _ in sources):
        from .slicer_anycubic_native_process import (qualified_two_model_support,
                                                     validate_two_model_support_tools)
        from .slicer_snapmaker_combined_audit import _polygon_bounds
        objects = [item for item, _ in sources]
        if reviewed_independent_support is not True or not qualified_two_model_support(objects):
            raise MaterialGcodeAuditError("Unqualified Anycubic independent support sources.")
        validate_two_model_support_tools(objects, printer_id=printer_id, bindings=tool_bindings)
        support_columns = []
        for item in objects:
            paint = item.get("support_paint") or {}
            support_columns.append([
                _polygon_bounds({**item, "support_paint": {**paint, "regions": [region]}},
                                "support_paint", bed_width=bed_width, bed_depth=bed_depth)
                for region in paint.get("regions", [])])
    return audit_elegoo_canvas_plate(
        output,sources,tools,bed_width=bed_width,bed_depth=bed_depth,
        tool_bindings=tool_bindings,printer_id=printer_id, support_columns=support_columns,
        max_sources=16 if maximum == 16 else 12)
