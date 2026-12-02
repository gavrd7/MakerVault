"""Elegoo production seam verification in native nozzle/model coordinates."""
from .slicer_snapmaker_seam_audit import audit_snapmaker_seam


def audit_elegoo_seam(gcode, source, *, bed_width, bed_depth, nozzle_xy_offset,
                      research_diagnostics=False, base_tool=None):
    # Every mask is measured at its original painted Z, including partial
    # blockers and simultaneous enforcers/blockers. Native extrusion width
    # determines blocked-surface contact, rather than an arbitrary face label.
    return audit_snapmaker_seam(
        gcode, source, bed_width=bed_width, bed_depth=bed_depth,
        first_extrusion_start=True, nozzle_xy_offset=nozzle_xy_offset,
        base_tool=base_tool, force_region_audit=True, research_diagnostics=research_diagnostics)
