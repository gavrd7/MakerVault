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
                               reviewed_schema=False):
    if version != "2.0.0.7" and reviewed_schema is not True:
        raise MaterialGcodeAuditError("Anycubic native material audit requires a qualified reviewed exact version.")
    if (not isinstance(tools,(list,tuple)) or not 1 <= len(tools) <= 12
            or any(type(tool) is not int or not 0 <= tool < 4 for tool in tools)
            or not isinstance(tool_bindings,dict)
            or not 2 <= len(tool_bindings) <= 4
            or set(tool_bindings.values()) != set(range(len(tool_bindings)))):
        raise MaterialGcodeAuditError("Anycubic logical material mappings are unqualified.")
    return audit_elegoo_canvas_plate(
        output,sources,tools,bed_width=bed_width,bed_depth=bed_depth,
        tool_bindings=tool_bindings,printer_id=printer_id)
