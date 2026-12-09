"""Read-only Cura resource catalogue inspection for a trusted, pinned bundle.

The caller must supply files from one verified Cura release. No network calls,
plugin loads, filesystem walks or expression evaluation happen in this module.
These are discovery previews, *not* runnable setting stacks or verified profiles.
"""
from configparser import ConfigParser, Error as ConfigError
from dataclasses import dataclass
from defusedxml import ElementTree as ET
import re

from .slicer_cura_preview_contract import CURA_QUALITY_PATH_PATTERN
from .slicer_cura_definitions import (
    CuraDefinitionError, parse_machine_definition,
    resolve_machine_definition, machine_artwork_names,
)

MAX_CATALOGUE_FILES = 20000
MAX_INSTANCE_BYTES = 256 * 1024
MAX_MATERIAL_BYTES = 512 * 1024
_RESOURCE = re.compile(
    r"^((?:definitions|extruders)/[A-Za-z0-9_.-]+\.def\.json|"
    rf"{CURA_QUALITY_PATH_PATTERN}|"
    r"(?:variants|intent|quality_changes|variant_buildplates)/"
    r"(?:[A-Za-z0-9_.-]+/){0,3}[A-Za-z0-9_.-]+\.inst\.cfg|"
    r"materials/(?:[A-Za-z0-9_.-]+/){0,2}[A-Za-z0-9_.-]+\.xml\.fdm_material|"
    r"(?:images|meshes)/[A-Za-z0-9][A-Za-z0-9_. +()\-]{0,119}\."
    r"(?:png|jpg|jpeg|stl|STL|obj|3mf))$"
)
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$")
_MATERIAL_NS = "{http://www.ultimaker.com/material}"


@dataclass(frozen=True)
class CuraMachinePreview:
    definition_id: str
    name: str
    manufacturer: str
    extruder_trains: tuple
    artwork: dict


def validate_resource_path(path):
    if not isinstance(path, str) or len(path) > 240 or not _RESOURCE.fullmatch(path):
        raise CuraDefinitionError("Unapproved Cura resource path.")
    return path


def parse_instance(raw):
    """Parse a Cura instance profile into inert metadata and literal values."""
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    if not isinstance(raw, bytes) or not raw or len(raw) > MAX_INSTANCE_BYTES or b"\x00" in raw:
        raise CuraDefinitionError("Invalid Cura instance profile size/type.")
    try:
        value = raw.decode("utf-8-sig")
        config = ConfigParser(interpolation=None, strict=True)
        config.optionxform = str
        config.read_string(value)
    except (UnicodeDecodeError, ConfigError, ValueError) as exc:
        raise CuraDefinitionError("Invalid Cura instance profile.") from exc
    if not config.has_section("general") or not config.has_section("metadata"):
        raise CuraDefinitionError("Cura instance requires general and metadata.")
    if len(config.sections()) > 20 or sum(len(config.items(s)) for s in config.sections()) > 1000:
        raise CuraDefinitionError("Cura instance is too complex.")
    return {
        "name": config.get("general", "name", fallback=""),
        "type": config.get("metadata", "type", fallback=""),
        "definition": config.get("general", "definition", fallback=config.get("metadata", "definition", fallback="")),
        "values": dict(config.items("values")) if config.has_section("values") else {},
        "metadata": dict(config.items("metadata")),
    }


def parse_material(raw):
    """Extract only harmless display metadata from Cura XML materials."""
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    if not isinstance(raw, bytes) or not raw or len(raw) > MAX_MATERIAL_BYTES or b"\x00" in raw:
        raise CuraDefinitionError("Invalid Cura material size/type.")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise CuraDefinitionError("Invalid Cura material XML.") from exc
    if root.tag != _MATERIAL_NS + "fdmmaterial":
        raise CuraDefinitionError("Unsupported Cura material XML root.")
    metadata = root.find(_MATERIAL_NS + "metadata")
    if metadata is None:
        raise CuraDefinitionError("Cura material metadata is missing.")
    name = metadata.find(_MATERIAL_NS + "name")
    def field(parent, key):
        value = parent.findtext(_MATERIAL_NS + key, default="") if parent is not None else ""
        return value.strip()[:200] if isinstance(value, str) else ""
    return {
        "brand": field(name, "brand"),
        "material": field(name, "material"),
        "color": field(name, "color"),
        "color_code": field(metadata, "color_code"),
        "guid": field(metadata, "GUID"),
    }


