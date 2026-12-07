"""Derive an exact official Cura machine without mutating a sealed runtime.

One signature-verified Cura runtime can serve all supported manufacturers.
Per-printer hashes must be derived in memory from the same source-bound
resource index, not from a mutable runtime-manifests/ file.
"""
from dataclasses import replace
import json
from pathlib import Path
import re

from .cura_manifest_builder import _sha_file, _unique_object, _no_nonfinite
from .cura_resource_manifest import read_cura_resource_manifest
from .cura_runtime_manifest import read_staged_cura_runtime
from .runner import WorkerError

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$")
_MAX_DEPTH = 12


def derive_cura_machine_contract(runtime_root, machine_id):
    """Derive pinned leaf and parent hashes from one staged official version.

    Caller must independently authenticate the source receipt before use.
    This function only resolves exact version-indexed definition bytes and
    returns a typed machine contract; it never writes inside the runtime.
    """
    if not isinstance(machine_id, str) or not _ID.fullmatch(machine_id):
        raise WorkerError("Invalid Cura printer definition selector.")
    root = Path(runtime_root)
    base = read_staged_cura_runtime(root)
    indexed = read_cura_resource_manifest(root, base.version)
    definitions = base.resources / "definitions"
    if definitions.is_symlink() or not definitions.is_dir():
        raise WorkerError("Untrusted Cura definition directory.")
    current = machine_id
    visited = set()
    digests = {}
    for _ in range(_MAX_DEPTH):
        if current in visited:
            raise WorkerError("Cyclic Cura installed machine ancestry.")
        visited.add(current)
        path = definitions / (current + ".def.json")
        key = "definitions/" + current + ".def.json"
        expected = indexed.get(key)
        if (not isinstance(expected, str) or path.is_symlink()
                or not path.is_file()
                or not path.resolve(strict=True).is_relative_to(base.resources.resolve(strict=True))
                or _sha_file(path, 1024 * 1024) != expected):
            raise WorkerError("Cura machine not present in signed resource index.")
        digests[current] = expected
        try:
            item = json.loads(
                path.read_text(encoding="utf-8-sig"),
                object_pairs_hook=_unique_object,
                parse_constant=_no_nonfinite,
            )
        except (UnicodeError, OSError, ValueError):
            raise WorkerError("Malformed indexed Cura machine definition.") from None
        if (not isinstance(item, dict) or type(item.get("version")) is not int
                or item["version"] != 2 or not isinstance(item.get("name"), str)):
            raise WorkerError("Invalid indexed Cura printer schema.")
        parent = item.get("inherits")
        if parent is None:
            break
        if not isinstance(parent, str) or not _ID.fullmatch(parent):
            raise WorkerError("Unsafe indexed Cura printer parent.")
        current = parent
    else:
        raise WorkerError("Cura installed machine ancestry exceeds bound.")
    return replace(
        base, machine_id=machine_id,
        definition_sha256=digests[machine_id],
        parent_hashes={
            name + ".def.json": digest
            for name, digest in digests.items() if name != machine_id
        },
    )
