"""Small shared wire contract for Cura’s signed preview and artwork."""
import math
import os
import re

# The response is an authenticated JSON envelope wrapping raw signed image
# bytes. The browser only receives the bounded normalized PNG.
MAX_ARTWORK_SOURCE_BYTES = 1024 * 1024
MAX_ARTWORK_SOURCE_BASE64 = 4 * ((MAX_ARTWORK_SOURCE_BYTES + 2) // 3)
MAX_ARTWORK_REPLY = MAX_ARTWORK_SOURCE_BASE64 + 4096
MAX_ARTWORK_PNG_BYTES = 512 * 1024

# Keep interactive preview bounded. Authenticated queue processing uses the
# same live input/output budgets as the other native engines.
CURA_JOB_HEADER = "X-MakerVault-Cura-Job"
CURA_JOB_WIRE_OVERHEAD = 64 * 1024
MAX_MODEL_BYTES = 8 * 1024 * 1024
MAX_GCODE_BYTES = 4 * 1024 * 1024
MAX_PLATE_MODELS = 12
# Match the shared Workbench paint mesh and tessellated paint ceilings.
# The request and prepared mesh still have live memory limits.
MAX_CURA_BRUSH_FACES = 500_000
MAX_CURA_BRUSH_UV = 4 + 24 * MAX_CURA_BRUSH_FACES
MAX_CURA_BRUSH_PNG = 2 * 1024 * 1024
MAX_CURA_CUTTERS = 2
MAX_CURA_CUTTER_FACES = 96
# At most two closed stock primitives; the shared torus has 32 x 16 quads.
MAX_CURA_ROUNDED_CUTTER_FACES = 1024
CURA_BASE_CUTTER_SHAPES = ("box", "cylinder")
CURA_NEGATIVE_CUTTER_SHAPES = (*CURA_BASE_CUTTER_SHAPES, "sphere", "cone", "disc", "torus")
CURA_INFILL_MODIFIER_SHAPES = ("box", "cylinder", "disc", "sphere", "cone", "torus")
MAX_CURA_INFILL_MODIFIER_FACES = 1024
MAX_REQUEST_BYTES = 4 * ((MAX_MODEL_BYTES + 2) // 3) + 4096
MAX_RESPONSE_BYTES = 4 * ((MAX_GCODE_BYTES + 2) // 3) + 4096
PREVIEW_PATH = "/v1/cura-preview"
PREVIEW_SCOPE = "cura-preview-v1"
PLACED_SCOPE = "cura-placed-preview-v1"
OBJECT_WALL_SCOPE = "cura-object-wall-preview-v1"
NOZZLE_OBJECT_WALL_SCOPE = "cura-nozzle-object-wall-preview-v1"
NOZZLE_OBJECT_FUZZY_SCOPE = "cura-nozzle-object-fuzzy-preview-v1"
NOZZLE_OBJECT_SUPPORT_SCOPE = "cura-nozzle-object-support-preview-v1"
NOZZLE_OBJECT_INFILL_SCOPE = "cura-nozzle-object-infill-preview-v1"

NOZZLE_PLACED_SCOPE = "cura-nozzle-placed-preview-v1"
NOZZLE_SEAM_SCOPE = "cura-nozzle-seam-placed-preview-v1"
NOZZLE_SEAM_ADHESION_SCOPE = "cura-nozzle-seam-adhesion-preview-v1"
NOZZLE_BRUSH_ADHESION_SCOPES = {
    "seam": NOZZLE_SEAM_ADHESION_SCOPE,
    "support": "cura-nozzle-support-adhesion-preview-v1",
    "seam+support": "cura-nozzle-seam-support-adhesion-preview-v1",
}
NOZZLE_MANUAL_TREE_SCOPE = "cura-nozzle-manual-tree-support-preview-v1"
NOZZLE_MANUAL_RAFT_SCOPE = "cura-nozzle-manual-support-raft-preview-v1"
NOZZLE_MANUAL_SUPPORT_SCOPES = (NOZZLE_MANUAL_TREE_SCOPE, NOZZLE_MANUAL_RAFT_SCOPE)
NOZZLE_SUPPORT_SCOPE = "cura-nozzle-support-placed-preview-v1"
NOZZLE_SEAM_SUPPORT_SCOPE = "cura-nozzle-seam-support-placed-preview-v1"
NOZZLE_CONTROLS_SCOPE = "cura-nozzle-plate-controls-preview-v1"
NOZZLE_BRUSH_SCOPES = {
    "seam": NOZZLE_SEAM_SCOPE,
    "support": NOZZLE_SUPPORT_SCOPE,
    "seam+support": NOZZLE_SEAM_SUPPORT_SCOPE,
}
CUTTER_PLACED_SCOPE = "cura-negative-placed-preview-v1"
NOZZLE_AUTO_BLOCKER_CUTTER_SCOPE = "cura-nozzle-automatic-support-blocker-negative-placed-preview-v1"
AUTO_BLOCKER_CUTTER_SCOPE = "cura-automatic-support-blocker-negative-placed-preview-v1"
NOZZLE_AUTO_ENFORCER_CUTTER_SCOPE = "cura-nozzle-automatic-support-enforcer-negative-placed-preview-v1"
AUTO_ENFORCER_CUTTER_SCOPE = "cura-automatic-support-enforcer-negative-placed-preview-v1"
NOZZLE_SUPPORT_CUTTER_SCOPE = "cura-nozzle-manual-support-negative-placed-preview-v1"
SUPPORT_CUTTER_PLACED_SCOPE = "cura-manual-support-negative-placed-preview-v1"
SUPPORT_CUTTER_WIRE_SCOPES = {
    "support": (SUPPORT_CUTTER_PLACED_SCOPE, NOZZLE_SUPPORT_CUTTER_SCOPE),
    "auto_blocker": (AUTO_BLOCKER_CUTTER_SCOPE, NOZZLE_AUTO_BLOCKER_CUTTER_SCOPE),
    "auto_enforcer": (AUTO_ENFORCER_CUTTER_SCOPE, NOZZLE_AUTO_ENFORCER_CUTTER_SCOPE),
}
SEAM_CUTTER_PLACED_SCOPE = "cura-seam-negative-placed-preview-v1"
SEAM_MIXED_PLACED_SCOPE = "cura-seam-negative-infill-placed-preview-v1"
INFILL_PLACED_SCOPE = "cura-infill-placed-preview-v1"
MIXED_VOLUME_PLACED_SCOPE = "cura-negative-infill-placed-preview-v1"
BRUSH_PLACED_SCOPE = "cura-brush-placed-preview-v1"
TWO_MODEL_BRUSH_SCOPE = "cura-two-model-brush-placed-preview-v1"
MULTI_MODEL_BRUSH_SCOPE = "cura-multi-model-brush-placed-preview-v1"
SEAM_INFILL_PLACED_SCOPE = "cura-seam-infill-placed-preview-v1"
SUPPORT_INFILL_PLACED_SCOPE = "cura-support-infill-placed-preview-v1"
SEAM_SUPPORT_INFILL_PLACED_SCOPE = "cura-seam-support-infill-placed-preview-v1"
INFILL_BRUSH_SCOPES = {
    "seam": SEAM_INFILL_PLACED_SCOPE,
    "support": SUPPORT_INFILL_PLACED_SCOPE,
    "seam+support": SEAM_SUPPORT_INFILL_PLACED_SCOPE,
}
# The receipt-bound colour plate keeps its v1 wire ID for existing two-model clients.
COLOUR_PAIR_PLACED_SCOPE = "cura-colour-pair-placed-preview-v1"
COLOUR_PLACED_SCOPE = "cura-colour-placed-preview-v1"
COLOUR_INFILL_UNQUALIFIED = (
    "Regional infill is not qualified with Cura colour paint. Remove the infill modifier or use another slicer."
)
DUAL_PLACED_SCOPE = "cura-dual-placed-preview-v1"
PREVIEW_OPT_IN = "MAKERVAULT_CURA_PREVIEW_SLICING"


def cura_workbench_enabled():
    """Legacy staging switch remains an explicit operator off switch."""
    return os.environ.get(PREVIEW_OPT_IN, "1") == "1"


def cura_removal_enabled():
    """Default on; still requires the paired PostgreSQL/worker protections."""
    return os.environ.get("MAKERVAULT_CURA_REMOVAL_ENABLED", "1") == "1"

SHA256 = re.compile(r"[0-9a-f]{64}")
_VERSION = re.compile(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}")
_MACHINE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,119}")
_VARIANT = re.compile(r"variants/(?:[A-Za-z0-9_.-]+/){0,3}[A-Za-z0-9_.-]+\.inst\.cfg")
# Native quality stacks can nest manufacturer/model/material/nozzle. Keep
# that bound shared across signed manifests, the catalogue and selectors.
CURA_QUALITY_PATH_PATTERN = r"quality/(?:(?!\.{1,2}/)[A-Za-z0-9_.-]+/){0,4}[A-Za-z0-9_.-]+\.inst\.cfg"
_QUALITY = re.compile(CURA_QUALITY_PATH_PATTERN)
_MATERIAL = re.compile(r"materials/(?:[A-Za-z0-9_.-]+/){0,2}[A-Za-z0-9_.-]+\.xml\.fdm_material")


_INFILL_BRUSH_CAPABILITIES = {
    "seam": "seam_infill",
    "support": "support_infill",
    "seam+support": "seam_support_infill",
}

def validate_object_walls(values, count):
    if (not isinstance(values, list) or not 1 <= count <= MAX_PLATE_MODELS
            or len(values) != count or all(value is None for value in values)
            or any(value is not None and (type(value) is not int or not 1 <= value <= 12) for value in values)):
        raise ValueError("Cura object walls need one count from 1 to 12 or an inherit marker per model.")
    return values


def validate_object_infill(values, count):
    if (not isinstance(values, list) or not 1 <= count <= MAX_CURA_NOZZLE_MODELS
            or len(values) != count or all(value is None for value in values)):
        raise ValueError("Cura object infill needs one density or an inherit marker per model.")
    return [None if value is None else object_infill_density(value) for value in values]


def object_infill_density(value):
    # Match the bounded range used by Cura's regional density control.
    if type(value) not in (int, float) or not (value == 0 or 1 <= value <= 100):
        raise ValueError("Cura object infill must be 0 percent or between 1 and 100 percent.")
    return round(float(value), 4)


def validate_object_support(values, count):
    if (not isinstance(values, list) or not 1 <= count <= MAX_CURA_NOZZLE_MODELS
            or len(values) != count or all(value is None for value in values)
            or any(value is not None and type(value) is not bool for value in values)):
        raise ValueError("Cura object supports need one toggle or an inherit marker per model.")
    return values


def validate_object_fuzzy(values, count):
    if (not isinstance(values, list) or not 1 <= count <= MAX_CURA_NOZZLE_MODELS
            or len(values) != count or all(value is None for value in values)
            or any(value is not None and type(value) is not bool for value in values)):
        raise ValueError("Cura object fuzzy skin needs one external, off or inherit choice per model.")
    return values


def validate_object_shells(values, count):
    allowed = {"top_shell_layers", "bottom_shell_layers"}
    if (not isinstance(values, list) or not 1 <= count <= MAX_CURA_NOZZLE_MODELS
            or len(values) != count or all(value is None for value in values)
            or any(value is not None and (
                not isinstance(value, dict) or not value or value.keys() - allowed
                or any(type(layers) is not int or not 0 <= layers <= 20 for layers in value.values())
            ) for value in values)):
        raise ValueError("Cura object shells need explicit top or bottom counts from 0 to 20, or inherit.")
    return values


def object_process_settings(items, *, walls=False, infill=False, support=False, fuzzy=False, shells=False):
    # Array order is bound to placed model bytes and persisted with the receipt.
    if not isinstance(items, list) or any(not isinstance(row, dict) for row in items):
        return {}  # Geometry preparation rejects malformed rows.
    keys = ({"wall_loops"} if walls else set()) | ({"sparse_infill_density"} if infill else set())
    keys |= {"enable_support"} if support else set()
    keys |= {"fuzzy_skin"} if fuzzy else set()
    shell_keys = {"top_shell_layers", "bottom_shell_layers"}
    keys |= shell_keys if shells else set()
    counts, densities, supports, textures, layers = [], [], [], [], []
    for row in items:
        value = row.get("process_overrides")
        if value is None:
            value = {}
        if not isinstance(value, dict) or set(value) - keys:
            raise ValueError("Cura needs qualified whole-object settings on a plain single-tool plate.")
        count, density = value.get("wall_loops"), value.get("sparse_infill_density")
        if "wall_loops" in value and type(count) is not int:
            raise ValueError("Cura object wall loops must be a whole number.")
        if "sparse_infill_density" in value:
            density = object_infill_density(density)
        enabled = value.get("enable_support")
        if "enable_support" in value and enabled not in ("0", "1"):
            raise ValueError("Cura object supports must be On, Off or inherited.")
        texture = value.get("fuzzy_skin")
        if "fuzzy_skin" in value and texture not in ("external", "disabled_fuzzy"):
            raise ValueError("Cura whole-object fuzzy skin supports external texture or Off, not painted regions.")
        textures.append(None if texture is None else texture == "external")
        supports.append(None if enabled is None else enabled == "1")
        counts.append(count)
        densities.append(density)
        layers.append({key: value[key] for key in sorted(value.keys() & shell_keys)} or None)
    return {
        **({"object_shells": validate_object_shells(layers, len(items))} if any(v is not None for v in layers) else {}),
        **({"object_fuzzy": validate_object_fuzzy(textures, len(items))} if any(v is not None for v in textures) else {}),
        **({"object_support": validate_object_support(supports, len(items))} if any(v is not None for v in supports) else {}),
        **({"object_walls": validate_object_walls(counts, len(items))} if any(v is not None for v in counts) else {}),
        **({"object_infill": validate_object_infill(densities, len(items))} if any(v is not None for v in densities) else {}),
    }


def infill_brush_qualified(bed, mode):
    return isinstance(mode, str) and bed.get(_INFILL_BRUSH_CAPABILITIES.get(mode)) is True


def preview_machine(version, machine):
    if (not isinstance(version, str) or not _VERSION.fullmatch(version)
            or not isinstance(machine, str) or not _MACHINE.fullmatch(machine)):
        raise ValueError("Invalid Cura preview printer selection.")
    return {"version": version, "machine": machine}


def preview_selection(version, machine, quality, material, *, material_2=None):
    identity = preview_machine(version, machine)
    if any(not isinstance(value, str) or len(value) > 240 or not expression.fullmatch(value)
           for value, expression in ((quality, _QUALITY), (material, _MATERIAL))):
        raise ValueError("Invalid Cura preview profile selection.")
    if any(part in (".", "..") for path in (quality, material) for part in path.split("/")):
        raise ValueError("Invalid Cura preview profile selector path.")
    second = {}
    if material_2 is not None:
        if (not isinstance(material_2, str) or len(material_2) > 240
                or not _MATERIAL.fullmatch(material_2)
                or any(part in (".", "..") for part in material_2.split("/"))):
            raise ValueError("Choose a signed Cura material for T1.")
        # The same profile may describe both tools (e.g. two colours of PLA).
        # Native tool assignments, not profile paths, determine routing.
        second["material_2"] = material_2
    return {**identity, "quality": quality, "material": material, **second}


def preview_nozzle_selection(variant, tool_quality):
    """Validate selectors only; signed membership and compatibility are worker-checked."""
    for path, pattern in ((variant, _VARIANT), (tool_quality, _QUALITY)):
        if (not isinstance(path, str) or len(path) > 240 or not pattern.fullmatch(path)
                or any(part in (".", "..") for part in path.split("/"))):
            raise ValueError("Choose signed Cura nozzle and tool quality resources.")
    return {"variant_path": variant, "variant_quality_path": tool_quality}


NOZZLE_PROFILE_FIELDS = frozenset({"version", "machine", "quality", "material"})
NOZZLE_RECIPE_FIELDS = NOZZLE_PROFILE_FIELDS | {"variant_path", "variant_quality_path"}
MAX_NOZZLE_OPTIONS = 16
MAX_CURA_NOZZLE_MODELS = 2


def preview_nozzle_recipe(recipe):
    if not isinstance(recipe, dict) or set(recipe) != NOZZLE_RECIPE_FIELDS:
        raise ValueError("Choose the exact signed Cura nozzle, tool quality and profiles.")
    return (preview_selection(*(recipe[key] for key in ("version", "machine", "quality", "material")))
            | preview_nozzle_selection(recipe["variant_path"], recipe["variant_quality_path"]))


def validate_nozzle_brush_intent(brush, model_count):
    if (model_count != 1 or not isinstance(brush, dict) or set(brush) != {"mode", "auto_supports"}
            or not isinstance(brush["mode"], str) or brush["mode"] not in NOZZLE_BRUSH_SCOPES
            or type(brush["auto_supports"]) is not bool):
        raise ValueError("Signed Cura nozzles qualify seam and support paint on one model.")


def validate_nozzle_brush_adhesion(value):
    if value not in ("brim", "none"):
        raise ValueError("Choose native Brim or None for the signed Cura painted plate.")
    return value


CURA_SPARSE_INFILL_PATTERNS = (
    "lines", "grid", "triangles", "cubic", "trihexagon", "gyroid",
    "zigzag", "concentric", "cubicsubdiv", "quarter_cubic", "lightning", "honeycomb",
)
CURA_SEAM_POSITIONS = ("nearest", "rear", "random")
CURA_IRONING_MODES = ("no ironing", "top", "topmost")
CURA_SURFACE_PATTERNS = ("lines", "concentric", "zigzag")
CURA_TOP_SURFACE_PATTERNS = (*CURA_SURFACE_PATTERNS, "monotonic_lines")
CURA_EXTERIOR_SURFACE_OPTIONS = {
    "top_surface_pattern": CURA_TOP_SURFACE_PATTERNS,
    "bottom_surface_pattern": CURA_SURFACE_PATTERNS,
}
CURA_PLATE_WIDTHS = {
    key: (75, 150) for key in ("sparse_infill_width_percent", "outer_wall_width_percent",
                               "inner_wall_width_percent", "skin_width_percent")
}
CURA_PLATE_HEIGHTS = ("layer_height", "initial_layer_print_height")
CURA_PLATE_SPEEDS = {
    "outer_wall_speed": (5, 150), "inner_wall_speed": (5, 150),
    "sparse_infill_speed": (5, 150), "travel_speed": (10, 300),
    "initial_layer_speed": (5, 150), "initial_layer_travel_speed": (10, 300),
}
CURA_PLATE_SUPPORT_ADHESION = {
    "support_threshold_angle": (0, 89), "support_top_z_distance": (0, 2),
    "support_bottom_z_distance": (0, 2), "initial_layer_width_percent": (80, 150),
    "support_interface_top_density": (1, 100), "support_interface_bottom_density": (1, 100),
    "brim_width": (.1, 30), "skirt_distance": (0, 30),
}
CURA_PLATE_PROCESS_FIELDS = (
    "sparse_infill_density", "wall_loops", "top_shell_layers", "bottom_shell_layers",
    "skirt_loops", "support_interface_top_layers", "support_interface_bottom_layers",
    *CURA_PLATE_HEIGHTS, *CURA_PLATE_WIDTHS, *CURA_PLATE_SPEEDS, *CURA_PLATE_SUPPORT_ADHESION,
)


_CURA_PLATE_PROCESS_RANGES = CURA_PLATE_WIDTHS | CURA_PLATE_SPEEDS | CURA_PLATE_SUPPORT_ADHESION


def checked_cura_process_defaults(values):
    """Validate bounded display values; these are never plate overrides."""
    if (not isinstance(values, dict) or not values.keys() <= set(CURA_PLATE_PROCESS_FIELDS)
            or any(type(value) not in (int, float) or not 0 <= value <= 10000 for value in values.values())):
        raise ValueError("Invalid Cura process defaults.")
    return values


def cura_plate_process_settings(controls):
    result = {}
    for key in CURA_PLATE_PROCESS_FIELDS:
        if key not in controls:
            continue
        value = controls[key]
        if key == "sparse_infill_density":
            value = object_infill_density(value)
        elif key in CURA_PLATE_HEIGHTS or key in _CURA_PLATE_PROCESS_RANGES:
            low, high = (.05, .8) if key in CURA_PLATE_HEIGHTS else _CURA_PLATE_PROCESS_RANGES[key]
            if type(value) not in (int, float) or not low <= value <= high:
                raise ValueError("Cura plate process value is outside the supported range.")
            value = round(float(value), 4)
        else:
            low, high = {
                "wall_loops": (1, 12), "skirt_loops": (1, 20),
                "support_interface_top_layers": (0, 10), "support_interface_bottom_layers": (0, 10),
            }.get(key, (0, 20))
            if type(value) is not int or not low <= value <= high:
                raise ValueError("Cura plate process counts must be within the supported whole-number range.")
        result[key] = value
    return result


_NOZZLE_PLATE_OPTIONAL_CONTROLS = {
    "spiral_vase", "adaptive_layers", "support_structure", "support_placement", "ironing_type", "seam_position",
    "sparse_infill_pattern", *CURA_EXTERIOR_SURFACE_OPTIONS, *CURA_PLATE_PROCESS_FIELDS,
}


def validate_nozzle_plate_controls(controls, model_count):
    required = {"auto_supports", "adhesion"}
    if (not 1 <= model_count <= MAX_CURA_NOZZLE_MODELS or not isinstance(controls, dict)
            or not required <= controls.keys() <= required | _NOZZLE_PLATE_OPTIONAL_CONTROLS
            or ("support_structure" in controls and controls["support_structure"] not in ("normal", "tree"))
            or ("support_placement" in controls and controls["support_placement"] not in ("everywhere", "buildplate"))
            or any(key in controls and controls[key] not in patterns
                   for key, patterns in CURA_EXTERIOR_SURFACE_OPTIONS.items())
            or ("sparse_infill_pattern" in controls
                and controls["sparse_infill_pattern"] not in CURA_SPARSE_INFILL_PATTERNS)
            or ("seam_position" in controls and controls["seam_position"] not in CURA_SEAM_POSITIONS)
            or ("ironing_type" in controls and controls["ironing_type"] not in CURA_IRONING_MODES)
            or ("adaptive_layers" in controls and type(controls["adaptive_layers"]) is not bool)
            or type(controls["auto_supports"]) is not bool
            or controls["adhesion"] not in ("skirt", "brim", "none", "raft")):
        raise ValueError("Choose only verified plate settings on one or two plain signed Cura models.")
    if "spiral_vase" in controls and (
            controls["spiral_vase"] is not True or model_count != 1
            or controls["auto_supports"] or controls["adhesion"] != "skirt"
            or set(controls) != required | {"spiral_vase"}):
        raise ValueError("Cura Spiral vase needs one plain model, default skirt and no other plate overrides.")
    return {**controls, **cura_plate_process_settings(controls)}


def nozzle_manual_support_scope(controls, model_count, *, mode, automatic):
    checked = validate_nozzle_plate_controls(controls, model_count)
    if model_count == 1 and mode == "support" and automatic is False:
        if checked == {"auto_supports": False, "adhesion": "none", "support_structure": "tree"}:
            return NOZZLE_MANUAL_TREE_SCOPE
        if checked == {"auto_supports": False, "adhesion": "raft"}:
            return NOZZLE_MANUAL_RAFT_SCOPE
    raise ValueError("Cura manual support paint needs one model with Tree and no adhesion, or Normal supports and Raft.")


def preview_nozzle_provenance(selection, source):
    """Require the exact signed resource selectors and digest for both resources."""
    fields = {"resource", "sha256", "diameter_mm", "tool_quality_resource", "tool_quality_sha256"}
    if (not isinstance(source, dict) or set(source) not in (fields, fields | {"plain_only"})
            or ("plain_only" in source and source["plain_only"] is not True)
            or source["resource"] != selection["variant_path"]
            or source["tool_quality_resource"] != selection["variant_quality_path"]
            or any(not isinstance(source[key], str) or not SHA256.fullmatch(source[key])
                   for key in ("sha256", "tool_quality_sha256"))
            or type(source["diameter_mm"]) not in (int, float)
            or not .1 <= source["diameter_mm"] <= 2):
        raise ValueError("Cura nozzle output lost signed profile provenance.")
    return source


def dual_model_tools(value, *, model_count=None, require_both=False, standby=False):
    if (not isinstance(value, (tuple, list)) or not 1 <= len(value) <= MAX_PLATE_MODELS
            or (model_count is not None and len(value) != model_count)
            or any(type(tool) is not int or tool not in (0, 1) for tool in value)):
        raise ValueError("Assign every prepared Cura model to T0 or T1.")
    if (require_both or standby) and set(value) != {0, 1}:
        purpose = "standby control" if standby else "prime tower"
        raise ValueError(f"The Cura {purpose} requires models assigned to both T0 and T1.")
    return list(value)


# Reviewed signed Cura 5.14.0 native size and radius reserved for the base.
# Shared geometry reserves the full footprint even when adhesion is skirt.
CURA_TOWER_DIAMETER_MM = 20
CURA_TOWER_BASE_RADIUS_MM = 10
CURA_TOWER_FOOTPRINT_MM = CURA_TOWER_DIAMETER_MM + 2 * CURA_TOWER_BASE_RADIUS_MM


def preview_infill_density(value):
    if type(value) not in (int, float) or not (value == 0 or 1 <= value <= 100) or not math.isfinite(value):
        raise ValueError("Cura modifier infill must be 0 percent or between 1 and 100 percent.")
    return round(float(value), 4)


# Upper transport bound from the reviewed tower cross-section and maximum
# native layer height. Actual dual deposition, not this bound, decides fit.
CURA_TOWER_VOLUME_MAX_MM3 = math.ceil(math.pi * (CURA_TOWER_DIAMETER_MM / 2) ** 2 * .8)


def preview_tool_standby(value):
    """An explicit absolute Celsius target for T0 and/or T1; null inherits."""
    if (not isinstance(value, list) or len(value) != 2 or all(v is None for v in value)
            or any(v is not None and (type(v) not in (int, float) or not 0 <= v <= 350) for v in value)):
        raise ValueError("Choose a Cura standby temperature from 0 to 350 °C for T0 or T1.")
    return list(value)


def preview_tower_position(value):
    axes = {"x", "y"}
    if (not isinstance(value, dict) or set(value) not in (axes, axes | {"tools"}) or any(
            type(value[k]) not in (int, float) or not 0 <= value[k] <= 1000 for k in axes)):
        raise ValueError("Choose a finite Cura prime tower position on the build plate.")
    result = {axis: round(float(value[axis]), 3) for axis in ("x", "y")}
    if "tools" in value:
        rows = value["tools"]
        if not isinstance(rows, list) or len(rows) != 2:
            raise ValueError("Choose Cura prime tower settings separately for T0 and T1.")
        tools = []
        for row in rows:
            if not isinstance(row, dict) or row.keys() - {"min_volume_mm3", "wipe_inactive_nozzle"}:
                raise ValueError("Use only native Cura volume and wipe controls for the prime tower.")
            tool = {}
            if "min_volume_mm3" in row:
                volume = row["min_volume_mm3"]
                if type(volume) not in (int, float) or not 0 <= volume <= CURA_TOWER_VOLUME_MAX_MM3:
                    raise ValueError(f"Cura prime tower minimum volume must be between 0 and {CURA_TOWER_VOLUME_MAX_MM3} mm³.")
                tool["min_volume_mm3"] = round(float(volume), 3)
            if "wipe_inactive_nozzle" in row:
                if type(row["wipe_inactive_nozzle"]) is not bool:
                    raise ValueError("Choose on or off for the Cura prime tower wipe.")
                tool["wipe_inactive_nozzle"] = row["wipe_inactive_nozzle"]
            tools.append(tool)
        if any(tools):
            result["tools"] = tools
    return result
