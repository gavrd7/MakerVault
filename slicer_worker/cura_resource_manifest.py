"""Installer-created, version-bound index of verified native Cura resources.

Only file bytes copied from a *previously signature-authenticated* official
AppImage may be indexed. This is a bounded metadata catalogue, not a plugin,
expression evaluator, installer approval or worker slicing capability.
"""
from hashlib import sha256
import json
from pathlib import Path
import re

from backend.core.slicer_cura_preview_contract import CURA_QUALITY_PATH_PATTERN, MAX_ARTWORK_SOURCE_BYTES

from .runner import WorkerError

MAX_RESOURCE_FILES = 20000
MAX_RESOURCE_BYTES = 128 * 1024 * 1024
MAX_INDEX_BYTES = 4 * 1024 * 1024
_VERSION = re.compile(r"^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$")
_HASH = re.compile(r"^[a-f0-9]{64}$")
_PATH = re.compile(
    r"^((?:definitions|extruders)/[A-Za-z0-9_.-]+\.def\.json|"
    rf"{CURA_QUALITY_PATH_PATTERN}|"
    r"(?:variants|intent|quality_changes|variant_buildplates)/"
    r"(?:[A-Za-z0-9_.-]+/){0,3}[A-Za-z0-9_.-]+\.inst\.cfg|"
    r"materials/(?:[A-Za-z0-9_.-]+/){0,2}[A-Za-z0-9_.-]+\.xml\.fdm_material|"
    r"(?:images|meshes)/[A-Za-z0-9][A-Za-z0-9_. +()\-]{0,119}\."
    r"(?:png|jpg|jpeg|stl|STL|obj|3mf))$"
)


def _max_size(path):
    if path.endswith(".def.json"):
        return 1024 * 1024
    if path.endswith(".inst.cfg"):
        return 256 * 1024
    if path.startswith("images/"):
        return MAX_ARTWORK_SOURCE_BYTES
    if path.startswith("meshes/"):
        return 4 * 1024 * 1024
    return 512 * 1024


def create_cura_resource_manifest(runtime_root, version):
    """Create an immutable index; refuse filesystem aliases and hash mismatch."""
    root = Path(runtime_root)
    if (not root.is_absolute() or root.is_symlink() or not root.is_dir()
            or not isinstance(version, str) or not _VERSION.fullmatch(version)):
        raise WorkerError("Invalid official Cura resource index request.")
    resources = root / "resources"
    if resources.is_symlink() or not resources.is_dir():
        raise WorkerError("Missing native Cura resource directory.")
    output = root / "resource-manifest.json"
    if output.exists() or output.is_symlink():
        raise WorkerError("Official Cura resource index already exists.")
    entries = {}
    total = 0
    rejected_by_limits = 0
    found = 0
    base = resources.resolve(strict=True)
    for item in sorted(resources.rglob("*")):
        if not item.is_file() and not item.is_symlink():
            continue
        relative = item.relative_to(resources).as_posix()
        if not _PATH.fullmatch(relative) or len(relative) > 240:
            continue
        if (item.is_symlink() or not item.resolve(strict=True).is_relative_to(base)):
            raise WorkerError("Unsafe Cura indexed resource link.")
        found += 1
        if found > MAX_RESOURCE_FILES:
            raise WorkerError("Too many native Cura resources.")
        size = item.stat().st_size
        if not 0 < size <= _max_size(relative):
            rejected_by_limits += 1
            continue
        if total + size > MAX_RESOURCE_BYTES:
            rejected_by_limits += 1
            continue
        total += size
        digest = sha256()
        with item.open("rb") as stream:
            while data := stream.read(1024 * 1024):
                digest.update(data)
        entries[relative] = digest.hexdigest()
    if ("definitions/fdmprinter.def.json" not in entries
            or not any(path.startswith("extruders/") for path in entries)
            or not entries):
        raise WorkerError("Official Cura resource index lacks basic FDM profiles.")
    index = {
        "schema_version": 1,
        "source": "Ultimaker/Cura",
        "version": version,
        "entries": entries,
        "eligible_files": len(entries),
        "skipped_oversized": rejected_by_limits,
        "total_bytes": total,
    }
    encoded = json.dumps(index, sort_keys=True, separators=(",", ":")).encode()
    if len(encoded) > MAX_INDEX_BYTES:
        raise WorkerError("Cura resource index exceeds its metadata limit.")
    try:
        with output.open("xb") as stream:
            stream.write(encoded)
            stream.flush()
        output.chmod(0o444)
    except OSError as exc:
        raise WorkerError("Cannot create official Cura resource index.") from exc
    return output


def read_cura_resource_manifest(runtime_root, version):
    """Return only trusted-index filenames/hash strings; no bytes are loaded."""
    root = Path(runtime_root)
    index_path = root / "resource-manifest.json"
    if (not root.is_absolute() or root.is_symlink() or not root.is_dir()
            or index_path.is_symlink() or not index_path.is_file()
            or not 0 < index_path.stat().st_size <= MAX_INDEX_BYTES
            or not isinstance(version, str) or not _VERSION.fullmatch(version)):
        raise WorkerError("Missing approved Cura resource catalogue.")
    try:
        doc = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        raise WorkerError("Malformed Cura resource catalogue.") from None
    required = {
        "schema_version", "source", "version", "entries",
        "eligible_files", "skipped_oversized", "total_bytes",
    }
    if (not isinstance(doc, dict) or set(doc) != required
            or type(doc["schema_version"]) is not int or doc["schema_version"] != 1
            or doc["source"] != "Ultimaker/Cura"
            or doc["version"] != version
            or not isinstance(doc["entries"], dict)
            or len(doc["entries"]) != doc["eligible_files"]
            or not 0 < len(doc["entries"]) <= MAX_RESOURCE_FILES
            or type(doc["skipped_oversized"]) is not int
            or doc["skipped_oversized"] < 0
            or type(doc["total_bytes"]) is not int
            or not 0 < doc["total_bytes"] <= MAX_RESOURCE_BYTES):
        raise WorkerError("Untrusted Cura resource index schema.")
    if any(not isinstance(k, str) or len(k) > 240 or not _PATH.fullmatch(k)
           or not isinstance(v, str) or not _HASH.fullmatch(v)
           for k, v in doc["entries"].items()):
        raise WorkerError("Invalid Cura indexed resource identity.")
    return dict(doc["entries"])
