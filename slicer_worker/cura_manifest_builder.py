"""Build a CuraEngine test-only runtime manifest from a reviewed staged install.

This is an *installer-side* bridge. Call only AFTER authenticating the signed
official distribution, auditing extraction, and placing files in an
administrator-owned staging directory. SHA-256 integrity is not proof of
upstream authenticity. Does not register an engine or enable printer submission.
"""
import hashlib
import json
import os
from pathlib import Path
import re

from .runner import WorkerError
from .cura_runtime_libraries import hash_staged_cura_library, staged_cura_library_names

_VERSION = re.compile(r"^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$")
_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$")
_MAX_DEFINITION = 1024 * 1024
_MAX_INHERITANCE = 12
_MAX_BINARY = 256 * 1024 * 1024


def _sha_file(path, max_bytes):
    if path.is_symlink() or not path.is_file():
        raise WorkerError("Untrusted staged Cura runtime file.")
    if not 0 < path.stat().st_size <= max_bytes:
        raise WorkerError("Staged Cura runtime file exceeds its size limit.")
    h = hashlib.sha256()
    with path.open("rb") as reader:
        while data := reader.read(1024 * 1024):
            h.update(data)
    return h.hexdigest()


def _unique_object(pairs):
    found = {}
    for key, value in pairs:
        if key in found:
            raise WorkerError("Duplicate Cura staging definition JSON key.")
        found[key] = value
    return found


def _no_nonfinite(_value):
    raise WorkerError("Non-finite Cura staging definition JSON value.")


def build_cura_staging_manifest(root, *, version, machine_id, machine_manifest=False):
    """Write an exclusive, read-only manifest for a local verified staging tree.

    The caller is the trusted installer, with a root created privately from
    one verified release. This routine does not download, trust, install or
    authenticate a release; it only generates its exact local hash contract.
    """
    root = Path(root)
    if (not root.is_absolute() or root.is_symlink() or not root.is_dir()
            or not isinstance(version, str) or not _VERSION.fullmatch(version)
            or not isinstance(machine_id, str)
            or not _IDENTIFIER.fullmatch(machine_id)
            or type(machine_manifest) is not bool):
        raise WorkerError("Invalid Cura staging manifest request.")
    resources = root / "resources"
    definitions = resources / "definitions"
    if (resources.is_symlink() or not resources.is_dir()
            or definitions.is_symlink() or not definitions.is_dir()):
        raise WorkerError("Invalid Cura staging resource tree.")
    binary = root / "CuraEngine"
    binary_sha = _sha_file(binary, _MAX_BINARY)
    if not os.access(binary, os.X_OK):
        raise WorkerError("Staged CuraEngine is not executable.")
    root_resolved = root.resolve(strict=True)
    current = machine_id
    visited = set()
    hashes = {}
    parent_hashes = {}
    for _ in range(_MAX_INHERITANCE):
        if current in visited:
            raise WorkerError("Circular Cura staging machine ancestry.")
        visited.add(current)
        path = definitions / (current + ".def.json")
        if not path.resolve(strict=False).is_relative_to(root_resolved):
            raise WorkerError("Unsafe Cura staging resource path.")
        hashes[current] = _sha_file(path, _MAX_DEFINITION)
        try:
            parsed = json.loads(
                path.read_text(encoding="utf-8-sig"),
                object_pairs_hook=_unique_object,
                parse_constant=_no_nonfinite,
            )
        except (ValueError, UnicodeError, OSError):
            raise WorkerError("Malformed Cura staging definition.") from None
        if (not isinstance(parsed, dict) or type(parsed.get("version")) is not int
                or parsed["version"] != 2 or not isinstance(parsed.get("name"), str)):
            raise WorkerError("Invalid Cura staging machine schema.")
        parent = parsed.get("inherits")
        if parent is None:
            break
        if not isinstance(parent, str) or not _IDENTIFIER.fullmatch(parent):
            raise WorkerError("Unsafe Cura staging machine parent.")
        current = parent
    else:
        raise WorkerError("Cura staging inheritance chain is too deep.")
    for ident in visited:
        if ident != machine_id:
            parent_hashes[ident + ".def.json"] = hashes[ident]
    manifest = {
        "schema_version": 1,
        "version": version,
        "source": "Ultimaker/Cura",
        "source_tag": version,
        "engine_path": "CuraEngine",
        "engine_sha256": binary_sha,
        "resource_root": "resources",
        "machine_definition": machine_id,
        "definition_sha256": hashes[machine_id],
        "parent_hashes": dict(sorted(parent_hashes.items())),
    }
    # Cura's signed Linux AppImage carries bundled application libraries.
    # Pin every direct dependency needed by the modern system ELF loader.
    # Legacy bare fixtures remain direct-launch candidates; this does not
    # automatically approve an unverified distribution.
    if (root / "libArcus.so").exists():
        manifest["loader_mode"] = "system-elf"
        manifest["library_hashes"] = {
            name: hash_staged_cura_library(root, name)
            for name in staged_cura_library_names(root)
        }
    if machine_manifest:
        # Source-sealed releases must remain immutable. Per-printer admission
        # for an installed runtime requires a separate installer-owned receipt,
        # not a new mutable file inside the signed release directory.
        if (root / "source-receipt.json").exists() or (root / "source-receipt.json").is_symlink():
            raise WorkerError("Cannot modify source-sealed Cura runtime manifests.")
        # One official release may support many different manufacturers and
        # profiles; avoid copying the whole signed runtime for every printer.
        directory = root / "runtime-manifests"
        if directory.is_symlink():
            raise WorkerError("Unsafe Cura per-printer manifest directory.")
        try:
            directory.mkdir(mode=0o755, exist_ok=True)
        except OSError as exc:
            raise WorkerError("Cannot create Cura printer manifest directory.") from exc
        if directory.is_symlink() or not directory.is_dir():
            raise WorkerError("Unsafe Cura per-printer manifest directory.")
        target = directory / (machine_id + ".json")
    else:
        target = root / "runtime-manifest.json"
    # Never overwrite another provenance contract. Fail closed on a preexisting
    # file/symlink rather than accidentally endorsing an untrusted staged tree.
    fd = None
    try:
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            fd = None
            json.dump(manifest, output, sort_keys=True, separators=(",", ":"))
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.chmod(target, 0o444)
    except OSError as exc:
        if fd is not None:
            os.close(fd)
        raise WorkerError("Cannot safely create Cura staging manifest.") from exc
    return target
