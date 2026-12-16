"""Bounded execution bridge for explicitly selected, signed Cura profiles.

This is not Uranium's settings stack. Only reviewed scalar settings are
forwarded in their verified global or native-tool scope. The installed
runner admits and rechecks the independent source receipt around execution.
"""
from dataclasses import dataclass
import hashlib
import math
from pathlib import Path
import re

from backend.core.slicer_cura_definitions import (
    CuraDefinitionError, MAX_INHERITANCE_DEPTH, parse_machine_definition,
    resolve_machine_definition,
)
from backend.core.slicer_cura_material_settings import inspect_cura_material_settings
from backend.core.slicer_cura_resources import parse_instance, validate_resource_path
from backend.core.slicer_cura_settings_preview import _flatten_settings, _literal, preview_literal_settings

from .cura_resource_manifest import read_cura_resource_manifest
from .runner import WorkerError

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,119}")
# Prepared plates explicitly use 100% Z size in CuraEngine: transforms
# already come from the Workbench. Only recognize the signed S8 quality
# formula at this neutral setting, not arbitrary Cura/Python expressions.
_S8_LAYER_HEIGHT = re.compile(
    r"=round\((0\.[0-9]{1,5}) \* material_shrinkage_percentage_z / 100, 5\)"
)
_PROCESS = {
    "layer_height": ("float", 0.04, 0.8),
    "layer_height_0": ("float", 0.04, 1),
    "wall_line_count": ("int", 0, 20),
    "infill_sparse_density": ("float", 0, 100),
    "speed_print": ("float", 1, 500),
    "speed_travel": ("float", 1, 1000),
    "support_enable": ("bool", False, True),
}


# A native qualification table, not a manufactured printer compatibility
# list. Keep the exact resource identities together until the broader Cura
# quality/variant/material stack and precedence are independently qualified.
_NOZZLE_WITNESS = {
    ("5.14.0", "creality_ender3", "variants/creality/creality_ender3_0.6.inst.cfg"): (
        "variants/creality/creality_ender3_0.6.inst.cfg",
        "quality/creality/base/base_global_standard.inst.cfg",
        "quality/creality/base/base_0.6_PLA_standard.inst.cfg",
        "materials/generic_pla_175.xml.fdm_material",
    ),
    ("5.14.0", "creality_ender3", "variants/creality/creality_ender3_0.4.inst.cfg"): (
        "variants/creality/creality_ender3_0.4.inst.cfg",
        "quality/creality/base/base_global_standard.inst.cfg",
        "quality/creality/base/base_0.4_PLA_standard.inst.cfg",
        "materials/generic_pla_175.xml.fdm_material",
    ),
}


_GENERIC_PLA_175 = "materials/generic_pla_175.xml.fdm_material"


@dataclass(frozen=True)
class CuraProfileBinding:
    settings: dict
    tools: dict
    sources: dict


def _read_signed(resources, index, relative, maximum):
    validate_resource_path(relative)
    if relative not in index:
        raise WorkerError("Selected Cura resource is not in this signed release.")
    path = resources / relative
    if path.resolve(strict=True) != path or not path.is_file():
        raise WorkerError("Selected Cura resource path is invalid.")
    with path.open("rb") as stream:
        raw = stream.read(maximum + 1)
    if not 0 < len(raw) <= maximum or hashlib.sha256(raw).hexdigest() != index[relative]:
        raise WorkerError("Selected Cura resource digest does not match the release.")
    return raw


def _lineage(resources, index, leaf, *, train=False):
    current = leaf
    definitions = {}
    for _ in range(MAX_INHERITANCE_DEPTH):
        if not isinstance(current, str) or not _ID.fullmatch(current) or current in definitions:
            raise WorkerError("Invalid signed Cura profile ancestry.")
        name = current + ".def.json"
        path = "definitions/" + name
        if train and "extruders/" + name in index:
            path = "extruders/" + name
        elif train and current != "fdmextruder":
            raise WorkerError("Cura material has no verified native extruder definition.")
        raw = _read_signed(resources, index, path, 1024 * 1024)
        definitions[current] = raw
        current = parse_machine_definition(raw).get("inherits")
        if current is None:
            return definitions
    raise WorkerError("Cura profile ancestry exceeds its limit.")


def _profile_number(value, lo, hi):
    if type(value) not in (int, float) or not math.isfinite(value) or not lo <= value <= hi:
        raise WorkerError("Cura profile setting is outside the reviewed preview limits.")
    return value


_HOTEND_KEYS = ("material_print_temperature_layer_0", "material_initial_print_temperature",
                "material_final_print_temperature", "cool_min_temperature")
_DIRECT_MINUS = re.compile(r"material_print_temperature ?- ?([0-9]{1,2})")
_MINUS = re.compile(r"max\(-273\.15, material_print_temperature - ([0-9]{1,2})\)")


def _effective_properties(machine_defs, train_defs, wanted, *, cli_defaults=False):
    """Collect signed upstream setting declarations with inheritance, never eval."""
    result, overrides = {}, {}
    for definitions in (machine_defs, train_defs):
        for raw in reversed(tuple(definitions.values())):
            doc = parse_machine_definition(raw)
            properties = _flatten_settings(doc.get("settings", {}))
            for key in wanted:
                if key in properties:
                    result.setdefault(key, {}).update(properties[key])
                if key in doc.get("overrides", {}):
                    overrides.setdefault(key, {}).update(doc["overrides"][key])
    for key, values in overrides.items():
        result.setdefault(key, {}).update(values)
    if cli_defaults:
        return {key: row.get("default_value") for key, row in result.items()}
    return {key: row.get("value", row.get("default_value")) for key, row in result.items()}


# Exact, acyclic shell-width aliases used by the signed Cura profiles.
# CuraEngine's standalone CLI uses literal defaults rather than evaluating
# Uranium expressions. Leave all other expressions to a future reviewed path.
_SHELL_WIDTH_ALIASES = {
    "line_width": "machine_nozzle_size",
    "wall_line_width": "line_width",
    "wall_line_width_0": "wall_line_width",
    "wall_line_width_x": "wall_line_width",
}
_SHELL_WIDTH_LEAVES = ("wall_line_width_0", "wall_line_width_x")


def _native_shell_widths(machine_defs, train_defs):
    base = machine_defs.get("fdmprinter")
    if base is None:
        return {}
    defaults = _flatten_settings(parse_machine_definition(base).get("settings", {}))
    source = _effective_properties(machine_defs, train_defs, (*_SHELL_WIDTH_ALIASES, "machine_nozzle_size"))
    resolved = {}
    for key in ("machine_nozzle_size", *_SHELL_WIDTH_ALIASES):
        value = source.get(key)
        if key in _SHELL_WIDTH_ALIASES and value == _SHELL_WIDTH_ALIASES[key]:
            value = resolved.get(value)
        if type(value) in (float, int) and math.isfinite(value) and .1 <= value <= 2:
            resolved[key] = value
    result = {}
    for key in _SHELL_WIDTH_LEAVES:
        fallback = defaults.get(key, {}).get("default_value")
        # Only compensate a proven alias whose resolved value differs from
        # the signed CLI fallback. Literal or unfamiliar profile overrides
        # are not replaced, and standard .40 mm shell paths stay untouched.
        if (source.get(key) == _SHELL_WIDTH_ALIASES[key] and key in resolved
                and type(fallback) in (int, float) and math.isfinite(fallback)
                and not math.isclose(resolved[key], fallback, rel_tol=0, abs_tol=.0001)):
            result[key] = resolved[key]
    return result


