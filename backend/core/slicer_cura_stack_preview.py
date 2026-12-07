"""Assemble explicit per-tool candidate layers without claiming native precedence.

All files must come from the same verified resource bundle. Layer values are
kept separate until Uranium's container precedence and expressions qualify.
"""
from .slicer_cura_definitions import CuraDefinitionError, resolve_machine_definition
from .slicer_cura_material_settings import inspect_cura_material_settings
from .slicer_cura_settings_preview import preview_literal_settings, _literal
from .slicer_cura_resources import parse_instance


def preview_tool_stacks(files, machine, extruders, definitions, keys, quality,
                        selections):
    """Return per-tool layers with explicit material and hotend identities."""
    if not isinstance(selections, dict):
        raise CuraDefinitionError("Invalid Cura tool selections.")
    indices = {index for index, _ in extruders}
    if any(type(index) is not int or index not in indices for index in selections):
        raise CuraDefinitionError("Unknown Cura native tool selection.")
    machine_preview = preview_literal_settings(
        machine.definition_id, definitions, keys, quality=quality,
    )
    # Keep machine and extruder namespaces separate: a same-named machine
    # definition must never replace an actual extruder definition.
    train_definitions = {
        path[len("extruders/"):-len(".def.json")]: raw
        for path, raw in files.items() if path.startswith("extruders/")
    }
    if "fdmextruder" not in train_definitions and "fdmextruder" in definitions:
        train_definitions["fdmextruder"] = definitions["fdmextruder"]
    # Preserve the original source selections for the native container loader.
    machine_metadata = resolve_machine_definition(machine.definition_id, definitions).get("metadata", {})
    result = []
    for index, train in extruders:
        selection = selections.get(index, {})
        if not isinstance(selection, dict) or set(selection) - {"material_path", "hotend", "variant_path", "quality_path"}:
            raise CuraDefinitionError("Invalid Cura tool material selection.")
        path = selection.get("material_path")
        hotend = selection.get("hotend")
        material = None
        if path is not None:
            if (not isinstance(path, str) or not path.startswith("materials/")
                    or not path.endswith(".xml.fdm_material") or path not in files):
                raise CuraDefinitionError("Selected Cura tool material is unavailable.")
            candidate = inspect_cura_material_settings(
                files[path], manufacturer=machine.manufacturer,
                product=machine.name, hotend=hotend,
            )
            material = {
                "path": path, "identity": candidate.identity,
                "generic_values": candidate.generic_values,
                "machine_values": candidate.machine_values,
                "exact_machine_match": candidate.exact_machine_match,
                "exact_hotend_match": candidate.exact_hotend_match,
            }
        elif hotend is not None:
            raise CuraDefinitionError("Cura hotend requires a material selection.")
        variant_path = selection.get("variant_path")
        variant = None
        if variant_path is not None:
            if (not isinstance(variant_path, str)
                    or not variant_path.startswith("variants/")
                    or not variant_path.endswith(".inst.cfg")
                    or variant_path not in files):
                raise CuraDefinitionError("Selected Cura nozzle variant is unavailable.")
            profile = parse_instance(files[variant_path])
            allowed = {machine.definition_id, train}
            family = machine_metadata.get("variant_definition")
            if isinstance(family, str) and family in definitions:
                # Only an explicitly declared, locally verified family is eligible.
                allowed.add(family)
            if (profile["type"] != "variant"
                    or profile["definition"] not in allowed):
                raise CuraDefinitionError("Cura nozzle variant does not match the selected tool.")
            diameter = None
            if "machine_nozzle_size" in profile["values"]:
                diameter = _literal(profile["values"]["machine_nozzle_size"], "float")
                if not 0 < diameter <= 10:
                    raise CuraDefinitionError("Invalid Cura nozzle diameter.")
            variant = {"path": variant_path, "name": profile["name"],
                       "nozzle_diameter": diameter,
                       "raw_values": dict(profile["values"])}
        tool_quality_path = selection.get("quality_path")
        tool_quality = None
        if tool_quality_path is not None:
            if (not isinstance(tool_quality_path, str)
                    or not tool_quality_path.startswith("quality/")
                    or not tool_quality_path.endswith(".inst.cfg")
                    or tool_quality_path not in files):
                raise CuraDefinitionError("Selected Cura tool quality is unavailable.")
            profile = parse_instance(files[tool_quality_path])
            allowed = {machine.definition_id, train}
            family = machine_metadata.get("quality_definition")
            if isinstance(family, str) and family in definitions:
                allowed.add(family)
            if profile["type"] != "quality" or profile["definition"] not in allowed:
                raise CuraDefinitionError("Cura tool quality does not match the selected printer.")
            if quality is not None:
                global_type = quality.get("metadata", {}).get("quality_type")
                tool_type = profile["metadata"].get("quality_type")
                if global_type and tool_type and global_type != tool_type:
                    raise CuraDefinitionError("Cura tool and global quality types differ.")
            tool_quality = {"path": tool_quality_path, "name": profile["name"],
                            "raw_values": dict(profile["values"])}
        train_preview = preview_literal_settings(train, train_definitions, keys)
        result.append({
            "tool": index, "extruder_definition": train,
            "source_selection": {
                "material_path": path, "hotend": hotend,
                "variant_path": variant_path, "quality_path": tool_quality_path,
            },
            "machine_quality_values": dict(machine_preview.settings),
            "machine_quality_unresolved": machine_preview.unresolved,
            "extruder_values": dict(train_preview.settings),
            "extruder_unresolved": train_preview.unresolved,
            "material": material,
            "variant": variant,
            "tool_quality": tool_quality,
            "status": "preview_only",
        })
    return tuple(result)
