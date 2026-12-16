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
import stat
import tempfile
import fcntl

from .cura_installer_adapter import _stage_official_cura_candidate
from .cura_provenance import RECEIPT_NAME, verify_cura_source_receipt
from .cura_runtime_qualification import qualify_cura_runtime, _FIXTURE_SHA256
from .runner import WorkerError

_VERSION = re.compile(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}")
_SHA = re.compile(r"[0-9a-f]{64}")
_REPORT = "qualification.json"


def _store(root, version, *, owner_uid=None):
    root = Path(root)
    owner_uid = os.geteuid() if owner_uid is None else owner_uid
    if (not isinstance(version, str) or not _VERSION.fullmatch(version)
            or not root.is_absolute() or root.resolve() != root
            or not root.is_dir() or root.stat().st_uid != owner_uid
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
    return _read_qualified(root, version)


def _check_readonly_entry(path, owner_uid, *, directory):
    info = path.stat(follow_symlinks=False)
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if not kind(info.st_mode) or info.st_uid != owner_uid or info.st_mode & 0o022:
        raise WorkerError("Unsafe Cura preview ownership or write permissions.")


def _read_qualified(root, version, *, worker_owner=None):
    root = _store(root, version, owner_uid=worker_owner)
    entry = root / version
    if entry.is_symlink() or not entry.is_dir():
        raise WorkerError("Cura version is not published.")
    try:
        if worker_owner is not None:
            # Verify the installer-controlled trust boundary before touching
            # qualification data or native executable files as the worker.
            _check_readonly_entry(root.parent, worker_owner, directory=True)
            _check_readonly_entry(entry, worker_owner, directory=True)
            _check_readonly_entry(entry / _REPORT, worker_owner, directory=False)
            _check_readonly_entry(entry / version, worker_owner, directory=True)
            _check_worker_tree(entry / version, worker_owner)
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


def _check_worker_tree(runtime, owner_uid, *, make_readable=False):
    # Limit and validate every entry, including non-indexed native resources.
    visited = 0
    def traversal_error(error):
        raise error
    for parent, directories, files in os.walk(runtime, followlinks=False, onerror=traversal_error):
        for name, directory in [(x, True) for x in directories] + [(x, False) for x in files]:
            visited += 1
            if visited > 50_000:
                raise WorkerError("Cura preview tree exceeds its file limit.")
            path = Path(parent) / name
            _check_readonly_entry(path, owner_uid, directory=directory)
        if make_readable:
            p = Path(parent)
            p.chmod(stat.S_IMODE(p.stat().st_mode) | 0o055)
            for name in files:
                p = Path(parent) / name
                mode = stat.S_IMODE(p.stat().st_mode)
                p.chmod(mode | 0o044 | (0o011 if mode & 0o100 else 0))


def read_worker_cura_version(root, version):
    """The restricted worker trusts only the known installer UID's store."""
    from .combined_service import INSTALLER_UID
    return _read_qualified(root, version, worker_owner=INSTALLER_UID)


def _share_worker_candidate(root, entry, version):
    runtime = entry / version
    owner = os.geteuid()
    _check_readonly_entry(root.parent, owner, directory=True)
    _check_readonly_entry(entry, owner, directory=True)
    _check_readonly_entry(runtime, owner, directory=True)
    _check_readonly_entry(entry / _REPORT, owner, directory=False)
    _check_worker_tree(runtime, owner, make_readable=True)
    (entry / _REPORT).chmod(0o444)
    # Publish traversal last. The root remains unlistable to the worker.
    entry.chmod(0o755)
    root.chmod(0o711)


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


def publish_cura_version(root, version, *, trusted_keyring=None, restrict_native_network=False,
                         share_with_worker=False):
    """Stage, qualify and publish one version; never replace existing versions."""
    root = _store(root, version)
    # Serialize concurrent installer requests, including the existence check.
    fd = os.open(root / ".publish.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "rb+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        target = root / version
        if target.exists() or target.is_symlink():
            checked = read_qualified_cura_version(root, version)
            if share_with_worker:
                _share_worker_candidate(root, target, version)
            return checked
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
            if share_with_worker:
                _share_worker_candidate(root, entry, version)
            os.rename(entry, target)
        return target / version, report



def select_cura_preview_version(root, version):
    """Persist an explicit, qualified preview selection, not production activation.

    Selecting an older installed version is a preview rollback. Publication
    and selection share the same installer lock; existing runtimes are retained.
    """
    root = _store(root, version)
    fd = os.open(root / ".publish.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "rb+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        _, report = read_qualified_cura_version(root, version)
        selection = {
            "version": version,
            "source_receipt_sha256": report["source_receipt_sha256"],
            "candidate_only": True,
        }
        with tempfile.TemporaryDirectory(prefix=".cura-selection-", dir=root) as temp:
            pending = Path(temp) / "selection.json"
            with pending.open("x", encoding="utf-8") as stream:
                json.dump(selection, stream, sort_keys=True)
                stream.flush()
                os.fsync(stream.fileno())
            pending.chmod(0o600)
            os.replace(pending, root / "preview-selection.json")
        return selection


def _read_cura_preview_selection_record(root):
    path = root / "preview-selection.json"
    try:
        if not path.exists() and not path.is_symlink():
            return None
        selection = json.loads(_read(path))
    except (OSError, ValueError, TypeError) as exc:
        raise WorkerError("Invalid Cura preview selection.") from exc
    if (not isinstance(selection, dict) or set(selection) != {
            "version", "source_receipt_sha256", "candidate_only",
        } or selection.get("candidate_only") is not True
        or not isinstance(selection.get("version"), str)
        or not _VERSION.fullmatch(selection["version"])
        or not isinstance(selection.get("source_receipt_sha256"), str)
        or not _SHA.fullmatch(selection["source_receipt_sha256"])):
        raise WorkerError("Invalid Cura preview selection.")
    return selection


def read_cura_preview_selection(root):
    """Return the explicit selection only while its source receipt still verifies."""
    root = _store(root, "0.0.0")
    selection = _read_cura_preview_selection_record(root)
    if selection is not None:
        try:
            _, report = read_qualified_cura_version(root, selection["version"])
        except (OSError, ValueError, TypeError) as exc:
            raise WorkerError("Invalid Cura preview selection.") from exc
        if selection["source_receipt_sha256"] != report["source_receipt_sha256"]:
            raise WorkerError("Cura preview selection source changed.")
    return selection


def read_qualified_cura_inventory(root):
    """Return freshly verified versions and a matching display-only selection."""
    root = Path(root)
    versions = list_qualified_cura_versions(root)
    receipts = {row["version"]: row["source_receipt_sha256"]
                for row in versions if row["status"] == "baseline_qualified"}
    if receipts:
        try:
            selection = _read_cura_preview_selection_record(root)
        except WorkerError:
            # A malformed selection must not hide the independently verified inventory.
            selection = None
        if selection is not None and receipts.get(selection["version"]) == selection["source_receipt_sha256"]:
            return versions, selection
    return versions, None


def retire_cura_version(root, version, expected_receipt, *, token=None):
    """Unpublish an exact runtime under the publication lock and exclusive lease.

    Internal primitive only. Caller must hold the durable application removal
    fence and journal the outcome before exposing removal to clients.
    Retired bytes remain quarantined until separately reconciled.
    """
    from .cura_runtime_lock import cura_runtime_lease

    root = _store(root, version)
    if not isinstance(expected_receipt, str) or not _SHA.fullmatch(expected_receipt):
        raise WorkerError("Invalid Cura removal receipt.")
    fd = os.open(root / ".publish.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "rb+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with cura_runtime_lease(root, version, exclusive=True):
            _, report = read_qualified_cura_version(root, version)
            if report["source_receipt_sha256"] != expected_receipt:
                raise WorkerError("Cura removal receipt changed.")
            selection = read_cura_preview_selection(root)
            if token is None:
                quarantine = Path(tempfile.mkdtemp(prefix=".cura-retired-", dir=root))
            else:
                import uuid
                if not isinstance(token, uuid.UUID):
                    raise WorkerError("Invalid Cura removal token.")
                quarantine = root / (".cura-retired-" + str(token))
                quarantine.mkdir(mode=0o700)
            # Clear selection first so a crash cannot leave a selected missing
            # runtime. A failed rename restores the original selection.
            selected = selection is not None and selection["version"] == version
            selection_path = root / "preview-selection.json"
            try:
                if selected:
                    os.rename(selection_path, quarantine / "selection.json")
                try:
                    os.rename(root / version, quarantine / version)
                except OSError:
                    if selected:
                        os.rename(quarantine / "selection.json", selection_path)
                    raise
            except OSError:
                if not any(quarantine.iterdir()):
                    quarantine.rmdir()
                raise
            # Both directory entries must survive a power loss before the
            # caller can persist a terminal removal receipt.
            for directory in (quarantine, root):
                directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
            return quarantine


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
