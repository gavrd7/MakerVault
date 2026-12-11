"""Strict staging-only CuraEngine runtime manifest reader.

The installer, not this reader, must authenticate an official distribution and
verify its signature against an independently trusted key. This module binds a
staged, already-installed executable and resource hashes to one version; it
cannot approve a binary, download software, or grant access through service.py.
"""
from dataclasses import dataclass
import json
from pathlib import Path
import re

from .runner import WorkerError
from .cura_runtime_libraries import valid_cura_library_manifest_names

_SHA = re.compile(r"^[0-9a-f]{64}$")
_VERSION = re.compile(r"^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$")
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$")
_MAX_BYTES = 256 * 1024
_MAX_PARENTS = 12


@dataclass(frozen=True)
class CuraStagingRuntime:
    version: str
    binary: Path
    binary_sha256: str
    resources: Path
    machine_id: str
    definition_sha256: str
    parent_hashes: dict
    source: str
    source_tag: str
    loader_mode: str | None = None
    library_hashes: dict | None = None


def read_staged_cura_runtime(install_dir, *, machine_id=None):
    """Read one installer-owned immutable runtime contract, not user input.

    The root and manifest must be created by the trusted host-side installer.
    No signature-verification claim can be inferred from this JSON alone.
    """
    root = Path(install_dir)
    if not root.is_absolute() or root.is_symlink() or not root.is_dir():
        raise WorkerError("Invalid staged Cura runtime root.")
    if machine_id is not None:
        if not isinstance(machine_id, str) or not _ID.fullmatch(machine_id):
            raise WorkerError("Invalid selected Cura staging printer.")
        directory = root / "runtime-manifests"
        if directory.is_symlink() or not directory.is_dir():
            raise WorkerError("Unsafe Cura per-printer staging directory.")
        manifest = directory / (machine_id + ".json")
    else:
        manifest = root / "runtime-manifest.json"
    if manifest.is_symlink() or not manifest.is_file():
        raise WorkerError("Missing staged Cura runtime manifest.")
    if not 0 < manifest.stat().st_size <= _MAX_BYTES:
        raise WorkerError("Staged Cura runtime manifest size invalid.")
    try:
        item = json.loads(manifest.read_text(encoding="utf-8"))
    except (UnicodeError, ValueError, OSError):
        raise WorkerError("Malformed staged Cura runtime manifest.") from None
    required = {
        "schema_version", "version", "source", "source_tag",
        "engine_path", "engine_sha256", "resource_root",
        "machine_definition", "definition_sha256", "parent_hashes",
    }
    is_bundled = isinstance(item, dict) and item.get("loader_mode") == "system-elf"
    expected = required | ({"loader_mode", "library_hashes"} if is_bundled else set())
    if (not isinstance(item, dict) or set(item) != expected
            or type(item["schema_version"]) is not int or item["schema_version"] != 1
            or not isinstance(item["version"], str) or not _VERSION.fullmatch(item["version"])
            or item["source"] != "Ultimaker/Cura"
            or item["source_tag"] != item["version"]
            or item["engine_path"] != "CuraEngine"
            or item["resource_root"] != "resources"
            or not isinstance(item["machine_definition"], str)
            or not _ID.fullmatch(item["machine_definition"])
            or not isinstance(item["engine_sha256"], str) or not _SHA.fullmatch(item["engine_sha256"])
            or not isinstance(item["definition_sha256"], str) or not _SHA.fullmatch(item["definition_sha256"])):
        raise WorkerError("Invalid staged Cura runtime contract.")
    if is_bundled:
        libs = item["library_hashes"]
        if (not isinstance(libs, dict)
                or not valid_cura_library_manifest_names(libs)
                or any(not isinstance(digest, str) or not _SHA.fullmatch(digest)
                       for digest in libs.values())):
            raise WorkerError("Malformed Cura library manifest.")
    if machine_id is not None and item["machine_definition"] != machine_id:
        raise WorkerError("Cura staging manifest printer identity mismatch.")
    parent_hashes = item["parent_hashes"]
    if (not isinstance(parent_hashes, dict) or len(parent_hashes) > _MAX_PARENTS
            or any(not isinstance(k, str) or not k.endswith(".def.json")
                   or not _ID.fullmatch(k[:-9])
                   or not isinstance(v, str) or not _SHA.fullmatch(v)
                   for k, v in parent_hashes.items())):
        raise WorkerError("Invalid staged Cura parent definition digests.")
    binary = root / item["engine_path"]
    resources = root / item["resource_root"]
    if (binary.is_symlink() or not binary.is_file()
            or resources.is_symlink() or not resources.is_dir()
            or not binary.resolve(strict=True).is_relative_to(root.resolve(strict=True))
            or not resources.resolve(strict=True).is_relative_to(root.resolve(strict=True))):
        raise WorkerError("Staged Cura binary or resources are missing or unsafe.")
    return CuraStagingRuntime(
        version=item["version"], binary=binary,
        binary_sha256=item["engine_sha256"],
        resources=resources, machine_id=item["machine_definition"],
        definition_sha256=item["definition_sha256"],
        parent_hashes=dict(parent_hashes),
        source=item["source"], source_tag=item["source_tag"],
        loader_mode=item.get("loader_mode"),
        library_hashes=dict(item["library_hashes"]) if is_bundled else None,
    )
