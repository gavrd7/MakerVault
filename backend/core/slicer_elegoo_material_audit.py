"""Source-local CANVAS deposition proof for the unchanged native Elegoo CLI.

A tool's purge tower and change macro never establish that the assigned
filament was deposited in its intended model. Reuse MakerVault's existing
source-footprint audit rather than accepting global T0/T1 commands alone.
"""
from .slicer_material_gcode_audit import MaterialGcodeAuditError
from .slicer_snapmaker_paint_audit import audit_snapmaker_painted_plate


def audit_elegoo_canvas_plate(output, source_models, native_tool_indices, *,
                              bed_width, bed_depth):
    if (not isinstance(source_models, (list, tuple)) or
            not isinstance(native_tool_indices, (list, tuple)) or
            not 2 <= len(source_models) == len(native_tool_indices) <= 12):
        raise MaterialGcodeAuditError("Invalid Elegoo CANVAS source/material mapping.")
    expected = []
    for (item, raw), tool in zip(source_models, native_tool_indices):
        if (not isinstance(item, dict) or not isinstance(raw, bytes)
                or type(tool) is not int or not 0 <= tool < 16):
            raise MaterialGcodeAuditError("Invalid native Elegoo object/material identity.")
        if (item.get("colour_paint") or {}).get("regions"):
            # The native colour facet importer needs an independent localized
            # real-binary test before it can be treated as a painted tool.
            raise MaterialGcodeAuditError("Elegoo painted material deposition is not yet qualified.")
        expected.append({tool})
    # Native G-code must contain positive-E motion in every corresponding
    # source footprint, never just material changes or a separate wipe tower.
    return audit_snapmaker_painted_plate(
        output, source_models, expected,
        bed_width=bed_width, bed_depth=bed_depth,
        max_native_tools=16, require_exclusive_tools=True)
