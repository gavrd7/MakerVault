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


# Witness cohorts identify the tested machine and material/process stack.
# For these cohorts the exact variant/tool-quality pairs are joined using
# signed metadata, not constructed from a manufacturer name or a diameter.
_PLAIN_NOZZLE_WITNESSES = {
    ("5.14.0", "artillery_sidewinder_x1", "quality/artillery/artillery_global_standard.inst.cfg"): (.4, .6),
    ("5.14.0", "sovol_sv06", "quality/sovol/sovol_planetary_global_standard.inst.cfg"): (.4, .6),
}
_GENERIC_PLA_175 = "materials/generic_pla_175.xml.fdm_material"


def _plain_nozzle_diameters(version, machine, quality_path, material_path):
    return _PLAIN_NOZZLE_WITNESSES.get((version, machine, quality_path), ()) if material_path == _GENERIC_PLA_175 else ()


def qualified_cura_nozzle_selectors(version, machine, quality_path, material_path, *, runtime=None):
    """Enumerate only recipes with measured native evidence; caller must still bind signed bytes."""
    if runtime is not None and _plain_nozzle_diameters(version, machine, quality_path, material_path):
        resources = Path(runtime) / "resources"
        index = read_cura_resource_manifest(runtime, version)
        return _plain_nozzle_selectors(resources, index, version, machine, quality_path, material_path)
    return tuple(
        (variant, tool_quality)
        for (release, printer, _), (variant, quality, tool_quality, material) in _NOZZLE_WITNESS.items()
        if (release, printer, quality, material) == (version, machine, quality_path, material_path)
    )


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


def _effective_properties(machine_defs, train_defs, wanted):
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


