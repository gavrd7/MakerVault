"""Audit Anycubic native multi-model layer heights at each owned source footprint.

A global layer-Z check can pass even if only the first of two independent
models obeys its bands. Reuse MakerVault's existing per-object positive-E
spatial audit rather than relying on CLI comments or a project setting.
This checks offline G-code only; it never qualifies ACE physical routing.
"""

from .slicer_prusa_spatial_layers import audit_prusa_multi_object_layer_ranges


def audit_anycubic_multi_object_layers(gcode, sources, *, bed_width,
                                      bed_depth, base_layer_mm):
    if (not isinstance(sources, list) or len(sources) != 2
            or any(not isinstance(source, tuple) or len(source) != 2
                   or not isinstance(source[0], dict) for source in sources)
            or not any((item.get("variable_layer_profile") or {}).get("bands")
                       for item, _raw in sources)):
        raise ValueError("Anycubic independent layer audit requires two owned models and layer bands.")
    # The established shared auditor checks positive extrusion by each
    # transformed source footprint, including the unchanged other model's
    # ordinary layer height where only one has custom bands.
    return audit_prusa_multi_object_layer_ranges(
        gcode, sources, bed_width=bed_width, bed_depth=bed_depth,
        base_layer_mm=base_layer_mm)
