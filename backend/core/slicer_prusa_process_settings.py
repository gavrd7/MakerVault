"""Prusa-only numeric process overrides qualified against native 2.9.7 CLI.

Canonical workbench keys map to native Prusa INI keys. Never mutate a stored
preset, introduce arbitrary keys, or accept executable/string payloads.
"""
import math
from .slicer_prusa_native_resolution import parse_prusa_profile
from .slicer_process_settings import PROCESS_FIELDS, BASIC_FIELDS, SECTION_FOR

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
    settings = parse_prusa_profile(raw, "process")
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
    parse_prusa_profile(output, "process")
    return output

def prusa_process_schema(raw):
    settings = parse_prusa_profile(raw, "process")
    result = {}
    for key, (native, lo, hi, integer, suffix) in FIELDS.items():
        value = settings.get(native, "")
        if suffix and not value.endswith(suffix):
            continue
        try:
            current = float(value.removesuffix(suffix) if suffix else value)
        except ValueError:
            continue
        if not math.isfinite(current) or not lo <= current <= hi or (integer and not current.is_integer()):
            continue
        category, label, unit, *_ = PROCESS_FIELDS[key]
        result[key] = {"category": category, "label": label, "unit": unit,
                       "minimum": lo, "maximum": hi, "integer": integer,
                       "current": current, "level": "basic" if key in BASIC_FIELDS else "advanced",
                       "section": SECTION_FOR.get(key, "Advanced")}
    return result


def enable_prusa_painted_support(raw, *, enforcers_only=False):
    """Enable upstream support generation only for a painted enforcer request.

    Keep the user's explicit automatic/manual support choice when present.
    The original private profile stays immutable. No arbitrary process keys,
    executable hooks or material mappings are accepted from the browser.
    """
    options = parse_prusa_profile(raw, "process")
    options["support_material"] = "1"
    # A sparse user preset without this key defaults to manual-only supports.
    # Two-object native support isolation was proved with manual enforcers;
    # do not let an automatic-support preset add unpainted-neighbour geometry.
    if enforcers_only:
        options["support_material_auto"] = "0"
    else:
        options.setdefault("support_material_auto", "0")
    output = "".join(f"{key} = {value}\n" for key, value in sorted(options.items())).encode("utf-8")
    parse_prusa_profile(output, "process")
    return output


def qualify_prusa_seam_process(raw, mode):
    """Use a temporary pinned native seam placement without editing the preset.

    Random is the only mode that passed four-direction independent geometry
    versus unpainted-baseline testing on genuine PrusaSlicer 2.9.7. A
    selected face is still subject to the post-slice spatial G-code audit.
    """
    if mode != "random":
        raise ValueError("Unqualified Prusa multi-direction seam placement mode.")
    options = parse_prusa_profile(raw, "process")
    options["seam_position"] = "random"
    output = "".join(f"{key} = {value}\n" for key, value in
                     sorted(options.items())).encode("utf-8")
    parse_prusa_profile(output, "process")
    return output