def _hotend_targets(machine_defs, train_defs, nominal):
    raw = _effective_properties(machine_defs, train_defs, _HOTEND_KEYS)
    result = {"material_print_temperature": nominal}
    for key in _HOTEND_KEYS:
        value = raw.get(key)
        if value == "material_print_temperature":
            parsed = nominal
        elif isinstance(value, str) and (match := _MINUS.fullmatch(value)):
            parsed = max(-273.15, nominal - int(match.group(1)))
        elif isinstance(value, str) and (match := _DIRECT_MINUS.fullmatch(value)):
            parsed = nominal - int(match.group(1))
        elif key == "cool_min_temperature" and value == (
                "max([material_final_print_temperature, material_initial_print_temperature, "
                "material_print_temperature - 15])"):
            # Exact reviewed signed Cura expression used by the UltiMaker S5.
            # No evaluation of arbitrary Python or other profile expressions.
            parsed = max(result["material_final_print_temperature"],
                         result["material_initial_print_temperature"], nominal - 15)
        else:
            parsed = _literal(value, "float")
        result[key] = _profile_number(parsed, 90, 350)
    return result


def _process_literal(key, value, kind, *, neutral_shrinkage):
    if neutral_shrinkage and key == "layer_height" and isinstance(value, str):
        if match := _S8_LAYER_HEIGHT.fullmatch(value):
            value = match.group(1)
    return _literal(value, kind)


# Match the specific signed expression graph. Do not interpret arbitrary
# profiles: this implements only the authenticated cubic/lines branch.
_NOZZLE_SURFACE_ALIASES = {
    "skin_line_width": "line_width",
    "infill_line_width": "line_width",
    "infill_sparse_thickness": "resolveOrValue('layer_height')",
    "infill_pattern": "'lines' if infill_sparse_density > 50 else 'cubic'",
    "infill_line_distance": (
        '0 if infill_sparse_density == 0 else (((infill_line_width * 100) / '
        'infill_sparse_density) * (((4/3) - (1/3) * (infill_sparse_density / 100.0)) if '
        "infill_pattern in ['honeycomb', 'octagon'] else (2 if infill_pattern == 'grid' else (3 "
        "if infill_pattern in ['triangles', 'trihexagon', 'cubic', 'cubicsubdiv'] else (2 if "
        "infill_pattern in ['tetrahedral', 'quarter_cubic'] else (1 if infill_pattern in "
        "['cross', 'cross_3d'] else (1.6 if infill_pattern == 'lightning' else 1)))))))"
    ),
}


_NOZZLE_INFILL_ANGLES = "[0, 90] if infill_pattern == 'octagon' else [0, 60, 120] if infill_pattern == 'honeycomb' else [0] if infill_pattern == 'gyroid' else [ ]"


class CuraExteriorSurfaceProfileError(WorkerError):
    """The signed settings stack does not establish independent exterior skins."""


def _nozzle_exterior_settings(definitions, train, quality, diameter, top, bottom):
    from backend.core.slicer_cura_preview_contract import CURA_SURFACE_PATTERNS, CURA_TOP_SURFACE_PATTERNS

    # Match the reviewed definition graph and mirror ordinary CLI skin parameters,
    # not Uranium's unevaluated expressions or the special skin CLI defaults.
    shared = {
        "top_bottom_pattern": "lines", "top_bottom_pattern_0": "top_bottom_pattern",
        "top_bottom_extruder_nr": "-1", "skin_line_width": "line_width",
        "skin_angles": "[ ]", "skin_monotonic": False, "skin_material_flow": "material_flow",
        "material_flow": 100, "speed_topbottom": "speed_print / 2",
        "acceleration_topbottom": "acceleration_print", "jerk_topbottom": "jerk_print",
        "top_bottom_skin_merge_distance": "line_width * 3.0",
    }
    result = {}
    for side, mode, allowed in (("roofing", top, CURA_TOP_SURFACE_PATTERNS),
                                ("flooring", bottom, CURA_SURFACE_PATTERNS)):
        if mode is None:
            continue
        graph = {**shared, f"{side}_pattern": "top_bottom_pattern", f"{side}_layer_count": "0",
                 f"{side}_monotonic": True, f"{side}_extruder_nr": "top_bottom_extruder_nr",
                 f"{side}_line_width": "skin_line_width", f"{side}_angles": "skin_angles",
                 f"{side}_material_flow": "skin_material_flow", f"speed_{side}": "speed_topbottom",
                 f"acceleration_{side}": "acceleration_topbottom", f"jerk_{side}": "jerk_topbottom"}
        if side == "roofing":
            graph.update(roofing_expansion="0", material_delta_temperature_roofing=0)
        # The special wall feeds/flows/accelerations must match the unchanged ordinary
        # wall CLI literals. Do not emit different wall motion settings.
        same_as_wall = {f"{feature}_{side}": feature for feature in (
            "wall_0_material_flow", "wall_x_material_flow", "speed_wall_0", "speed_wall_x",
            "acceleration_wall_0", "acceleration_wall_x", "jerk_wall_0", "jerk_wall_x")}
        graph.update(same_as_wall)
        defaults = _effective_properties(
            definitions, train, (*graph, *same_as_wall.values()), cli_defaults=True,
        )
        if (mode not in allowed or _effective_properties(definitions, train, graph) != graph
                or not quality["values"].keys().isdisjoint(graph.keys() | set(same_as_wall.values()))
                or any(defaults[key] != defaults[base] for key, base in same_as_wall.items())
                or any(defaults[key] != defaults[base] for key, base in (
                    (f"acceleration_{side}", "acceleration_topbottom"), (f"jerk_{side}", "jerk_topbottom")))
                or defaults[f"{side}_extruder_nr"] != "-1" or defaults[f"{side}_angles"] != "[ ]"
                or defaults["skin_material_flow"] != 100):
            raise CuraExteriorSurfaceProfileError("This signed Cura profile needs unqualified exterior skin settings.")
        native = "lines" if mode == "monotonic_lines" else mode
        result.update({f"{side}_pattern": native, f"{side}_layer_count": 1,
                       f"{side}_monotonic": mode == "monotonic_lines", f"{side}_line_width": diameter,
                       f"{side}_material_flow": 100,
                       f"speed_{side}": _profile_number(defaults["speed_topbottom"], 1, 250)})
        if side == "flooring":
            # Native flooring skips the bed-contact layer; change only its own
            # pattern selector rather than the shared internal solid fill selector.
            result["top_bottom_pattern_0"] = native
    return result


class CuraInfillPatternProfileError(WorkerError):
    """The signed setting stack does not establish this native infill pattern."""


def nozzle_density_settings(width, density, pattern=None):
    from backend.core.slicer_cura_preview_contract import CURA_SPARSE_INFILL_PATTERNS

    # Exact bounded cases of the signed spacing law, never evaluate expressions.
    if pattern is None:
        pattern = "lines" if density > 50 else "cubic"
    if pattern not in CURA_SPARSE_INFILL_PATTERNS:
        raise CuraInfillPatternProfileError("Unsupported Cura sparse infill pattern.")
    multiplier = (3 if pattern in ("cubic", "triangles", "trihexagon", "cubicsubdiv")
                  else 2 if pattern in ("grid", "quarter_cubic")
                  else 1.6 if pattern == "lightning"
                  else (4 / 3) - (1 / 3) * (density / 100.0) if pattern == "honeycomb"
                  else 1)
    spacing = 0 if density == 0 else width * 100 / density * multiplier
    return {"infill_pattern": pattern, "infill_sparse_density": density, "infill_line_distance": spacing}


def _nozzle_surface_settings(definitions, train, quality, diameter, pattern=None, density_override=None, width_percent=None):
    derived = _effective_properties(
        definitions, train, (*_NOZZLE_SURFACE_ALIASES, "infill_sparse_density"),
    )
    density = _profile_number(_literal(derived.pop("infill_sparse_density", None), "float"), 0, 100)
    if (derived != _NOZZLE_SURFACE_ALIASES or
            not quality["values"].keys().isdisjoint((*derived, "infill_sparse_density"))):
        raise WorkerError("The selected Cura nozzle needs unqualified skin or infill expressions.")
    if density_override is not None:
        density = density_override
    width = diameter if width_percent is None else diameter * width_percent / 100
    density_settings = nozzle_density_settings(width, density, pattern)
    angles = {}
    if pattern is not None or density_override is not None or width_percent is not None:
        if (_effective_properties(definitions, train, ("infill_angles",)).get("infill_angles") != _NOZZLE_INFILL_ANGLES
                or "infill_angles" in quality["values"]):
            raise CuraInfillPatternProfileError("The selected signed Cura nozzle needs unqualified sparse infill angles.")
        angles["infill_angles"] = {"honeycomb": "[0,60,120]", "gyroid": "[0]"}.get(pattern, "[]")
    height = _profile_number(_literal(quality["values"].get("layer_height"), "float"), .04, .8)
    return {
        "skin_line_width": diameter, "infill_line_width": width,
        "infill_sparse_thickness": height, **density_settings, **angles,
    }


