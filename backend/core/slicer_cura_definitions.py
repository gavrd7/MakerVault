"""Strict, non-executable inspection of UltiMaker Cura machine definitions.

Cura definitions are not Orca machine presets. This module deliberately does
not evaluate Cura expressions, execute scripts, fetch URLs, or approve printers.
It is an early foundation for a version-pinned, isolated CuraEngine adapter.
"""
import json
import re

MAX_DEFINITION_BYTES = 1024 * 1024
MAX_INHERITANCE_DEPTH = 12
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$")
_SAFE_ART = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_. +()\-]{0,119}$")


class CuraDefinitionError(ValueError):
    """An unsupported or malformed Cura machine definition."""


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise CuraDefinitionError("Duplicate Cura definition property.")
        result[key] = value
    return result


def _reject_nonfinite_constant(_value):
    raise CuraDefinitionError("Non-finite Cura definition values are forbidden.")


def parse_machine_definition(raw):
    """Parse a bounded Cura .def.json document without evaluating formulas."""
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    if not isinstance(raw, bytes) or not raw or len(raw) > MAX_DEFINITION_BYTES or b"\x00" in raw:
        raise CuraDefinitionError("Invalid or oversized Cura definition.")
    try:
        value = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique_object,
                           parse_constant=_reject_nonfinite_constant)
    except (UnicodeDecodeError, ValueError) as exc:
        raise CuraDefinitionError("Invalid Cura definition JSON.") from exc
    if not isinstance(value, dict) or value.get("version") != 2:
        raise CuraDefinitionError("Unsupported Cura definition format.")
    if not isinstance(value.get("name"), str) or not 0 < len(value["name"]) <= 200:
        raise CuraDefinitionError("Invalid Cura machine name.")
    parent = value.get("inherits")
    if parent is not None and (not isinstance(parent, str) or not _SAFE_ID.fullmatch(parent)):
        raise CuraDefinitionError("Unsafe Cura parent definition.")
    metadata = value.get("metadata", {})
    if not isinstance(metadata, dict):
        raise CuraDefinitionError("Invalid Cura machine metadata.")
    # Never treat upstream metadata as URLs or as executable templates.
    return value


def resolve_machine_definition(definition_id, definitions):
    """Resolve checked, local, same-release definitions by identifier.

    The supplied mapping must come from one trusted, immutable Cura resource
    bundle. No filesystem paths or remote URLs are resolved here.
    This is a metadata resolver, not Cura's expression/setting-stack engine.
    """
    if not isinstance(definition_id, str) or not _SAFE_ID.fullmatch(definition_id):
        raise CuraDefinitionError("Unsafe Cura machine definition identifier.")
    if not isinstance(definitions, dict):
        raise CuraDefinitionError("Invalid Cura definition catalogue.")
    lineage = []
    seen = set()
    current = definition_id
    while current:
        if current in seen or len(lineage) >= MAX_INHERITANCE_DEPTH:
            raise CuraDefinitionError("Cura definition inheritance cycle or depth exceeded.")
        seen.add(current)
        raw = definitions.get(current)
        if raw is None:
            raise CuraDefinitionError("Missing Cura parent definition: " + current)
        item = parse_machine_definition(raw)
        lineage.append(item)
        current = item.get("inherits")
    merged = {}
    for item in reversed(lineage):
        # Cura settings/overrides have their own resolution semantics. Preserve
        # raw nested data; only inherit display metadata for catalogue previews.
        for key in ("name", "metadata"):
            if key == "metadata":
                merged[key] = {**merged.get(key, {}), **item.get(key, {})}
            elif key in item:
                merged[key] = item[key]
    return merged


def machine_artwork_names(resolved):
    """Return validated local resource basenames, never URLs or paths.

    Fetching and rendering will be implemented through MakerVault's shared
    version-aware, provenance-checked bed-artwork pipeline.
    """
    metadata = resolved.get("metadata", {})
    if not isinstance(metadata, dict):
        raise CuraDefinitionError("Invalid Cura machine metadata.")
    result = {}
    for key in ("platform", "platform_texture"):
        candidate = metadata.get(key)
        if candidate is None:
            continue
        if (not isinstance(candidate, str) or len(candidate) > 120
                or "/" in candidate or "\\" in candidate or ".." in candidate
                or not _SAFE_ART.fullmatch(candidate)):
            raise CuraDefinitionError("Unsafe Cura artwork resource name.")
        if key == "platform" and not candidate.lower().endswith((".stl", ".obj", ".3mf")):
            raise CuraDefinitionError("Unsupported Cura platform geometry extension.")
        if key == "platform_texture" and not candidate.lower().endswith((".png", ".jpg", ".jpeg")):
            raise CuraDefinitionError("Unsupported Cura platform texture extension.")
        result[key] = candidate
    return result
