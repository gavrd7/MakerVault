"""Installer-owned evidence linking a signed Cura release to its staged bytes.

A receipt is NOT a signature, compatibility test, or production admission.
The digest returned by the installer must be stored outside the runtime by a
trusted controller; accepting a digest from the same directory defeats this
check. All paths must reside on installer-owned storage inaccessible to jobs.
"""
import hashlib
import json
from pathlib import Path
import re

from .runner import WorkerError
from .cura_runtime_libraries import REQUIRED_LIBRARIES
from .cura_runtime_manifest import read_staged_cura_runtime
from .cura_resource_manifest import read_cura_resource_manifest

OFFICIAL_CURA_SIGNER = "1889EAED2DB93BF7DFFB3CA6C1A1B91069C4AF59"
RECEIPT_NAME = "source-receipt.json"
_VERSION = re.compile(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}")
_SHA = re.compile(r"[0-9a-f]{64}")
_MAX_FILES = 50000
_MAX_BYTES = 3 * 1024 * 1024 * 1024
_MAX_RECEIPT = 8192


def _digest(path, maximum):
    if path.is_symlink() or not path.is_file():
        raise WorkerError("Missing or unsafe Cura provenance file.")
    h = hashlib.sha256()
    total = 0
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            total += len(block)
            if total > maximum:
                raise WorkerError("Cura provenance file exceeds its size limit.")
            h.update(block)
    return h.hexdigest(), total


def _tree_digest(root):
    if root.is_symlink() or not root.is_dir():
        raise WorkerError("Missing or unsafe Cura resource tree.")
    entries = []
    total = 0
    for path in root.rglob("*"):
        if len(entries) >= _MAX_FILES:
            raise WorkerError("Cura provenance tree exceeds its file limit.")
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            raise WorkerError("Cura provenance tree contains a symbolic link.")
        if path.is_dir():
            entries.append((relative, "directory", 0))
        elif path.is_file():
            digest, size = _digest(path, _MAX_BYTES - total)
            total += size
            entries.append((relative, digest, size))
        else:
            raise WorkerError("Cura provenance tree contains a special file.")
    return hashlib.sha256(json.dumps(sorted(entries), separators=(",", ":")).encode()).hexdigest()


def _validate_identity(version, appimage_sha256, signature_sha256):
    if (not isinstance(version, str) or not _VERSION.fullmatch(version)
            or any(not isinstance(d, str) or not _SHA.fullmatch(d)
                   for d in (appimage_sha256, signature_sha256))):
        raise WorkerError("Invalid Cura source receipt identity.")


def _snapshot(root, version):
    if not root.is_absolute() or root.is_symlink() or not root.is_dir():
        raise WorkerError("Invalid Cura provenance root.")
    runtime = read_staged_cura_runtime(root)
    if runtime.version != version or runtime.loader_mode != "system-elf":
        raise WorkerError("Cura source receipt runtime identity mismatch.")
    read_cura_resource_manifest(root, version)
    files = {}
    for name, maximum in (
        ("CuraEngine", 256 * 1024 * 1024),
        ("runtime-manifest.json", 256 * 1024),
        ("resource-manifest.json", 4 * 1024 * 1024),
        *((name, 128 * 1024 * 1024) for name in REQUIRED_LIBRARIES),
    ):
        files[name], _ = _digest(root / name, maximum)
    if (files["CuraEngine"] != runtime.binary_sha256
            or any(files[name] != runtime.library_hashes[name]
                   for name in REQUIRED_LIBRARIES)):
        raise WorkerError("Cura runtime manifest does not match staged bytes.")
    # Unexpected root libraries must not participate in loader resolution.
    allowed = set(files) | {"resources", RECEIPT_NAME, "runtime-manifests"}
    if any(path.name not in allowed or path.is_symlink()
           for path in root.iterdir()):
        raise WorkerError("Unexpected file in minimal Cura runtime.")
    # Per-machine runtime manifests are executable configuration. Merely
    # whitelisting their directory would allow a mutable file to redefine a
    # printer while the signed source receipt still appears valid.
    manifests = root / "runtime-manifests"
    if manifests.is_symlink():
        raise WorkerError("Unsafe Cura per-printer manifest directory.")
    if manifests.exists() and not manifests.is_dir():
        raise WorkerError("Invalid Cura per-printer manifest directory.")
    manifest_tree = _tree_digest(manifests) if manifests.exists() else None
    return {
        "files": files,
        "resource_tree_sha256": _tree_digest(root / "resources"),
        "machine_manifest_tree_sha256": manifest_tree,
    }


def write_cura_source_receipt(root, *, version, appimage_sha256, signature_sha256):
    """Call only after independent signature and release identity verification."""
    _validate_identity(version, appimage_sha256, signature_sha256)
    root = Path(root)
    receipt = {
        "schema_version": 1,
        "source": "Ultimaker/Cura",
        "version": version,
        "signer": OFFICIAL_CURA_SIGNER,
        "appimage_sha256": appimage_sha256,
        "signature_sha256": signature_sha256,
        **_snapshot(root, version),
    }
    encoded = json.dumps(receipt, sort_keys=True, separators=(",", ":")).encode()
    with (root / RECEIPT_NAME).open("xb") as stream:
        stream.write(encoded)
    (root / RECEIPT_NAME).chmod(0o444)
    return hashlib.sha256(encoded).hexdigest()


def verify_cura_source_receipt(root, version, *, expected_receipt_sha256):
    """Recheck exact installed bytes against an independently retained digest.

    Returns source evidence only, not permission to execute or submit G-code.
    Verify again after moving/upgrading a runtime. Per-printer manifests are
    separately derived and validated against the authenticated resources.
    """
    root = Path(root)
    if (not root.is_absolute() or root.is_symlink() or not root.is_dir()
            or root.name != version
            or not isinstance(expected_receipt_sha256, str)
            or not _SHA.fullmatch(expected_receipt_sha256)):
        raise WorkerError("Invalid Cura source receipt selection.")
    path = root / RECEIPT_NAME
    try:
        if path.is_symlink() or not path.is_file():
            raise WorkerError("Missing Cura source receipt.")
        with path.open("rb") as stream:
            raw = stream.read(_MAX_RECEIPT + 1)
        if len(raw) > _MAX_RECEIPT or hashlib.sha256(raw).hexdigest() != expected_receipt_sha256:
            raise WorkerError("Cura source receipt digest mismatch.")
        receipt = json.loads(raw)
        _validate_identity(version, receipt["appimage_sha256"], receipt["signature_sha256"])
        expected = {
            "schema_version": 1, "source": "Ultimaker/Cura", "version": version,
            "signer": OFFICIAL_CURA_SIGNER,
            "appimage_sha256": receipt["appimage_sha256"],
            "signature_sha256": receipt["signature_sha256"],
            **_snapshot(root, version),
        }
        if receipt != expected:
            raise WorkerError("Cura staged runtime provenance mismatch.")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        if isinstance(exc, WorkerError):
            raise
        raise WorkerError("Invalid Cura source receipt.") from None
    return receipt