_NOZZLE_ADHESION_GRAPH = {
    "skirt_brim_line_width": "line_width",
    "initial_layer_line_width_factor": 100.0,
    "adhesion_type": "'skirt'",
    "skirt_line_count": 3,
    "skirt_height": "3 if resolveOrValue('skirt_gap') > 0.0 else 1",
    "brim_location": "outside",
    "skirt_gap": 10.0,
    "skirt_brim_minimal_length": 250,
    "brim_width": 8.0,
    "brim_gap": 0,
    "brim_line_count": (
        "math.ceil(brim_width / (skirt_brim_line_width * initial_layer_line_width_factor / 100.0))"
    ),
}


def _nozzle_adhesion_settings(definitions, train, quality, diameter, process=None, adhesion_mode=None):
    derived = _effective_properties(definitions, train, _NOZZLE_ADHESION_GRAPH)
    if derived != _NOZZLE_ADHESION_GRAPH or not quality["values"].keys().isdisjoint(derived):
        raise WorkerError("The selected Cura nozzle needs unqualified skirt or brim settings.")
    process = process or {}
    factor = process.get("initial_layer_width_percent", derived["initial_layer_line_width_factor"])
    gap = process.get("skirt_distance", derived["skirt_gap"]) if adhesion_mode == "skirt" else derived["skirt_gap"]
    width = process.get("brim_width", derived["brim_width"]) if adhesion_mode == "brim" else derived["brim_width"]
    exact_loops = adhesion_mode == "skirt" and "skirt_loops" in process
    return {
        "skirt_brim_line_width": diameter,
        "initial_layer_line_width_factor": factor,
        "skirt_line_count": process["skirt_loops"] if exact_loops else derived["skirt_line_count"],
        "skirt_height": 3 if gap > 0 else 1,
        "brim_location": derived["brim_location"],
        "skirt_gap": gap,
        # Cura may otherwise add extra loops to reach its minimum prime length.
        # Keep native automatic priming only for the profile's default count.
        "skirt_brim_minimal_length": 0 if exact_loops else derived["skirt_brim_minimal_length"],
        "brim_width": width,
        "brim_gap": derived["brim_gap"],
        "brim_line_count": math.ceil(width / (diameter * factor / 100)),
    }


class CuraSeamProfileError(WorkerError):
    """The signed settings stack does not establish the native seam choices."""


_NOZZLE_SEAM_TYPES = {"nearest": "shortest", "rear": "back", "random": "random"}
_NOZZLE_SEAM_GRAPH = {
    "z_seam_type": "'back'", "z_seam_position": "back", "z_seam_relative": False,
    "z_seam_on_vertex": False, "z_seam_corner": "'z_seam_corner_weighted'",
    "layer_start_at_z_seam": False,
    "z_seam_x": (
        "(0 if (z_seam_position == 'frontleft' or z_seam_position == 'left' or z_seam_position == 'backleft') "
        "else machine_width / 2 if (z_seam_position == 'front' or z_seam_position == 'back' or "
        "z_seam_position == 'middle') else machine_width) - "
        "(machine_width / 2 if z_seam_relative or machine_center_is_zero else 0)"
    ),
    "z_seam_y": (
        "(0 if (z_seam_position == 'frontleft' or z_seam_position == 'front' or z_seam_position == 'frontright') "
        "else machine_depth / 2 if (z_seam_position == 'left' or z_seam_position == 'right' or "
        "z_seam_position == 'middle') else machine_depth) - "
        "(machine_depth / 2 if z_seam_relative or machine_center_is_zero else 0)"
    ),
}


def _nozzle_seam_settings(definitions, train, quality, seam_position):
    geometry = {"machine_depth", "machine_width", "machine_center_is_zero"}
    actual = _effective_properties(definitions, train, _NOZZLE_SEAM_GRAPH.keys() | geometry)
    if (type(seam_position) is not str or seam_position not in _NOZZLE_SEAM_TYPES
            or {key: actual.get(key) for key in _NOZZLE_SEAM_GRAPH} != _NOZZLE_SEAM_GRAPH
            or not quality["values"].keys().isdisjoint(_NOZZLE_SEAM_GRAPH.keys() | geometry)):
        raise CuraSeamProfileError("The selected signed Cura nozzle needs unqualified seam settings.")
    rear = seam_position == "rear"
    # The signed function adds each mesh's bounding-box centre. In the
    # model-relative Back formula X cancels and Y is half the signed depth.
    target = {"z_seam_x": 0, "z_seam_y": _profile_number(actual.get("machine_depth"), 20, 2000) / 2} if rear else {}
    return {
        "z_seam_type": _NOZZLE_SEAM_TYPES[seam_position], "z_seam_position": "back",
        "z_seam_relative": rear, "z_seam_on_vertex": False,
        "z_seam_corner": "z_seam_corner_weighted", "layer_start_at_z_seam": False,
        **target,
    }


class CuraIroningProfileError(WorkerError):
    """The signed settings stack does not establish top-surface ironing."""


_NOZZLE_IRON_GRAPH = {
    "ironing_enabled": False, "ironing_only_highest_layer": False,
    "ironing_pattern": "zigzag", "ironing_monotonic": False, "ironing_line_spacing": .1,
    "ironing_flow": 10.0,
    "ironing_inset": (
        "wall_line_width_0 / 2 + (ironing_line_spacing - skin_line_width * (1.0 + ironing_flow / 100) / 2 "
        "if ironing_pattern == 'concentric' else skin_line_width * (1.0 - ironing_flow / 100) / 2)"
    ),
    "speed_ironing": "speed_topbottom * 20 / 30",
    "speed_topbottom": "speed_print / 2", "speed_print": 50.0,
}


def _nozzle_ironing_settings(definitions, train, quality, diameter, ironing_type, *, widths=None):
    from backend.core.slicer_cura_preview_contract import CURA_IRONING_MODES

    values = quality["values"]
    actual = _effective_properties(definitions, train, _NOZZLE_IRON_GRAPH)
    if (ironing_type not in CURA_IRONING_MODES or actual != _NOZZLE_IRON_GRAPH
            or not values.keys().isdisjoint(_NOZZLE_IRON_GRAPH.keys() - {"speed_print"})):
        raise CuraIroningProfileError("The selected signed Cura nozzle needs unqualified ironing settings.")
    speed = _literal(values["speed_print"], "float") if "speed_print" in values else actual["speed_print"]
    speed = _profile_number(speed, 1, 500)
    widths = widths or {}
    outer = widths.get("wall_line_width_0", diameter)
    skin = widths.get("skin_line_width", diameter)
    return {
        "ironing_enabled": ironing_type != "no ironing",
        "ironing_only_highest_layer": ironing_type == "topmost",
        "ironing_pattern": actual["ironing_pattern"], "ironing_monotonic": actual["ironing_monotonic"],
        "ironing_line_spacing": actual["ironing_line_spacing"], "ironing_flow": actual["ironing_flow"],
        "ironing_inset": outer / 2 + skin * (1.0 - actual["ironing_flow"] / 100) / 2,
        "speed_ironing": speed / 2 * 20 / 30,
    }