def inspect_resource_bundle(files):
    """Index a supplied, verified single-release resource mapping.

    Returns only parsed candidate discovery metadata. Does not download,
    register, approve or invoke any engine or user's printer.
    """
    if not isinstance(files, dict) or len(files) > MAX_CATALOGUE_FILES:
        raise CuraDefinitionError("Cura resource catalogue is invalid or too large.")
    definitions = {}
    extruders = {}
    instances = {}
    materials = {}
    for path, raw in files.items():
        validate_resource_path(path)
        if path.startswith("definitions/"):
            identifier = path[len("definitions/"):-len(".def.json")]
            if not _ID.fullmatch(identifier):
                raise CuraDefinitionError("Invalid Cura definition identity.")
            definitions[identifier] = raw
        elif path.startswith("extruders/"):
            identifier = path[len("extruders/"):-len(".def.json")]
            if not _ID.fullmatch(identifier):
                raise CuraDefinitionError("Invalid Cura extruder definition identity.")
            extruders[identifier] = parse_machine_definition(raw)
        elif path.endswith(".inst.cfg"):
            instances[path] = parse_instance(raw)
        elif path.endswith(".xml.fdm_material"):
            materials[path] = parse_material(raw)
    machines = []
    for identifier, raw in sorted(definitions.items()):
        # Visibility can be inherited from a parent; resolve before filtering.
        # This is still metadata discovery, never an executable settings stack.
        resolved = resolve_machine_definition(identifier, definitions)
        if resolved.get("metadata", {}).get("visible") is not True:
            continue
        metadata = resolved.get("metadata", {})
        trains = metadata.get("machine_extruder_trains", {})
        if not isinstance(trains, dict) or len(trains) > 32:
            raise CuraDefinitionError("Invalid Cura extruder train metadata.")
        if any(not str(k).isdigit() or not isinstance(v, str) or
               not _ID.fullmatch(v) for k, v in trains.items()):
            raise CuraDefinitionError("Unsafe Cura extruder train reference.")
        machines.append(CuraMachinePreview(
            definition_id=identifier,
            name=resolved["name"],
            manufacturer=str(metadata.get("manufacturer", "Unknown"))[:200],
            extruder_trains=tuple(sorted(trains.items(), key=lambda pair: int(pair[0]))),
            artwork=machine_artwork_names(resolved),
        ))
    return {"machines": machines, "extruders": extruders, "instances": instances, "materials": materials}


def matching_machine_instances(catalogue, definition_id, *, kind=None):
    """Return exact-machine instance candidates without cross-printer fallback.

    Cura generic/base quality inheritance needs its own tested compatibility
    resolver. Until then an unmatched profile is never silently substituted.
    """
    if not isinstance(definition_id, str) or not _ID.fullmatch(definition_id):
        raise CuraDefinitionError("Invalid Cura printer selection.")
    if kind is not None and kind not in {"quality", "intent", "variant", "quality_changes"}:
        raise CuraDefinitionError("Invalid Cura instance kind.")
    instances = catalogue.get("instances") if isinstance(catalogue, dict) else None
    if not isinstance(instances, dict):
        raise CuraDefinitionError("Cura instance catalogue is unavailable.")
    result = {}
    for path, profile in instances.items():
        if not isinstance(profile, dict):
            raise CuraDefinitionError("Invalid Cura instance record.")
        if profile.get("definition") != definition_id:
            continue
        if kind is not None and profile.get("type") != kind:
            continue
        result[path] = profile
    return result


