"""Elegoo production seam verification in native nozzle/model coordinates."""
from .slicer_snapmaker_seam_audit import audit_snapmaker_seam, snapmaker_seam_direction


def audit_elegoo_seam(gcode, source, *, bed_width, bed_depth, nozzle_xy_offset,
                      research_diagnostics=False):
    # A painted enforcer only constrains deposited layers intersecting the
    # original source patches. The older full-face audit also counts unpainted
    # layers, incorrectly rejecting a correctly localized partial-height mask.
    # Keep the existing separately qualified full-face blocker audit unchanged.
    paint, _ = snapmaker_seam_direction(source[0])
    enforcer = {region["slot"] for region in paint["regions"]} == {0}
    return audit_snapmaker_seam(
        gcode, source, bed_width=bed_width, bed_depth=bed_depth,
        first_extrusion_start=True, nozzle_xy_offset=nozzle_xy_offset,
        force_region_audit=enforcer, research_diagnostics=research_diagnostics)