# A raft is a separate deposited base, not an alias for model support.
_NOZZLE_RAFT_LITERALS = {
    "raft_airgap": .3, "raft_interface_layers": 1, "raft_surface_layers": 2,
    "raft_interface_z_offset": 0.0, "raft_surface_z_offset": 0.0,
    "raft_base_wall_count": 1, "raft_interface_wall_count": 0, "raft_surface_wall_count": 0,
    "raft_base_flow": 100.0, "raft_interface_flow": 100.0, "raft_surface_flow": 100.0,
    **{f"raft_{stage}_{key}": value for stage in ("base", "interface", "surface")
       for key, value in {"margin": 15, "smoothing": 5, "infill_overlap_mm": 0}.items()},
}
_NOZZLE_RAFT_GRAPH = {
    **_NOZZLE_RAFT_LITERALS,
    "raft_margin": 15, "raft_smoothing": 5, "raft_wall_count": 1, "raft_flow": 100.0,
    "raft_base_wall_count": "raft_wall_count",
    "layer_0_z_overlap": "raft_airgap / 2",
    **{f"raft_{stage}_{key}": f"raft_{key}" for stage in ("base", "interface", "surface")
       for key in ("margin", "smoothing", "flow")},
    **{f"raft_{stage}_infill_overlap": 0 for stage in ("base", "interface", "surface")},
    **{f"raft_{stage}_infill_overlap_mm": f"raft_{stage}_line_width * raft_{stage}_infill_overlap / 100"
       for stage in ("base", "interface", "surface")},
    "raft_base_thickness": "resolveOrValue('layer_height_0') * 1.2",
    "raft_base_line_width": "machine_nozzle_size * 2",
    "raft_base_line_spacing": "raft_base_line_width * 2",
    "raft_interface_thickness": "resolveOrValue('layer_height') * 1.5",
    "raft_interface_line_width": "line_width * 2",
    "raft_interface_line_spacing": "raft_interface_line_width + 0.2",
    "raft_surface_thickness": "resolveOrValue('layer_height')",
    "raft_surface_line_width": "line_width",
    "raft_surface_line_spacing": "raft_surface_line_width",
}


def _nozzle_raft_settings(definitions, train, quality, diameter):
    actual = _effective_properties(definitions, train, _NOZZLE_RAFT_GRAPH)
    values = quality["values"]
    if actual != _NOZZLE_RAFT_GRAPH or not values.keys().isdisjoint(_NOZZLE_RAFT_GRAPH):
        raise WorkerError("The selected Cura nozzle needs unqualified raft settings.")
    first = _profile_number(_literal(values.get("layer_height_0"), "float"), .04, 1)
    height = _profile_number(_literal(values.get("layer_height"), "float"), .04, .8)
    return {
        **_NOZZLE_RAFT_LITERALS,
        "layer_0_z_overlap": _NOZZLE_RAFT_LITERALS["raft_airgap"] / 2,
        "raft_base_thickness": first * 1.2,
        "raft_base_line_width": diameter * 2,
        "raft_base_line_spacing": diameter * 4,
        "raft_interface_thickness": height * 1.5,
        "raft_interface_line_width": diameter * 2,
        "raft_interface_line_spacing": diameter * 2 + .2,
        "raft_surface_thickness": height,
        "raft_surface_line_width": diameter,
        "raft_surface_line_spacing": diameter,
    }


_NOZZLE_SUPPORT_GRAPH = {
    "support_structure": "normal",
    "support_type": "everywhere",
    "support_line_width": "line_width",
    "support_infill_rate": "0 if support_enable and support_structure == 'tree' else 20",
    "support_pattern": "'zigzag'",
    "support_line_distance": (
        "0 if support_infill_rate == 0 else (support_line_width * 100) / support_infill_rate * "
        "(2 if support_pattern == 'grid' else (3 if support_pattern == 'triangles' else 1))"
    ),
    "support_initial_layer_line_distance": "support_line_distance",
    "support_infill_sparse_thickness": "resolveOrValue('layer_height')",
    "support_angle": "math.floor(math.degrees(math.atan(line_width / 2.0 /layer_height)))",
    "support_z_distance": "layer_height if layer_height >= 0.16 else layer_height * 2",
    "support_xy_distance": "wall_line_width_0 * 2",
    "support_xy_distance_overhang": "wall_line_width_0",
    "support_offset": "support_line_width + 0.4 if support_structure == 'normal' else 0.0",
    "support_wall_count": (
        "1 if support_structure == 'tree' else (1 if (support_pattern == 'grid' or "
        "support_pattern == 'triangles' or support_pattern == 'concentric') else 0)"
    ),
    "support_interface_enable": True,
    "support_interface_pattern": "'grid'",
    "support_interface_line_width": "line_width",
    "support_interface_density": 33.333,
    "support_interface_height": "layer_height * 4",
    "support_brim_enable": True,
    "support_brim_width": 4,
    "support_brim_line_count": (
        "round(support_brim_width / (skirt_brim_line_width * initial_layer_line_width_factor / 100.0))"
    ),
}

for _side in ("roof", "bottom"):
    for _key in ("enable", "height", "pattern", "line_width", "density"):
        _suffix = "interface_enable" if _key == "enable" else f"interface_{_key}"
        _NOZZLE_SUPPORT_GRAPH[f"support_{_side}_{_key}"] = (
            f"extruderValue(support_{_side}_extruder_nr, 'support_{_suffix}')"
        )
    _NOZZLE_SUPPORT_GRAPH[f"support_{_side}_line_distance"] = (
        f"0 if support_{_side}_density == 0 else (support_{_side}_line_width * 100) / "
        f"support_{_side}_density * (2 if support_{_side}_pattern == 'grid' else "
        f"(3 if support_{_side}_pattern == 'triangles' else 1))"
    )
_NOZZLE_SUPPORT_GRAPH.update(
    support_top_distance=(
        "extruderValue(support_roof_extruder_nr if support_roof_enable else support_infill_extruder_nr, "
        "'support_z_distance')"
    ),
    support_bottom_distance=(
        "extruderValue(support_bottom_extruder_nr if support_bottom_enable else support_infill_extruder_nr, "
        "'support_z_distance') if support_type == 'everywhere' else 0"
    ),
)


class CuraTreeProfileError(WorkerError):
    """This signed selection cannot bind the reviewed native tree graph."""


_NOZZLE_TREE_GRAPH = {
    "support_tree_angle": "max(min(support_angle, 85), 20)",
    "support_tree_angle_slow": "support_tree_angle * 2 / 3",
    "support_tree_tip_diameter": "support_line_width * 2",
    "support_tree_top_rate": "30 if support_roof_enable else 10",
    "support_tree_rest_preference": "'buildplate' if support_type == 'buildplate' else 'graceful'",
    "support_tree_branch_diameter": 5,
    "support_tree_max_diameter": 25,
    "support_tree_branch_diameter_angle": 7,
    "support_tree_smooth_layers": 0,
    "support_tree_max_diameter_increase_by_merges_when_support_to_model": 1,
    "support_tree_min_height_to_model": 3,
    "support_tree_bp_diameter": 7.5,
    "support_tree_limit_branch_reach": True,
    "support_tree_branch_reach_limit": 30,
}


def _qualified_nozzle_tree(definitions, train, quality, normal):
    if (_effective_properties(definitions, train, _NOZZLE_TREE_GRAPH) != _NOZZLE_TREE_GRAPH
            or not quality["values"].keys().isdisjoint(_NOZZLE_TREE_GRAPH)):
        raise CuraTreeProfileError("The selected signed Cura profile needs unqualified tree support settings.")
    angle = max(min(normal["support_angle"], 85), 20)
    return {
        "support_structure": "tree",
        "support_infill_rate": 0,
        "support_line_distance": 0,
        "support_initial_layer_line_distance": 0,
        "support_wall_count": 1,
        "support_offset": 0,
        "support_tree_angle": angle,
        "support_tree_angle_slow": angle * 2 / 3,
        "support_tree_tip_diameter": 2 * normal["support_line_width"],
        "support_tree_top_rate": 30 if normal["support_roof_enable"] else 10,
        "support_tree_rest_preference": "buildplate" if normal["support_type"] == "buildplate" else "graceful",
    }