def qualified_machine_extruders(catalogue, definition_id):
    """Require a complete, contiguous Cura extruder topology before qualification.

    The browsing catalogue may list machines with missing resources; a printer
    cannot enter execution qualification until each referenced native
    extruder definition exists in the *same* verified source bundle.
    """
    if not isinstance(definition_id, str) or not _ID.fullmatch(definition_id):
        raise CuraDefinitionError("Invalid Cura printer selection.")
    if not isinstance(catalogue, dict):
        raise CuraDefinitionError("Invalid Cura catalogue.")
    machines = catalogue.get("machines")
    extruders = catalogue.get("extruders")
    if not isinstance(machines, list) or not isinstance(extruders, dict):
        raise CuraDefinitionError("Incomplete Cura printer catalogue.")
    matches = [m for m in machines
               if isinstance(m, CuraMachinePreview) and m.definition_id == definition_id]
    if len(matches) != 1:
        raise CuraDefinitionError("Cura printer has no unique official definition.")
    trains = matches[0].extruder_trains
    if not 1 <= len(trains) <= 16:
        raise CuraDefinitionError("Unsupported Cura native extruder count.")
    required = tuple(str(i) for i in range(len(trains)))
    if tuple(key for key, _name in trains) != required:
        raise CuraDefinitionError("Cura extruder indices are not contiguous.")
    for _index, name in trains:
        if name not in extruders:
            raise CuraDefinitionError("Cura printer references a missing extruder definition.")
        if not isinstance(extruders[name], dict):
            raise CuraDefinitionError("Malformed Cura extruder definition.")
    return tuple((int(index), name) for index, name in trains)


def compatible_machine_quality_instances(catalogue, definition_id, definitions):
    """Select only quality instances from the machine's official quality lineage.

    For example, a Cura Ender-3 inherits creality_base and sets
    metadata.quality_definition = creality_base. Generic quality instances
    can therefore be valid without a matching leaf machine identifier.
    This does NOT authorize profiles from unrelated machine families, or
    infer compatibility based on marketing manufacturer names.
    """
    if not isinstance(definition_id, str) or not _ID.fullmatch(definition_id):
        raise CuraDefinitionError("Invalid Cura printer selection.")
    if not isinstance(definitions, dict) or definition_id not in definitions:
        raise CuraDefinitionError("Missing official Cura machine definition.")
    # Resolve ancestry from hash-verified, same-release definition bytes.
    from .slicer_cura_definitions import MAX_INHERITANCE_DEPTH
    ancestors = []
    visited = set()
    current = definition_id
    for _ in range(MAX_INHERITANCE_DEPTH):
        if current in visited:
            raise CuraDefinitionError("Circular Cura quality ancestry.")
        visited.add(current)
        raw = definitions.get(current)
        if raw is None:
            raise CuraDefinitionError("Missing Cura quality parent definition.")
        item = parse_machine_definition(raw)
        ancestors.append(current)
        current = item.get("inherits")
        if current is None:
            break
    else:
        raise CuraDefinitionError("Cura quality ancestry exceeds the depth limit.")
    resolved = resolve_machine_definition(definition_id, definitions)
    declared = resolved.get("metadata", {}).get("quality_definition")
    if declared is not None and (
        not isinstance(declared, str)
        or not _ID.fullmatch(declared)
        or declared not in ancestors
    ):
        raise CuraDefinitionError("Cura quality definition is not in the machine lineage.")
    # Use the explicitly declared quality family if present; otherwise only
    # the leaf's own profiles. Never escalate a leaf-only printer selection to
    # fdmprinter's generic profiles without an upstream quality declaration.
    allowed = {definition_id} if declared is None else {
        definition_id, declared,
    }
    instances = catalogue.get("instances") if isinstance(catalogue, dict) else None
    if not isinstance(instances, dict):
        raise CuraDefinitionError("Cura instance catalogue is unavailable.")
    output = {}
    for path, profile in instances.items():
        if not isinstance(profile, dict):
            raise CuraDefinitionError("Malformed Cura quality instance.")
        if (profile.get("type") == "quality"
                and profile.get("definition") in allowed):
            output[path] = profile
    return output
