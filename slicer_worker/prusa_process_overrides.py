"""Prusa-only numeric process overrides qualified against native 2.9.7 CLI.

Canonical workbench keys map to native Prusa INI keys. Never mutate a stored
preset, introduce arbitrary keys, or accept executable/string payloads.
"""
import math
from slicer_worker.prusa_vendor_profiles import validate_flat_prusa_preset

# canonical key: (native key, minimum, maximum, integer, suffix)
FIELDS = {
    "layer_height": ("layer_height", .05, .4, False, ""),
    "wall_loops": ("perimeters", 1, 12, True, ""),
    "top_shell_layers": ("top_solid_layers", 0, 20, True, ""),
    "bottom_shell_layers": ("bottom_solid_layers", 0, 20, True, ""),
    "sparse_infill_density": ("fill_density", 0, 100, False, "%"),
    "brim_width": ("brim_width", 0, 50, False, ""),
    "skirt_loops": ("skirts", 0, 20, True, ""),
    "outer_wall_speed": ("external_perimeter_speed", 5, 350, False, ""),
    "inner_wall_speed": ("perimeter_speed", 5, 350, False, ""),
    "sparse_infill_speed": ("infill_speed", 5, 350, False, ""),
    "travel_speed": ("travel_speed", 10, 500, False, ""),
    "top_surface_speed": ("top_solid_infill_speed", 5, 350, False, ""),
    # Canonical MakerVault controls translated onto existing native Prusa
    # process options. Only fields present as plain numeric values in the
    # imported, resolved preset are exposed; percentages/expressions remain
    # upstream-owned and never silently coerced.
    "initial_layer_speed": ("first_layer_speed", 5, 300, False, ""),
    "initial_layer_infill_speed": ("first_layer_infill_speed", 5, 300, False, ""),
    "internal_solid_infill_speed": ("solid_infill_speed", 5, 350, False, ""),
    "gap_infill_speed": ("gap_fill_speed", 5, 350, False, ""),
    "bridge_speed": ("bridge_speed", 5, 350, False, ""),
    "support_speed": ("support_material_speed", 5, 350, False, ""),
    "support_interface_speed": ("support_material_interface_speed", 5, 350, False, ""),
    "support_interface_top_layers": ("support_material_interface_layers", 0, 10, True, ""),
    "support_threshold_angle": ("support_material_threshold", 0, 90, False, ""),
    "skirt_distance": ("skirt_distance", 0, 50, False, ""),
    "skirt_height": ("skirt_height", 1, 25, True, ""),
    "resolution": ("resolution", .001, 1, False, ""),
    "elefant_foot_compensation": ("elefant_foot_compensation", 0, 2, False, ""),
    # Direct native extrusion-width options. A resolved preset reporting 0,
    # percent-based or expression-based widths is retained unchanged; only
    # explicitly numeric millimetre values become editable MakerVault fields.
    "initial_layer_print_height": ("first_layer_height", .05, 1, False, ""),
    "line_width": ("extrusion_width", .1, 2, False, ""),
    "outer_wall_line_width": ("external_perimeter_extrusion_width", .1, 2, False, ""),
    "inner_wall_line_width": ("perimeter_extrusion_width", .1, 2, False, ""),
    "top_surface_line_width": ("top_infill_extrusion_width", .1, 2, False, ""),
    "initial_layer_line_width": ("first_layer_extrusion_width", .1, 2, False, ""),
    "sparse_infill_line_width": ("infill_extrusion_width", .1, 2, False, ""),
    "support_line_width": ("support_material_extrusion_width", .1, 2, False, ""),
}


def apply_prusa_process_overrides(raw, overrides):
    settings = validate_flat_prusa_preset(raw, kind="print")
    if not isinstance(overrides, dict) or set(overrides) - set(FIELDS):
        raise ValueError("Unsupported Prusa process override.")
    if not overrides:
        return raw
    for key, value in overrides.items():
        native, minimum, maximum, integer, suffix = FIELDS[key]
        if native not in settings:
            raise ValueError("Selected Prusa process setting is unavailable.")
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not minimum <= value <= maximum or not math.isfinite(value)
                or (integer and not float(value).is_integer())):
            raise ValueError("Prusa process setting is outside its permitted range.")
        settings[native] = (str(int(value)) if integer else
                            format(value, ".4f").rstrip("0").rstrip(".")) + suffix
    output = "".join(f"{key} = {value}\n" for key, value in sorted(settings.items())).encode("utf-8")
    validate_flat_prusa_preset(output, kind="print")
    return output