def _nozzle_support_settings(definitions, train, quality, diameter, *, tree_supports=False,
                             buildplate_supports=False, process=None, outer_wall_width=None):
    derived = _effective_properties(definitions, train, _NOZZLE_SUPPORT_GRAPH)
    values = quality["values"]
    key = "support_interface_height"
    if (derived != _NOZZLE_SUPPORT_GRAPH or values.get(key) != "=layer_height*4"
            or not values.keys().isdisjoint(derived.keys() - {key})):
        raise WorkerError("The selected Cura nozzle needs unqualified normal support settings.")
    layer = _profile_number(_literal(values.get("layer_height"), "float"), .04, .8)
    distance = layer if layer >= .16 else layer * 2
    process = process or {}
    outer_width = diameter if outer_wall_width is None else outer_wall_width
    result = {
        "support_structure": "normal",
        "support_type": "buildplate" if buildplate_supports else "everywhere",
        "support_line_width": diameter,
        "support_infill_rate": 20,
        "support_pattern": "zigzag",
        "support_line_distance": 5 * diameter,
        "support_initial_layer_line_distance": 5 * diameter,
        "support_infill_sparse_thickness": layer,
        "support_angle": process.get("support_threshold_angle", math.floor(math.degrees(math.atan(diameter / (2 * layer))))),
        "support_top_distance": process.get("support_top_z_distance", distance),
        "support_bottom_distance": 0 if buildplate_supports else process.get("support_bottom_z_distance", distance),
        "support_xy_distance": 2 * outer_width,
        "support_xy_distance_overhang": outer_width,
        "support_offset": diameter + .4,
        "support_wall_count": 0,
        "support_brim_enable": True,
        "support_brim_line_count": round(derived["support_brim_width"] /
                                         (diameter * process.get("initial_layer_width_percent", 100) / 100)),
    }
    for side, region in (("roof", "top"), ("bottom", "bottom")):
        density = process.get(f"support_interface_{region}_density", derived["support_interface_density"])
        result.update({
            f"support_{side}_enable": True,
            f"support_{side}_height": 4 * layer,
            f"support_{side}_pattern": "grid",
            f"support_{side}_line_width": diameter,
            f"support_{side}_line_distance": 200 * diameter / density,
        })
    for side, field in (("roof", "support_interface_top_layers"), ("bottom", "support_interface_bottom_layers")):
        if field in process:
            count = process[field]
            result[f"support_{side}_enable"] = count > 0
            result[f"support_{side}_height"] = count * layer
    if tree_supports:
        # Cura's tree body uses its walls rather than the normal support
        # grid. Mesh-local enable can request trees even when the plate
        # toggle is off; bind the tree leaves for either invocation.
        result.update(_qualified_nozzle_tree(definitions, train, quality, result))
    return result


_LINE_ONLY_DISTANCE = (
    "0 if infill_sparse_density == 0 else (infill_line_width * 100) / infill_sparse_density * "
    "(2 if infill_pattern == 'grid' else (3 if infill_pattern == 'triangles' or infill_pattern == 'trihexagon' or "
    "infill_pattern == 'cubic' or infill_pattern == 'cubicsubdiv' else (2 if infill_pattern == 'tetrahedral' or "
    "infill_pattern == 'quarter_cubic' else (1 if infill_pattern == 'cross' or infill_pattern == 'cross_3d' else 1))))"
)
_WALL_COUNT_EXPRESSION = (
    "1 if magic_spiralize else max(1, round((wall_thickness - wall_line_width_0) / "
    "wall_line_width_x) + 1) if wall_thickness != 0 else 0"
)


def _plain_nozzle_settings(definitions, train, quality, diameter):
    values = quality["values"]
    if (set(values) - {*_PROCESS, "wall_thickness", "top_bottom_thickness", "support_interface_height"}
            or values.get("support_enable", "False").lower() != "false"):
        raise WorkerError("This matched Cura quality needs settings outside the supported plain-nozzle rules.")
    shells = _effective_properties(definitions, train, _SHELL_WIDTH_ALIASES)
    line = shells.pop("line_width")
    derived_aliases = {k: v for k, v in _SHELL_WIDTH_ALIASES.items() if k != "line_width"}
    if shells != derived_aliases or line not in ("machine_nozzle_size", "machine_nozzle_size * 1.1"):
        raise WorkerError("The signed Cura nozzle has unqualified path-width expressions.")
    width = round(diameter * (1.1 if line.endswith("* 1.1") else 1), 8)
    surface = _effective_properties(definitions, train, (*_NOZZLE_SURFACE_ALIASES, "infill_sparse_density"))
    density = _profile_number(_literal(surface.pop("infill_sparse_density"), "float"), 1, 100)
    if surface == _NOZZLE_SURFACE_ALIASES:
        pattern = "lines" if density > 50 else "cubic"
    elif surface == {**_NOZZLE_SURFACE_ALIASES, "infill_pattern": "'lines'", "infill_line_distance": _LINE_ONLY_DISTANCE}:
        pattern = "lines"
    else:
        raise WorkerError("The selected Cura nozzle has unqualified skin or infill settings.")
    adhesion = _effective_properties(definitions, train, _NOZZLE_ADHESION_GRAPH)
    factor = _profile_number(adhesion.pop("initial_layer_line_width_factor"), 80, 200)
    gap = _profile_number(adhesion.pop("skirt_gap"), 0, 25)
    tracks = adhesion.pop("skirt_line_count")
    style = adhesion.pop("adhesion_type")
    varied = {"initial_layer_line_width_factor", "skirt_gap", "skirt_line_count", "adhesion_type"}
    if (adhesion != {k: v for k, v in _NOZZLE_ADHESION_GRAPH.items() if k not in varied}
            or style not in ("'skirt'", "'none' if support_enable else 'skirt'")
            or type(tracks) is not int or not 1 <= tracks <= 12):
        raise WorkerError("The signed Cura nozzle has unqualified native skirt settings.")
    if (not values.keys().isdisjoint((*_SHELL_WIDTH_ALIASES, *_NOZZLE_SURFACE_ALIASES, *_NOZZLE_ADHESION_GRAPH,
                                    "infill_sparse_density", "machine_nozzle_size", "top_layers", "bottom_layers",
                                    "wall_line_count", "support_enable"))
            or values.get("wall_thickness") not in ("=line_width*2", "=line_width*3")
            or values.get("top_bottom_thickness") not in ("=layer_height_0+layer_height*3", "=layer_height_0+layer_height*4")):
        raise WorkerError("The selected Cura quality needs unqualified wall or surface precedence.")
    closing = _effective_properties(definitions, train, ("wall_line_count", "top_layers", "bottom_layers",
                                                        "top_thickness", "bottom_thickness"))
    if (closing != {"wall_line_count": _WALL_COUNT_EXPRESSION,
                    "top_layers": "math.ceil(round(top_thickness / resolveOrValue('layer_height'), 4))",
                    "bottom_layers": "math.ceil(round(bottom_thickness / resolveOrValue('layer_height'), 4))",
                    "top_thickness": "top_bottom_thickness", "bottom_thickness": "top_bottom_thickness"}):
        raise WorkerError("The selected Cura stack has unqualified native wall or surface formulas.")
    layer = _profile_number(_literal(values.get("layer_height"), "float"), .04, .8)
    first = _profile_number(_literal(values.get("layer_height_0"), "float"), .04, 1)
    multiplier = int(values["top_bottom_thickness"][-1])
    layers = math.ceil(round((first + layer * multiplier) / layer, 4))
    return (
        {"adhesion_type": "skirt", "support_enable": False, "wall_line_count": int(values["wall_thickness"][-1]),
         "top_layers": layers, "bottom_layers": layers},
        {"machine_nozzle_size": diameter, **dict.fromkeys(_SHELL_WIDTH_LEAVES, width),
         "skin_line_width": width, "infill_line_width": width, "infill_sparse_thickness": layer,
         "infill_pattern": pattern, "infill_sparse_density": density,
         "infill_line_distance": width * 100 / density * (1 if pattern == "lines" else 3),
         "skirt_brim_line_width": width, "initial_layer_line_width_factor": factor, "skirt_line_count": tracks,
         "skirt_gap": gap, "skirt_height": 3 if gap > 0 else 1,
         "skirt_brim_minimal_length": adhesion["skirt_brim_minimal_length"]},
    )


