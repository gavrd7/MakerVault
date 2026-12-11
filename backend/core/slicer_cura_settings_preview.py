"""Candidate-only Cura literal settings extraction without expression execution.

Uranium evaluates dynamic setting expressions and relations. This deliberately
supports only safe literal booleans/numbers from reviewed definitions and
quality instances, and reports all formula values as unresolved. It must not
be used as a replacement for Cura's complete settings-stack evaluator.
"""
from dataclasses import dataclass
import math
import re

from .slicer_cura_definitions import (
    CuraDefinitionError, MAX_INHERITANCE_DEPTH, parse_machine_definition,
)

_KEY = re.compile(r"^[a-z][a-z0-9_]{0,119}$")
_NUMBER = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?$")
_INT = re.compile(r"^[+-]?\d+$")
_MAX_NODES = 20000
_MAX_NUMERIC_TOKEN = 128


@dataclass(frozen=True)
class CuraLiteralSettingsPreview:
    settings: dict
    unresolved: tuple
    machine: str
    quality: str | None


def _literal(value, kind):
    """Do not execute strings: accept only an exact scalar token."""
    if kind == "bool":
        if type(value) is bool:
            return value
        if isinstance(value, str) and len(value) <= _MAX_NUMERIC_TOKEN and value.strip().lower() in ("true", "false"):
            return value.strip().lower() == "true"
    elif kind == "int":
        if type(value) is int and value.bit_length() <= 426:
            return value
        if isinstance(value, str) and len(value) <= _MAX_NUMERIC_TOKEN and _INT.fullmatch(value.strip()):
            return int(value.strip())
    elif kind == "float":
        if type(value) in (int, float):
            try:
                parsed = float(value)
            except OverflowError:
                raise CuraDefinitionError("Cura numeric literal is out of range.") from None
            if math.isfinite(parsed):
                return parsed
        if isinstance(value, str) and len(value) <= _MAX_NUMERIC_TOKEN and _NUMBER.fullmatch(value.strip()):
            parsed = float(value.strip())
            if math.isfinite(parsed):
                return parsed
    raise CuraDefinitionError("Cura setting requires native expression resolution.")


def _flatten_settings(root):
    if not isinstance(root, dict):
        raise CuraDefinitionError("Malformed Cura setting definition tree.")
    found = {}
    nodes = 0

    def visit(settings, depth=0):
        nonlocal nodes
        if depth > 12:
            raise CuraDefinitionError("Cura setting definition depth exceeded.")
        for key, item in settings.items():
            nodes += 1
            if nodes > _MAX_NODES or not isinstance(key, str):
                raise CuraDefinitionError("Cura setting definition complexity exceeded.")
            if not isinstance(item, dict):
                raise CuraDefinitionError("Invalid Cura setting definition.")
            if _KEY.fullmatch(key):
                if key in found:
                    raise CuraDefinitionError("Duplicate Cura setting identifier.")
                found[key] = item
            children = item.get("children")
            if children is not None:
                if not isinstance(children, dict):
                    raise CuraDefinitionError("Invalid nested Cura settings.")
                visit(children, depth + 1)
    visit(root)
    return found


def preview_literal_settings(definition_id, definitions, keys, *, quality=None):
    """Extract selected non-script scalars from one trusted Cura release.

    The caller supplies definition bytes and optionally a parsed, explicitly
    printer-matched quality instance from the SAME reviewed release.
    Only annotated scalar types are admitted. Dynamic formulas, missing values
    and unknown keys appear in unresolved rather than being guessed.
    """
    if not isinstance(keys, (set, frozenset, tuple, list)) or len(keys) > 128:
        raise CuraDefinitionError("Invalid requested Cura setting keys.")
    if any(not isinstance(k, str) or not _KEY.fullmatch(k) for k in keys):
        raise CuraDefinitionError("Invalid Cura setting identifier.")
    if not isinstance(definitions, dict):
        raise CuraDefinitionError("Invalid Cura definition map.")
    from .slicer_cura_definitions import _SAFE_ID
    if not isinstance(definition_id, str) or not _SAFE_ID.fullmatch(definition_id):
        raise CuraDefinitionError("Invalid Cura machine identifier.")
    lineage = []
    visited = set()
    current = definition_id
    while current:
        if current in visited or len(lineage) >= MAX_INHERITANCE_DEPTH:
            raise CuraDefinitionError("Cura settings inheritance is circular or too deep.")
        visited.add(current)
        if current not in definitions:
            raise CuraDefinitionError("Missing Cura settings parent.")
        definition = parse_machine_definition(definitions[current])
        lineage.append(definition)
        current = definition.get("inherits")
    wanted = set(keys)
    metadata = {}
    merged_overrides = {}
    # Uranium DefinitionContainer._mergeDicts recursively merges inherited
    # settings and override dictionaries, then _preprocessParsedJson applies
    # the merged override properties to the merged settings tree. In particular
    # a child default_value does not remove an inherited dynamic value.
    for definition in reversed(lineage):
        for key, item in _flatten_settings(definition.get("settings", {})).items():
            if key in wanted:
                metadata.setdefault(key, {}).update(
                    {prop: item[prop] for prop in ("type", "value", "default_value")
                     if prop in item}
                )
        overrides = definition.get("overrides", {})
        if not isinstance(overrides, dict):
            raise CuraDefinitionError("Invalid Cura setting overrides.")
        for key, item in overrides.items():
            if key not in wanted:
                continue
            if not isinstance(item, dict):
                raise CuraDefinitionError("Invalid Cura setting override.")
            merged_overrides.setdefault(key, {}).update(
                {prop: item[prop] for prop in ("type", "value", "default_value")
                 if prop in item}
            )
    values = {}
    for key, item in metadata.items():
        item.update(merged_overrides.get(key, {}))
        if "value" in item:
            values[key] = item["value"]
        elif "default_value" in item:
            values[key] = item["default_value"]
    label = None
    if quality is not None:
        # Cura uses inherited quality families for some printers. Only a
        # trusted metadata.quality_definition in our verified ancestry can
        # authorise a parent quality selection.
        from .slicer_cura_definitions import resolve_machine_definition
        declared = resolve_machine_definition(
            definition_id, definitions,
        ).get("metadata", {}).get("quality_definition")
        allowed = {definition_id}
        if declared is not None:
            if not isinstance(declared, str) or declared not in visited:
                raise CuraDefinitionError("Unsafe Cura quality family declaration.")
            allowed.add(declared)
        if (not isinstance(quality, dict)
                or quality.get("definition") not in allowed
                or quality.get("type") != "quality"
                or not isinstance(quality.get("values"), dict)):
            raise CuraDefinitionError("Cura quality does not match the selected printer.")
        label = quality.get("name") if isinstance(quality.get("name"), str) else ""
        for key, raw in quality["values"].items():
            if key in wanted:
                values[key] = raw
    resolved = {}
    unresolved = []
    for key in sorted(wanted):
        item = metadata.get(key)
        if not isinstance(item, dict) or item.get("type") not in ("bool", "int", "float") or key not in values:
            unresolved.append(key)
            continue
        try:
            resolved[key] = _literal(values[key], item["type"])
        except CuraDefinitionError:
            unresolved.append(key)
    return CuraLiteralSettingsPreview(resolved, tuple(unresolved), definition_id, label)
