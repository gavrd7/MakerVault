"""Read-only Cura material setting suggestions from a verified fdm_material XML.

The UltiMaker fdm_materials package has generic properties and optional
machine-/hotend-specific values. These are *not* universal printer presets.
All content must originate from a version-matched, hash-checked bundle.
No auto-binding to a printer or execution is authorised here.
"""
from dataclasses import dataclass
import math
import re

from defusedxml import ElementTree as ET
from defusedxml.common import DefusedXmlException

from .slicer_cura_definitions import CuraDefinitionError

_M = "{http://www.ultimaker.com/material}"
_MAX_BYTES = 512 * 1024
_NUM = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")
_MAPPING = {
    "print temperature": "material_print_temperature",
    "heated bed temperature": "material_bed_temperature",
    "standby temperature": "material_standby_temperature",
    "print cooling": "cool_fan_speed",
}
_PROPERTY_MAPPING = {
    "diameter": "material_diameter",
    "density": "material_density",
}


@dataclass(frozen=True)
class CuraMaterialCandidate:
    identity: str
    generic_values: dict
    machine_values: dict
    exact_machine_match: bool
    status: str = "preview_only"
    exact_hotend_match: bool = False


def _numeric(raw):
    if not isinstance(raw, str) or len(raw) > 128 or not _NUM.fullmatch(raw.strip()):
        raise CuraDefinitionError("Cura material contains non-literal setting.")
    value = float(raw.strip())
    if not math.isfinite(value) or abs(value) > 100000:
        raise CuraDefinitionError("Invalid Cura material numeric setting.")
    return value


def _unique_child(parent, name):
    children = parent.findall(_M + name)
    if len(children) > 1:
        raise CuraDefinitionError("Ambiguous Cura material " + name + ".")
    return children[0] if children else None


def _mapped_settings(parent):
    result = {}
    if parent is None:
        return result
    for setting in parent.findall(_M + "setting"):
        name = setting.get("key")
        if name not in _MAPPING:
            continue
        if name in result:
            raise CuraDefinitionError("Duplicate Cura material setting.")
        result[name] = _numeric(setting.text)
    return {_MAPPING[key]: value for key, value in result.items()}


def inspect_cura_material_settings(raw, *, manufacturer=None, product=None,
                                   hotend=None):
    """Produce inert material suggestions, not an approved filament profile.

    Machine-specific overrides are only exposed when BOTH manufacturer and
    product match the explicit upstream machine_identifier exactly.
    No fuzzy model aliases, colour guesses or fallback to other vendors.
    """
    if not isinstance(raw, bytes) or not 0 < len(raw) <= _MAX_BYTES:
        raise CuraDefinitionError("Invalid Cura material profile bytes.")
    if any(value is not None and (
        not isinstance(value, str) or not 0 < len(value) <= 200
    ) for value in (manufacturer, product, hotend)):
        raise CuraDefinitionError("Invalid Cura material compatibility selector.")
    if (manufacturer is None) != (product is None) or (hotend is not None and manufacturer is None):
        raise CuraDefinitionError("Cura material machine identity must be complete.")
    try:
        root = ET.fromstring(raw)
    except (ET.ParseError, DefusedXmlException):
        raise CuraDefinitionError("Invalid Cura material XML.") from None
    if root.tag != _M + "fdmmaterial":
        raise CuraDefinitionError("Unsupported Cura material namespace.")
    metadata = _unique_child(root, "metadata")
    if metadata is None:
        raise CuraDefinitionError("Cura material metadata is missing.")
    guid_node = _unique_child(metadata, "GUID")
    guid = ((guid_node.text if guid_node is not None else None) or "").strip()
    if not 0 < len(guid) <= 120:
        raise CuraDefinitionError("Cura material identity is missing.")
    props = _unique_child(root, "properties")
    generic = {}
    if props is not None:
        for key, setting in _PROPERTY_MAPPING.items():
            node = _unique_child(props, key)
            if node is not None:
                generic[setting] = _numeric(node.text)
    settings = _unique_child(root, "settings")
    if settings is None:
        raise CuraDefinitionError("Cura material settings are missing.")
    generic.update(_mapped_settings(settings))
    matched = []
    if manufacturer is not None:
        for machine in settings.findall(_M + "machine"):
            if any(identifier.get("manufacturer") == manufacturer
                   and identifier.get("product") == product
                   for identifier in machine.findall(_M + "machine_identifier")):
                matched.append(machine)
        if len(matched) > 1:
            raise CuraDefinitionError("Ambiguous Cura material machine overrides.")
    machine_values = {}
    hotends = []
    if matched:
        machine = matched[0]
        machine_values.update(_mapped_settings(machine))
        if hotend is not None:
            hotends = [item for item in machine.findall(_M + "hotend")
                       if item.get("id") == hotend]
            if len(hotends) > 1:
                raise CuraDefinitionError("Ambiguous Cura material hotend overrides.")
            if hotends:
                machine_values.update(_mapped_settings(hotends[0]))
    return CuraMaterialCandidate(
        identity=guid, generic_values=generic,
        machine_values=machine_values,
        exact_machine_match=bool(matched), exact_hotend_match=bool(hotends),
    )