class CuraPlateProcessProfileError(WorkerError):
    """The signed recipe does not establish the selected plate override."""


_NOZZLE_PLATE_COUNT_MAP = {
    "wall_loops": ("wall_line_count",),
    "top_shell_layers": ("top_layers",),
    "bottom_shell_layers": ("bottom_layers", "initial_bottom_layers"),
}
_NOZZLE_PLATE_COUNT_GRAPH = {
    "wall_line_count": _WALL_COUNT_EXPRESSION,
    "top_layers": "math.ceil(round(top_thickness / resolveOrValue('layer_height'), 4))",
    "bottom_layers": "math.ceil(round(bottom_thickness / resolveOrValue('layer_height'), 4))",
    "initial_bottom_layers": "max(0, int(round((bottom_thickness - layer_height_0) / resolveOrValue('layer_height'), 4) + 1))",
}


def _nozzle_spiral_settings(definitions, train, quality):
    # Use the signed profile's resolved solid bottom instead of the CLI's
    # fallback layer count. Do not replace a different thickness graph.
    formula = {"bottom_thickness": "top_bottom_thickness",
               "bottom_layers": _NOZZLE_PLATE_COUNT_GRAPH["bottom_layers"],
               "initial_bottom_layers": _NOZZLE_PLATE_COUNT_GRAPH["initial_bottom_layers"]}
    values = quality["values"]
    thickness = values.get("top_bottom_thickness")
    if (_effective_properties(definitions, train, formula) != formula
            or not values.keys().isdisjoint(formula)
            or thickness not in ("=layer_height_0+layer_height*3", "=layer_height_0+layer_height*4")):
        raise WorkerError("This signed Cura profile has no verified solid vase bottom.")
    layer = _profile_number(_literal(values.get("layer_height"), "float"), .04, .8)
    first = _profile_number(_literal(values.get("layer_height_0"), "float"), .04, 1)
    extra = int(thickness[-1])
    bottom = math.ceil(round((first + layer * extra) / layer, 4))
    if not 1 <= bottom <= 20:
        raise WorkerError("This signed Cura profile has no verified solid vase bottom.")
    return {"magic_spiralize": True, "smooth_spiralized_contours": True,
            "wall_line_count": 1, "top_layers": 0, "infill_sparse_density": 0,
            "bottom_layers": bottom, "initial_bottom_layers": extra + 1}


def _nozzle_plate_counts(definitions, train, quality, process):
    result = {target: process[field] for field, targets in _NOZZLE_PLATE_COUNT_MAP.items()
              if field in process for target in targets}
    if result and (_effective_properties(definitions, train, result) !=
                   {key: _NOZZLE_PLATE_COUNT_GRAPH[key] for key in result}
                   or not quality["values"].keys().isdisjoint(result)):
        raise CuraPlateProcessProfileError("The signed Cura profile needs unqualified wall or shell expressions.")
    return result


_NOZZLE_PLATE_HEIGHT_MAP = {"layer_height": "layer_height", "initial_layer_print_height": "layer_height_0"}
_NOZZLE_PLATE_SPEED_MAP = {
    "outer_wall_speed": "speed_wall_0", "inner_wall_speed": "speed_wall_x",
    "sparse_infill_speed": "speed_infill", "travel_speed": "speed_travel",
    "initial_layer_speed": "speed_print_layer_0", "initial_layer_travel_speed": "speed_travel_layer_0",
}
_NOZZLE_PLATE_SPEED_GRAPH = {
    "speed_wall_0": "speed_wall", "speed_wall_x": "speed_wall", "speed_infill": "speed_print",
    "speed_travel": "150.0 if speed_print < 60 else 250.0 if speed_print > 100 else speed_print * 2.5",
    "speed_print_layer_0": "speed_layer_0",
    "speed_travel_layer_0": "100 if speed_layer_0 < 20 else 150 if speed_layer_0 > 30 else speed_layer_0 * 5",
}


def _nozzle_plate_motion(definitions, train, quality, diameter, process, exterior):
    heights = {target: process[key] for key, target in _NOZZLE_PLATE_HEIGHT_MAP.items() if key in process}
    # The signed Cura base declares its height warning at 80% of the active
    # nozzle diameter. Do not alter an unselected preset height to satisfy it.
    if heights and (any(value > round(.8 * diameter, 5) for value in heights.values())
                    or not heights.keys() <= quality["values"].keys()):
        raise CuraPlateProcessProfileError("Choose Cura layer heights no greater than 80% of the signed nozzle diameter.")
    speeds = {target: process[key] for key, target in _NOZZLE_PLATE_SPEED_MAP.items() if key in process}
    if speeds:
        limit_keys = ("machine_max_feedrate_x", "machine_max_feedrate_y")
        graph = {key: _NOZZLE_PLATE_SPEED_GRAPH[key] for key in speeds}
        for side in ("roofing", "flooring"):
            if f"{side}_pattern" in exterior:
                graph.update({f"{key}_{side}": key for key in speeds if key in ("speed_wall_0", "speed_wall_x")})
        actual = _effective_properties(definitions, train, (*graph, *limit_keys))
        if ({key: actual.get(key) for key in graph} != graph
                or any(type(actual.get(key)) not in (int, float) or not math.isfinite(actual[key])
                       or actual[key] < max(speeds.values()) for key in limit_keys)):
            raise CuraPlateProcessProfileError("The selected Cura profile has unqualified speed or feed limits.")
        # In Cura the exposed roofs/floors can have their own wall feed leaves.
        # Their signed aliases must continue inheriting our chosen wall speed.
        speeds.update({key: speeds[alias] for key, alias in graph.items() if key not in speeds and alias in speeds})
    return heights, speeds


_NOZZLE_PLATE_WIDTH_MAP = {
    "outer_wall_width_percent": "wall_line_width_0",
    "inner_wall_width_percent": "wall_line_width_x",
    "skin_width_percent": "skin_line_width",
}