def _nozzle_surface_settings(definitions, train, quality, diameter):
    derived = _effective_properties(
        definitions, train, (*_NOZZLE_SURFACE_ALIASES, "infill_sparse_density"),
    )
    density = _profile_number(_literal(derived.pop("infill_sparse_density", None), "float"), 0, 100)
    if (derived != _NOZZLE_SURFACE_ALIASES or
            not quality["values"].keys().isdisjoint((*derived, "infill_sparse_density"))):
        raise WorkerError("The selected Cura nozzle needs unqualified skin or infill expressions.")
    height = _profile_number(_literal(quality["values"].get("layer_height"), "float"), .04, .8)
    pattern = "lines" if density > 50 else "cubic"
    spacing = 0 if density == 0 else diameter * 100 / density * (1 if pattern == "lines" else 3)
    return {
        "skin_line_width": diameter, "infill_line_width": diameter,
        "infill_sparse_thickness": height, "infill_pattern": pattern,
        "infill_sparse_density": density, "infill_line_distance": spacing,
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


def _nozzle_adhesion_settings(definitions, train, quality, diameter):
    derived = _effective_properties(definitions, train, _NOZZLE_ADHESION_GRAPH)
    if derived != _NOZZLE_ADHESION_GRAPH or not quality["values"].keys().isdisjoint(derived):
        raise WorkerError("The selected Cura nozzle needs unqualified skirt or brim settings.")
    factor = derived["initial_layer_line_width_factor"]
    return {
        "skirt_brim_line_width": diameter,
        "initial_layer_line_width_factor": factor,
        "skirt_line_count": derived["skirt_line_count"],
        "skirt_height": 3 if derived["skirt_gap"] > 0 else 1,
        "brim_location": derived["brim_location"],
        "skirt_gap": derived["skirt_gap"],
        "skirt_brim_minimal_length": derived["skirt_brim_minimal_length"],
        "brim_width": derived["brim_width"],
        "brim_gap": derived["brim_gap"],
        "brim_line_count": math.ceil(derived["brim_width"] / (diameter * factor / 100)),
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


def _nozzle_support_settings(definitions, train, quality, diameter):
    derived = _effective_properties(definitions, train, _NOZZLE_SUPPORT_GRAPH)
    values = quality["values"]
    key = "support_interface_height"
    if (derived != _NOZZLE_SUPPORT_GRAPH or values.get(key) != "=layer_height*4"
            or not values.keys().isdisjoint(derived.keys() - {key})):
        raise WorkerError("The selected Cura nozzle needs unqualified normal support settings.")
    layer = _profile_number(_literal(values.get("layer_height"), "float"), .04, .8)
    distance = layer if layer >= .16 else layer * 2
    result = {
        "support_structure": "normal",
        "support_type": "everywhere",
        "support_line_width": diameter,
        "support_infill_rate": 20,
        "support_pattern": "zigzag",
        "support_line_distance": 5 * diameter,
        "support_initial_layer_line_distance": 5 * diameter,
        "support_infill_sparse_thickness": layer,
        "support_angle": math.floor(math.degrees(math.atan(diameter / (2 * layer)))),
        "support_top_distance": distance,
        "support_bottom_distance": distance,
        "support_xy_distance": 2 * diameter,
        "support_xy_distance_overhang": diameter,
        "support_offset": diameter + .4,
        "support_wall_count": 0,
        "support_brim_enable": True,
        "support_brim_line_count": round(derived["support_brim_width"] / diameter),
    }
    for side in ("roof", "bottom"):
        result.update({
            f"support_{side}_enable": True,
            f"support_{side}_height": 4 * layer,
            f"support_{side}_pattern": "grid",
            f"support_{side}_line_width": diameter,
            f"support_{side}_line_distance": 200 * diameter / derived["support_interface_density"],
        })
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


def _plain_nozzle_selectors(resources, index, version, machine, quality_path, material_path):
    diameters = _plain_nozzle_diameters(version, machine, quality_path, material_path)
    if not diameters:
        return ()
    quality = parse_instance(_read_signed(resources, index, quality_path, 256 * 1024))
    # The signed Cura distribution groups quality and variant definitions
    # for these families in corresponding resource directories. Use that
    # boundary to bound IO, then require exact content relationships.
    namespace = quality_path.split("/")[1]
    prefixes = f"variants/{namespace}/", f"quality/{namespace}/"
    variants, tool_qualities = {}, {}
    paths = sorted(path for path in index if path.startswith(prefixes) and path.endswith(".inst.cfg"))
    if len(paths) > 1500:
        raise WorkerError("The Cura nozzle catalogue exceeds its resource budget.")
    for path in paths:
        item = parse_instance(_read_signed(resources, index, path, 256 * 1024))
        meta = item["metadata"]
        if (path.startswith(prefixes[0]) and item["type"] == "variant" and item["definition"] == machine
                and meta.get("hardware_type") == "nozzle" and set(item["values"]) == {"machine_nozzle_size"}):
            diameter = _profile_number(_literal(item["values"]["machine_nozzle_size"], "float"), .1, 2)
            if diameter in diameters:
                variants.setdefault(item["name"], []).append((path, diameter))
        elif (path.startswith(prefixes[1]) and item["type"] == "quality" and item["definition"] == quality["definition"]
              and meta.get("quality_type") == quality["metadata"].get("quality_type")
              and meta.get("material") == "generic_pla" and meta.get("variant") and not item["values"]):
            tool_qualities.setdefault(meta["variant"], []).append(path)
    pairs, used = [], set()
    for name, choices in variants.items():
        quals = tool_qualities.get(name, [])
        if len(choices) == len(quals) == 1:
            variant, diameter = choices[0]
            if diameter in used:
                raise WorkerError("Ambiguous Cura tool profiles for the same nozzle diameter.")
            used.add(diameter)
            pairs.append((variant, quals[0]))
    return tuple(pairs)


def _plain_nozzle_settings(definitions, train, quality, diameter):
    values = quality["values"]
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


def _bind_nozzle_witness(resources, index, version, machine_id, trains, definitions,
                         quality_path, quality, material_paths, variant_path, variant_quality_path):
    expected = _NOZZLE_WITNESS.get((version, machine_id, variant_path)) if isinstance(variant_path, str) else None
    selected = (variant_path, quality_path, variant_quality_path,
                material_paths.get(0) if isinstance(material_paths, dict) else None)
    material = selected[-1]
    plain = _plain_nozzle_diameters(version, machine_id, quality_path, material)
    if (set(trains) != {"0"} or (selected != expected and
            (not plain or (variant_path, variant_quality_path) not in
             _plain_nozzle_selectors(resources, index, version, machine_id, quality_path, material)))):
        raise WorkerError("This Cura nozzle, material and process combination is not qualified.")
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
        settings, nozzle = _plain_nozzle_settings(definitions, train, quality, diameter)
        return settings, nozzle, {**provenance, "plain_only": True}
    expressions = _effective_properties(definitions, train, _SHELL_WIDTH_ALIASES)
    if (expressions != _SHELL_WIDTH_ALIASES
            or not quality["values"].keys().isdisjoint((*_SHELL_WIDTH_ALIASES, "machine_nozzle_size"))):
        raise WorkerError("The selected Cura nozzle needs unqualified shell width expressions.")
    return (
        {"adhesion_type": "skirt"},
        {"machine_nozzle_size": diameter, **dict.fromkeys(_SHELL_WIDTH_LEAVES, diameter),
         **_nozzle_surface_settings(definitions, train, quality, diameter),
         **_nozzle_adhesion_settings(definitions, train, quality, diameter),
         **_nozzle_support_settings(definitions, train, quality, diameter)},
        provenance,
    )


def _bind(runtime, version, machine_id, extruder_count, quality_path, material_paths,
          preserve_placement, variant_path, variant_quality_path):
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
            raise WorkerError("Cura material diameter does not match the verified printer.")
        print_temp = _profile_number(values.get("material_print_temperature"), 100, 350)
        tools[tool] = {
            **_hotend_targets(definitions, train_definitions, print_temp),
            **({} if quality_has_width_override else _native_shell_widths(definitions, train_definitions)),
        }
        if "material_bed_temperature" in values:
            beds.add(_profile_number(values["material_bed_temperature"], 0, 150))
        sources["materials"][tool] = {"resource": material_path, "sha256": index[material_path],
                                       "exact_machine_match": material.exact_machine_match}
    if variant_path is not None or variant_quality_path is not None:
        global_settings, nozzle_settings, nozzle_source = _bind_nozzle_witness(
            resources, index, version, machine_id, trains, definitions, quality_path, quality,
            material_paths, variant_path, variant_quality_path,
        )
        tools[0].update(nozzle_settings)
        sources["nozzle"] = nozzle_source
        resolved_quality = ({"top_bottom_thickness", "wall_thickness"} if nozzle_source.get("plain_only") else
                            {"support_interface_height"})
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
                              variant_path=None, variant_quality_path=None):
    """Resolve the selected official assets, never fetch or accept preset bytes."""
    try:
        return _bind(runtime, version, machine_id, extruder_count, quality_path, material_paths,
                     preserve_placement, variant_path, variant_quality_path)
    except (CuraDefinitionError, OSError) as exc:
        raise WorkerError("Selected Cura profile cannot be resolved from the signed release.") from exc
