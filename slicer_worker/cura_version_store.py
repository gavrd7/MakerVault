"""Installer-owned, atomic publication of baseline-qualified Cura versions.

This store is separate from the public engine registry: a baseline receipt
does not grant production slicing or printer submission. Each version is
published as a single directory containing a runtime and independent report.
Only the installer account may write this store.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import fcntl

from .cura_installer_adapter import _stage_official_cura_candidate
from .cura_provenance import RECEIPT_NAME, verify_cura_source_receipt
from .cura_runtime_qualification import qualify_cura_runtime, _FIXTURE_SHA256
from .runner import WorkerError

_VERSION = re.compile(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}")
_SHA = re.compile(r"[0-9a-f]{64}")
_REPORT = "qualification.json"


def _store(root, version):
    root = Path(root)
    if (not isinstance(version, str) or not _VERSION.fullmatch(version)
            or not root.is_absolute() or root.resolve() != root
            or not root.is_dir() or root.stat().st_uid != os.geteuid()
            or root.stat().st_mode & 0o022):
        raise WorkerError("Unsafe Cura version store or version.")
    return root


def _read(path):
    if path.is_symlink() or not path.is_file():
        raise WorkerError("Missing Cura qualification evidence.")
    with path.open("rb") as stream:
        raw = stream.read(8193)
    if len(raw) > 8192:
        raise WorkerError("Cura qualification evidence exceeds limit.")
    return raw


def _validate_report(report, version, digest):
    if (not isinstance(report, dict) or set(report) != {
            "schema_version", "version", "source_receipt_sha256",
            "fixture_sha256", "gcode_sha256", "gcode_bytes",
            "deposition_moves", "status", "candidate_only",
        } or type(report.get("schema_version")) is not int
            or report.get("schema_version") != 1
            or report.get("fixture_sha256") != _FIXTURE_SHA256
            or report.get("version") != version
            or report.get("source_receipt_sha256") != digest
            or report.get("status") != "baseline_qualified"
            or report.get("candidate_only") is not True
            or not isinstance(report.get("gcode_sha256"), str)
            or not _SHA.fullmatch(report["gcode_sha256"])
            or any(type(report.get(k)) is not int or report[k] <= 0
                   for k in ("gcode_bytes", "deposition_moves"))):
        raise WorkerError("Invalid Cura baseline qualification report.")
    return report


def read_qualified_cura_version(root, version):
    """Read a published version and verify its independently retained receipt."""
    root = _store(root, version)
    entry = root / version
    if entry.is_symlink() or not entry.is_dir():
        raise WorkerError("Cura version is not published.")
    try:
        report = json.loads(_read(entry / _REPORT))
        digest = report.get("source_receipt_sha256") if isinstance(report, dict) else None
        if not isinstance(digest, str) or not _SHA.fullmatch(digest):
            raise WorkerError("Invalid Cura source identity.")
        _validate_report(report, version, digest)
        runtime = entry / version
        verify_cura_source_receipt(runtime, version, expected_receipt_sha256=digest)
        return runtime, report
    except (OSError, ValueError, TypeError) as exc:
        raise WorkerError("Invalid published Cura version.") from exc


def list_qualified_cura_versions(root):
    """Inventory exact version-bound installer receipts, never activate them.

    A corrupt version is visible as invalid rather than silently becoming a
    candidate for the frontend. The inventory never infers a default/active
    version or grants permission to slice from a report alone.
    """
    root = _store(root, "0.0.0")
    versions = []
    for entry in root.iterdir():
        if not _VERSION.fullmatch(entry.name):
            continue
        try:
            _, report = read_qualified_cura_version(root, entry.name)
        except (WorkerError, OSError, ValueError):
            versions.append({"version": entry.name, "status": "invalid",
                             "candidate_only": True})
        else:
            versions.append({"version": entry.name, "status": report["status"],
                             "candidate_only": True,
                             "source_receipt_sha256": report["source_receipt_sha256"]})
    return tuple(sorted(versions, key=lambda item: tuple(int(part) for part in item["version"].split("."))))


def publish_cura_version(root, version, *, trusted_keyring=None, restrict_native_network=False):
    """Stage, qualify and publish one version; never replace existing versions."""
    root = _store(root, version)
    # Serialize concurrent installer requests, including the existence check.
    fd = os.open(root / ".publish.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "rb+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        target = root / version
        if target.exists() or target.is_symlink():
            return read_qualified_cura_version(root, version)
        with tempfile.TemporaryDirectory(prefix=".cura-publication-", dir=root) as temp:
            work = Path(temp)
            entry = work / "entry"
            entry.mkdir(mode=0o700)
            runtime = entry / version
            scratch = work / "scratch"
            scratch.mkdir(mode=0o700)
            _stage_official_cura_candidate(
                version, runtime, trusted_keyring=trusted_keyring,
                restrict_native_network=restrict_native_network,
            )
            digest = hashlib.sha256(_read(runtime / RECEIPT_NAME)).hexdigest()
            report = qualify_cura_runtime(runtime, version,
                expected_receipt_sha256=digest, scratch_parent=scratch)
            _validate_report(report, version, digest)
            with (entry / _REPORT).open("x", encoding="utf-8") as stream:
                json.dump(report, stream, sort_keys=True)
                stream.flush()
                os.fsync(stream.fileno())
            (entry / _REPORT).chmod(0o400)
            verify_cura_source_receipt(runtime, version, expected_receipt_sha256=digest)
            os.rename(entry, target)
        return target / version, report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", required=True, type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--trusted-keyring", type=Path)
    args = parser.parse_args(argv)
    _, report = publish_cura_version(args.store, args.version,
                                    trusted_keyring=args.trusted_keyring)
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