def _bind_nozzle_witness(resources, index, version, machine_id, trains, definitions,
                         quality_path, quality, material_paths, variant_path, variant_quality_path, *,
                         source_receipt, catalogue_options, tree_supports=False, raft_adhesion=False, buildplate_supports=False,
                         ironing_type=None, seam_position=None, sparse_infill_pattern=None,
                         top_surface_pattern=None, bottom_surface_pattern=None, plate_process=None, adhesion_mode=None, spiral_vase=False):
    from .cura_nozzle_catalogue import signed_nozzle_catalogue
    from .cura_placed_plate import _CURA_514_SHA256, _matches_appimage

    material = material_paths.get(0)
    expected = _NOZZLE_WITNESS.get((version, machine_id, variant_path)) if isinstance(variant_path, str) else None
    selected = (variant_path, quality_path, variant_quality_path, material)
    plain = selected != expected
    if set(trains) != {"0"}:
        raise WorkerError("This Cura nozzle selection does not match a supported tool topology.")
    if plain:
        # Qualify the exact engine and supported expression family, not
        # specific printer names or every selectable diameter. Recognition
        # alone (or a newer engine with identical XML) is never a grant.
        if (material != _GENERIC_PLA_175 or version != "5.14.0"
                or not _matches_appimage(resources.parent, source_receipt, _CURA_514_SHA256)):
            raise WorkerError("This signed Cura nozzle combination is not qualified under the plain-nozzle rules for this release.")
        if catalogue_options is None:
            catalogue_options = signed_nozzle_catalogue(resources.parent, version, machine_id, quality_path,
                                                         material, manifest=index)
        if not any(row["variant_path"] == variant_path and row["variant_quality_path"] == variant_quality_path
                   for row in catalogue_options):
            raise WorkerError("The chosen Cura nozzle and quality are not a matched signed pair.")
    variant = parse_instance(_read_signed(resources, index, variant_path, 256 * 1024))
    tool_quality = parse_instance(_read_signed(resources, index, variant_quality_path, 256 * 1024))
    if (variant["type"] != "variant" or variant["definition"] != machine_id
            or variant["metadata"].get("hardware_type") != "nozzle"
            or set(variant["values"]) != {"machine_nozzle_size"}
            or tool_quality["type"] != "quality" or tool_quality["definition"] != quality["definition"]
            or tool_quality["metadata"].get("variant") != variant["name"]
            or tool_quality["metadata"].get("material") != "generic_pla"
            or tool_quality["metadata"].get("quality_type") != quality["metadata"].get("quality_type")
            or quality["metadata"].get("global_quality", "").lower() != "true"
            or tool_quality["values"]):
        raise WorkerError("The signed Cura nozzle or quality needs unsupported setting precedence.")
    diameter = _profile_number(_literal(variant["values"]["machine_nozzle_size"], "float"), .1, 2)
    train = _lineage(resources, index, trains["0"], train=True)
    provenance = {"resource": variant_path, "sha256": index[variant_path], "diameter_mm": diameter,
                  "tool_quality_resource": variant_quality_path, "tool_quality_sha256": index[variant_quality_path]}
    if plain:
        if spiral_vase:
            raise WorkerError("This signed Cura nozzle only qualifies for plain plates.")
        if plate_process:
            raise CuraPlateProcessProfileError("This signed Cura nozzle is not qualified for plate process overrides.")
        if top_surface_pattern is not None or bottom_surface_pattern is not None:
            raise CuraExteriorSurfaceProfileError("This signed Cura nozzle is not qualified for exterior surfaces.")
        if sparse_infill_pattern is not None:
            raise CuraInfillPatternProfileError("This signed Cura nozzle is not qualified for sparse infill patterns.")
        if seam_position is not None:
            raise CuraSeamProfileError("This signed Cura nozzle is not qualified for seam position.")
        if ironing_type is not None:
            raise CuraIroningProfileError("This signed Cura nozzle is not qualified for top-surface ironing.")
        if tree_supports:
            raise CuraTreeProfileError("This signed Cura nozzle is not qualified for tree supports.")
        if buildplate_supports:
            raise WorkerError("This signed Cura nozzle is not qualified for build-plate-only support placement.")
        if raft_adhesion:
            raise WorkerError("This signed Cura nozzle is not qualified for raft adhesion.")
        _profile_number(diameter, .3, .6)
        settings, nozzle = _plain_nozzle_settings(definitions, train, quality, diameter)
        return settings, nozzle, {**provenance, "plain_only": True}
    expressions = _effective_properties(definitions, train, _SHELL_WIDTH_ALIASES)
    if (expressions != _SHELL_WIDTH_ALIASES
            or not quality["values"].keys().isdisjoint((*_SHELL_WIDTH_ALIASES, "machine_nozzle_size"))):
        raise WorkerError("The selected Cura nozzle needs unqualified shell width expressions.")
    from backend.core.slicer_cura_preview_contract import cura_plate_process_settings

    process = cura_plate_process_settings(plate_process or {})
    exterior = _nozzle_exterior_settings(
        definitions, train, quality, diameter, top_surface_pattern, bottom_surface_pattern,
    )
    heights, speeds = _nozzle_plate_motion(definitions, train, quality, diameter, process, exterior)
    # Keep the audited signed quality and receipt intact. Derive ephemeral
    # dependent layers, support distances and raft sizing from the chosen height.
    if heights:
        quality = {**quality, "values": {**quality["values"], **{key: str(value) for key, value in heights.items()}}}
    raft = _nozzle_raft_settings(definitions, train, quality, diameter) if raft_adhesion else {}
    widths = {target: diameter * process[field] / 100 for field, target in _NOZZLE_PLATE_WIDTH_MAP.items()
              if field in process}
    if "skin_line_width" in widths:
        aliases = dict.fromkeys(("roofing_line_width", "flooring_line_width"), "skin_line_width")
        if (_effective_properties(definitions, train, aliases) != aliases
                or not quality["values"].keys().isdisjoint(aliases)):
            raise CuraPlateProcessProfileError("The signed Cura profile needs unqualified skin-width expressions.")
        widths.update(dict.fromkeys(aliases, widths["skin_line_width"]))
    ironing = (_nozzle_ironing_settings(definitions, train, quality, diameter, ironing_type, widths=widths)
               if ironing_type is not None else {})
    seam = (_nozzle_seam_settings(definitions, train, quality, seam_position)
            if seam_position is not None else {})
    density = process.get("sparse_infill_density")
    sparse_width = process.get("sparse_infill_width_percent")
    surface = _nozzle_surface_settings(definitions, train, quality, diameter, sparse_infill_pattern, density, sparse_width)
    counts = _nozzle_plate_counts(definitions, train, quality, process)
    plate_pattern = ({key: surface[key] for key in ("infill_pattern", "infill_angles", "infill_line_distance",
                                                     "infill_sparse_density", "infill_line_width")}
                     if sparse_infill_pattern is not None or density is not None or sparse_width is not None else {})
    raft_overlap = {"layer_0_z_overlap": raft.pop("layer_0_z_overlap")} if raft else {}
    spiral = _nozzle_spiral_settings(definitions, train, quality) if spiral_vase else {}
    return (
        {"adhesion_type": "skirt", **raft_overlap, **ironing, **seam, **plate_pattern, **exterior, **counts, **heights, **speeds, **widths,
         **({"support_type": "buildplate"} if buildplate_supports else {}), **spiral},
        {"machine_nozzle_size": diameter, **dict.fromkeys(_SHELL_WIDTH_LEAVES, diameter),
         **surface, **exterior, **counts, **heights, **speeds, **widths,
         **_nozzle_adhesion_settings(definitions, train, quality, diameter, process, adhesion_mode),
         **raft, **ironing, **seam,
         **_nozzle_support_settings(definitions, train, quality, diameter, tree_supports=tree_supports,
                                    buildplate_supports=buildplate_supports, process=process,
                                    outer_wall_width=widths.get("wall_line_width_0")), **spiral},
        provenance,
    )


class CuraFilamentDiameterError(WorkerError):
    """The signed material's physical diameter does not match the signed printer."""


class CuraStandbyProfileError(WorkerError):
    """Standby cannot safely be applied to this signed tool/material stack."""


def _independent_nozzle_heaters(machine, train):
    share, temp, flavor = "machine_extruders_share_heater", "machine_nozzle_temp_enabled", "machine_gcode_flavor"
    expected = share, temp, flavor
    effective = _effective_properties(machine, train, expected)
    literal = _effective_properties(machine, train, expected, cli_defaults=True)
    # Recognise only the exact signed S5 declaration and Griffin value,
    # not a general evaluation of Uranium expressions.
    enabled = effective[temp] if temp in effective else None
    effective_on = enabled is True or (
        enabled == 'machine_gcode_flavor != "UltiGCode"' and effective.get(flavor) == literal.get(flavor) == "Griffin"
    )
    return effective_on and literal.get(temp) is True and effective.get(share) is False and literal.get(share) is False


