"""Version-bound Cura profile discovery from an authenticated staging tree.

The caller must already have authenticated the official AppImage and received
an installer-owned *read-only* copy of its resource bytes. This helper never
fetches from the network, evaluates expressions, registers an engine, or
exposes profiles through a public Django endpoint.
"""
from dataclasses import dataclass
import json
from pathlib import Path
import re

from .slicer_cura_definitions import CuraDefinitionError
from .slicer_cura_qualification import inspect_verified_cura_printer
from .slicer_cura_resource_loader import read_verified_resource_bundle
from .slicer_cura_resources import inspect_resource_bundle, validate_resource_path

_VERSION = re.compile(r"^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$")
_SHA = re.compile(r"^[a-f0-9]{64}$")
_MAX_INDEX = 4 * 1024 * 1024
_MAX_FILES = 20000
_MAX_BYTES = 128 * 1024 * 1024


@dataclass(frozen=True)
class CuraInstalledProfileCatalogue:
    version: str
    printers: tuple
    material_candidates: tuple
    instance_candidates: tuple
    status: str = "preview_only"


def _read_version_bound_manifest(root, version):
    if (not isinstance(root, Path) or not root.is_absolute() or root.is_symlink()
            or not root.is_dir() or not isinstance(version, str)
            or not _VERSION.fullmatch(version)):
        raise CuraDefinitionError("Invalid Cura staging profile selection.")
    index = root / "resource-manifest.json"
    if index.is_symlink() or not index.is_file() or not 0 < index.stat().st_size <= _MAX_INDEX:
        raise CuraDefinitionError("Signed Cura resource index is unavailable.")
    try:
        doc = json.loads(index.read_text(encoding="utf-8"))
    except (ValueError, OSError, UnicodeError):
        raise CuraDefinitionError("Invalid Cura resource index.") from None
    expected = {
        "schema_version", "source", "version", "entries",
        "eligible_files", "skipped_oversized", "total_bytes",
    }
    if (not isinstance(doc, dict) or set(doc) != expected
            or type(doc["schema_version"]) is not int or doc["schema_version"] != 1
            or doc["source"] != "Ultimaker/Cura" or doc["version"] != version
            or type(doc["eligible_files"]) is not int
            or type(doc["skipped_oversized"]) is not int
            or doc["skipped_oversized"] < 0
            or type(doc["total_bytes"]) is not int
            or not 0 < doc["total_bytes"] <= _MAX_BYTES
            or not isinstance(doc["entries"], dict)
            or len(doc["entries"]) != doc["eligible_files"]
            or not 0 < len(doc["entries"]) <= _MAX_FILES):
        raise CuraDefinitionError("Invalid Cura index provenance contract.")
    result = {}
    for path, digest in doc["entries"].items():
        validate_resource_path(path)
        if not isinstance(digest, str) or not _SHA.fullmatch(digest):
            raise CuraDefinitionError("Invalid indexed Cura profile digest.")
        result[path] = digest
    return result


def inspect_cura_installed_catalogue(runtime_root, version):
    """List genuine installed machine/material/profile *candidates* only."""
    root = Path(runtime_root)
    manifest = _read_version_bound_manifest(root, version)
    files = read_verified_resource_bundle(root / "resources", manifest)
    catalogue = inspect_resource_bundle(files)
    machines = catalogue.get("machines", ())
    if not isinstance(machines, (tuple, list)):
        raise CuraDefinitionError("Invalid native Cura machine catalogue.")
    printers = []
    for item in machines:
        if not isinstance(item.definition_id, str) or not item.definition_id:
            raise CuraDefinitionError("Invalid Cura native printer identity.")
        printers.append({
            "definition_id": item.definition_id,
            "name": item.name,
            "manufacturer": item.manufacturer,
            "extruder_trains": tuple(item.extruder_trains),
            "artwork": dict(item.artwork),
            "version": version,
            "status": "preview_only",
        })
    materials = catalogue.get("materials", {})
    instances = catalogue.get("instances", {})
    if not isinstance(materials, dict) or not isinstance(instances, dict):
        raise CuraDefinitionError("Invalid native Cura resource catalogue.")
    return CuraInstalledProfileCatalogue(
        version=version,
        printers=tuple(sorted(printers, key=lambda p: p["definition_id"])),
        material_candidates=tuple(sorted(materials)),
        instance_candidates=tuple(sorted(instances)),
    )


def inspect_cura_installed_printer(runtime_root, version, definition_id, *,
                                   quality_path=None, material_path=None,
                                   hotend=None, tool_selections=None):
    """Require signed release-index bytes for an exact printer/quality preview."""
    root = Path(runtime_root)
    manifest = _read_version_bound_manifest(root, version)
    return inspect_verified_cura_printer(
        root / "resources", manifest, definition_id,
        quality_path=quality_path, material_path=material_path,
        hotend=hotend, tool_selections=tool_selections,
    )
