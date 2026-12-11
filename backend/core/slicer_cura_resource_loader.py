"""Read-only, digest-verified Cura resource loading inside an isolated worker.

The release installer supplies an independently reviewed immutable manifest.
A user profile must never be allowed to choose source URLs, version hashes,
local paths or archive members. Nothing is extracted or executed here.
"""
from hashlib import sha256
from pathlib import Path
import re

from .slicer_cura_definitions import CuraDefinitionError
from .slicer_cura_preview_contract import MAX_ARTWORK_SOURCE_BYTES
from .slicer_cura_resources import (
    MAX_CATALOGUE_FILES, MAX_INSTANCE_BYTES, MAX_MATERIAL_BYTES,
    validate_resource_path, inspect_resource_bundle,
)

_SHA = re.compile(r"^[a-f0-9]{64}$")
MAX_TOTAL_BYTES = 128 * 1024 * 1024


def read_verified_resource_bundle(root, manifest):
    """Read files only beneath a trusted directory, with exact SHA-256 checks.

    The release installer must create the manifest from verified upstream
    source and persist the original release identity separately.
    No unlisted files are opened. Symlinks, parent traversal and digest
    mismatches fail closed. Not a substitute for upstream provenance checks.
    """
    if not isinstance(root, Path) or not root.is_absolute() or root.is_symlink():
        raise CuraDefinitionError("Invalid Cura resource directory.")
    if not root.is_dir():
        raise CuraDefinitionError("Cura resource directory missing.")
    if not isinstance(manifest, dict) or not 0 < len(manifest) <= MAX_CATALOGUE_FILES:
        raise CuraDefinitionError("Invalid Cura resource manifest.")
    base = root.resolve(strict=True)
    results = {}
    total = 0
    for path, expected_sha in sorted(manifest.items()):
        validate_resource_path(path)
        if not isinstance(expected_sha, str) or not _SHA.fullmatch(expected_sha):
            raise CuraDefinitionError("Invalid Cura resource digest.")
        candidate = root / path
        # Resolve and inspect each component; do not follow an installer-created
        # symlink to arbitrary files even if the resulting data hashes correctly.
        for parent in (candidate, *candidate.parents):
            if parent == root:
                break
            if parent.is_symlink():
                raise CuraDefinitionError("Cura resource symlinks are forbidden.")
        try:
            if not candidate.is_file() or not candidate.resolve(strict=True).is_relative_to(base):
                raise CuraDefinitionError("Cura resource path escaped its bundle.")
            size = candidate.stat().st_size
            if path.endswith(".def.json"):
                maximum = 1024 * 1024
            elif path.endswith(".inst.cfg"):
                maximum = MAX_INSTANCE_BYTES
            elif path.startswith("images/"):
                maximum = MAX_ARTWORK_SOURCE_BYTES
            elif path.startswith("meshes/"):
                maximum = 4 * 1024 * 1024
            else:
                maximum = MAX_MATERIAL_BYTES
            if not 0 < size <= maximum:
                raise CuraDefinitionError("Cura resource exceeds its size limit.")
            total += size
            if total > MAX_TOTAL_BYTES:
                raise CuraDefinitionError("Cura resource bundle exceeds its limit.")
            with candidate.open("rb") as source:
                raw = source.read(maximum + 1)
            if len(raw) != size or sha256(raw).hexdigest() != expected_sha:
                raise CuraDefinitionError("Cura resource digest mismatch.")
            results[path] = raw
        except OSError as exc:
            raise CuraDefinitionError("Cura resource is unavailable.") from exc
    return results


def inspect_verified_resource_bundle(root, manifest):
    """Discover candidates from exact manifest bytes, not mutable disk assets."""
    return inspect_resource_bundle(read_verified_resource_bundle(root, manifest))