def _bind(runtime, version, machine_id, extruder_count, quality_path, material_paths,
          preserve_placement, variant_path, variant_quality_path, source_receipt, catalogue_options,
          tree_supports=False, raft_adhesion=False, buildplate_supports=False, ironing_type=None,
          seam_position=None, sparse_infill_pattern=None, top_surface_pattern=None, bottom_surface_pattern=None, plate_process=None, adhesion_mode=None, spiral_vase=False, tool_standby=None):
    root = Path(runtime)
    resources = root / "resources"
    index = read_cura_resource_manifest(root, version)
    definitions = _lineage(resources, index, machine_id)
    machine = resolve_machine_definition(machine_id, definitions)
    meta = machine["metadata"]
    if meta.get("visible") is not True:
        raise WorkerError("Selected Cura printer is not visible in its signed catalogue.")
    trains = meta.get("machine_extruder_trains")
    if (type(extruder_count) is not int or not 1 <= extruder_count <= 16
            or not isinstance(trains, dict)
            or set(trains) != {str(i) for i in range(extruder_count)}):
        raise WorkerError("Profile-bound Cura fixture requires the exact native tool topology.")
    if tool_standby is not None:
        from backend.core.slicer_cura_preview_contract import preview_tool_standby
        try:
            tool_standby = preview_tool_standby(tool_standby)
        except ValueError as exc:
            raise CuraStandbyProfileError(str(exc)) from exc
        if extruder_count != 2 or not isinstance(material_paths, dict) or set(material_paths) != {0, 1}:
            raise CuraStandbyProfileError("Cura standby needs two independently heated tools and signed materials.")
    settings, tools, sources = {}, {}, {"machine": machine_id, "quality": None, "materials": {}}
    quality_has_width_override = False
    quality = None
    if quality_path is not None:
        if not isinstance(quality_path, str) or not quality_path.startswith("quality/"):
            raise WorkerError("Select an official Cura quality for this printer.")
        quality = parse_instance(_read_signed(resources, index, quality_path, 256 * 1024))
        family = meta.get("quality_definition")
        if family is not None and (not isinstance(family, str) or family not in definitions):
            raise WorkerError("Cura quality family is outside the printer ancestry.")
        info = quality["metadata"]
        if (quality["type"] != "quality" or quality["definition"] not in {machine_id, family}
                or info.get("global_quality", "").strip().lower() == "false"
                or "position" in info or info.get("variant") or info.get("material")):
            raise WorkerError("Cura quality is not an independent global profile for this printer.")
        for key in quality["values"].keys() & _PROCESS.keys():
            kind, lo, hi = _PROCESS[key]
            literal = _process_literal(
                key, quality["values"][key], kind,
                neutral_shrinkage=(preserve_placement and version == "5.14.0"
                                   and machine_id == "ultimaker_s8"),
            )
            if kind != "bool":
                _profile_number(literal, lo, hi)
            settings[key] = literal
        if not settings:
            raise WorkerError("Selected Cura quality has no supported literal settings.")
        # The bridge does not yet resolve a quality-specific width stack.
        # Don't bind the stock shell aliases over an explicit quality override.
        quality_has_width_override = not quality["values"].keys().isdisjoint(
            (*_SHELL_WIDTH_ALIASES, "machine_nozzle_size")
        )
        sources["quality"] = {"resource": quality_path, "sha256": index[quality_path],
                              "not_mapped": sorted(quality["values"].keys() - _PROCESS.keys())}
    if material_paths is None:
        material_paths = {}
    if not isinstance(material_paths, dict) or any(
            type(tool) is not int or str(tool) not in trains for tool in material_paths):
        raise WorkerError("Invalid Cura native tool material selection.")
    beds = set()
    for tool, material_path in sorted(material_paths.items()):
        if not isinstance(material_path, str) or not material_path.startswith("materials/"):
            raise WorkerError("Select a signed Cura material resource.")
        if not isinstance(meta.get("manufacturer"), str):
            raise WorkerError("Cura printer manufacturer identity is missing.")
        material = inspect_cura_material_settings(
            _read_signed(resources, index, material_path, 512 * 1024),
            manufacturer=meta["manufacturer"], product=machine["name"],
        )
        train = trains[str(tool)]
        train_definitions = _lineage(resources, index, train, train=True)
        native = preview_literal_settings(train, train_definitions, {"material_diameter"}).settings
        physical_diameter = native.get("material_diameter")
        if physical_diameter is None:
            physical_diameter = preview_literal_settings(
                machine_id, definitions, {"material_diameter"},
            ).settings.get("material_diameter")
        values = {**material.generic_values, **material.machine_values}
        diameter = values.get("material_diameter")
        if (physical_diameter is None or diameter is None
                or not math.isclose(physical_diameter, diameter, rel_tol=0, abs_tol=0.05)):
            raise CuraFilamentDiameterError("Cura material diameter does not match the verified printer.")
        print_temp = _profile_number(values.get("material_print_temperature"), 100, 350)
        tools[tool] = {
            **_hotend_targets(definitions, train_definitions, print_temp),
            **({} if quality_has_width_override else _native_shell_widths(definitions, train_definitions)),
        }
        if tool_standby is not None:
            target = tool_standby[tool]
            if not _independent_nozzle_heaters(definitions, train_definitions) or (
                    target is not None and target > print_temp):
                raise CuraStandbyProfileError("Cura standby cannot exceed this tool's signed print temperature or use a shared heater.")
            if target is not None:
                tools[tool]["material_standby_temperature"] = target
        if "material_bed_temperature" in values:
            beds.add(_profile_number(values["material_bed_temperature"], 0, 150))
        sources["materials"][tool] = {"resource": material_path, "sha256": index[material_path],
                                       "exact_machine_match": material.exact_machine_match,
                                       "diameter_mm": physical_diameter,
                                       "density_g_cm3": material.generic_values.get("material_density")}
    if variant_path is not None or variant_quality_path is not None:
        global_settings, nozzle_settings, nozzle_source = _bind_nozzle_witness(
            resources, index, version, machine_id, trains, definitions, quality_path, quality,
            material_paths, variant_path, variant_quality_path,
            source_receipt=source_receipt, catalogue_options=catalogue_options, tree_supports=tree_supports, raft_adhesion=raft_adhesion,
            buildplate_supports=buildplate_supports, ironing_type=ironing_type, seam_position=seam_position,
            sparse_infill_pattern=sparse_infill_pattern,
            top_surface_pattern=top_surface_pattern, bottom_surface_pattern=bottom_surface_pattern,
            plate_process=plate_process, adhesion_mode=adhesion_mode, spiral_vase=spiral_vase,
        )
        tools[0].update(nozzle_settings)
        sources["nozzle"] = nozzle_source
        resolved_quality = ({"top_bottom_thickness", "wall_thickness"} if nozzle_source.get("plain_only") else
                            ({"support_interface_height", "top_bottom_thickness"} if spiral_vase else {"support_interface_height"}))
        sources["quality"]["not_mapped"] = sorted(set(sources["quality"]["not_mapped"]) - resolved_quality)
        settings.update(global_settings)
    if len(beds) > 1:
        raise WorkerError("Selected Cura materials disagree on the one shared bed temperature.")
    if beds:
        settings["material_bed_temperature"] = beds.pop()
        first_bed = _effective_properties(definitions, {}, ("material_bed_temperature_layer_0",))
        source_value = first_bed.get("material_bed_temperature_layer_0")
        if source_value == "resolveOrValue('material_bed_temperature')":
            resolved = settings["material_bed_temperature"]
        else:
            resolved = _literal(source_value, "float")
        settings["material_bed_temperature_layer_0"] = _profile_number(resolved, 0, 150)
    return CuraProfileBinding(settings, tools, sources)


def bind_signed_cura_profiles(runtime, version, machine_id, extruder_count, *,
                              quality_path=None, material_paths=None, preserve_placement=False,
                              variant_path=None, variant_quality_path=None,
                              source_receipt=None, _catalogue_options=None, _tree_supports=False, _raft_adhesion=False,
                              _buildplate_supports=False, _ironing_type=None, _seam_position=None, _sparse_infill_pattern=None,
                              _top_surface_pattern=None, _bottom_surface_pattern=None, _plate_process=None, _adhesion_mode=None, _spiral_vase=False, _tool_standby=None):
    """Resolve the selected official assets, never fetch or accept preset bytes."""
    try:
        return _bind(runtime, version, machine_id, extruder_count, quality_path, material_paths,
                     preserve_placement, variant_path, variant_quality_path, source_receipt, _catalogue_options, _tree_supports, _raft_adhesion,
                     _buildplate_supports, _ironing_type, _seam_position, _sparse_infill_pattern,
                     _top_surface_pattern, _bottom_surface_pattern, _plate_process, _adhesion_mode, _spiral_vase, _tool_standby)
    except (CuraDefinitionError, OSError) as exc:
        raise WorkerError("Selected Cura profile cannot be resolved from the signed release.") from exc
