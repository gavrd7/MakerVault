"""Internal installer removal journal; no public mutation endpoint yet."""
import json
import os
import tempfile
import uuid
import fcntl
import stat

from .cura_version_store import _store, _SHA, _read, retire_cura_version
from .cura_runtime_lock import CuraRuntimeBusy
from .runner import WorkerError


def _identity(root, version, receipt, token):
    root = _store(root, version)
    if not isinstance(receipt, str) or not _SHA.fullmatch(receipt):
        raise WorkerError("Invalid removal receipt.")
    if not isinstance(token, str):
        raise WorkerError("Invalid removal token.")
    try:
        parsed = uuid.UUID(token)
    except ValueError as exc:
        raise WorkerError("Invalid removal token.") from exc
    if str(parsed) != token or parsed.version != 4:
        raise WorkerError("Invalid removal token.")
    return root, parsed, {"version": version, "receipt": receipt, "token": token}


def _write(root, path, record):
    with tempfile.TemporaryDirectory(prefix=".cura-journal-", dir=root) as tmp:
        from pathlib import Path
        pending = Path(tmp) / "record.json"
        with pending.open("x", encoding="utf-8") as stream:
            json.dump(record, stream, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        pending.chmod(0o600)
        os.replace(pending, path)
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _read_status(root, version, receipt, token):
    root, _, identity = _identity(root, version, receipt, token)
    path = root / (".cura-removal-" + token + ".json")
    if not path.exists() and not path.is_symlink():
        return {**identity, "status": "unknown"}
    record = json.loads(_read(path))
    if (not isinstance(record, dict) or set(record) != {*identity, "status"}
            or any(record.get(key) != value for key, value in identity.items())
            or record.get("status") not in {"pending", "removed", "busy"}):
        raise WorkerError("Invalid removal journal.")
    return record


def request_removal(root, version, receipt, token):
    """Journal before mutation. Duplicate requests never repeat a mutation.

    Pending outcomes intentionally retain the app fence until explicit recovery.
    """
    root, parsed, identity = _identity(root, version, receipt, token)
    path = root / (".cura-removal-" + token + ".json")
    fd = os.open(root / ".removal.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "rb+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        existing = _read_status(root, version, receipt, token)
        if existing["status"] != "unknown":
            return existing
        _write(root, path, {**identity, "status": "pending"})
        try:
            retire_cura_version(root, version, receipt, token=parsed)
        except CuraRuntimeBusy:
            result = {**identity, "status": "busy"}
        else:
            result = {**identity, "status": "removed"}
        _write(root, path, result)
        return result


def removal_status(root, version, receipt, token):
    """Reconcile a completed rename after a lost acknowledgement or restart.

    Never repeat a removal or infer success from missing inventory alone.
    Lock order matches request_removal: removal lock, then publication lock.
    """
    root, _, identity = _identity(root, version, receipt, token)
    fd = os.open(root / ".removal.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "rb+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        record = _read_status(root, version, receipt, token)
        if record["status"] != "pending":
            return record
        fd = os.open(root / ".publish.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "rb+") as publication:
            fcntl.flock(publication, fcntl.LOCK_EX)
            quarantine = root / (".cura-retired-" + token)
            if quarantine.is_symlink():
                raise WorkerError("Unsafe Cura removal quarantine.")
            if not quarantine.exists():
                from .cura_version_store import read_qualified_cura_version
                _, report = read_qualified_cura_version(root, version)
                if report["source_receipt_sha256"] != receipt:
                    return record
                # No retirement directory was created; the serialized request
                # has ended and cannot replay this token after terminal status.
                result = {**identity, "status": "busy"}
                _write(root, root / (".cura-removal-" + token + ".json"), result)
                return result
            info = quarantine.stat(follow_symlinks=False)
            if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
                    or info.st_mode & 0o077):
                raise WorkerError("Unsafe Cura removal quarantine.")
            if (root / version).exists() or (root / version).is_symlink():
                from .cura_version_store import read_qualified_cura_version
                _, report = read_qualified_cura_version(root, version)
                if report["source_receipt_sha256"] != receipt:
                    return record
                if any(entry.name != "selection.json" for entry in quarantine.iterdir()):
                    return record
                saved = quarantine / "selection.json"
                selection = root / "preview-selection.json"
                if saved.exists() or saved.is_symlink():
                    expected = {"version": version, "source_receipt_sha256": receipt,
                                "candidate_only": True}
                    if json.loads(_read(saved)) != expected:
                        raise WorkerError("Invalid retired Cura selection.")
                    if not selection.exists() and not selection.is_symlink():
                        os.rename(saved, selection)
                    # Never overwrite a newer explicit selection.
                for directory in (quarantine, root):
                    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
                    try:
                        os.fsync(fd)
                    finally:
                        os.close(fd)
                result = {**identity, "status": "busy"}
                _write(root, root / (".cura-removal-" + token + ".json"), result)
                return result
            from .cura_version_store import read_qualified_cura_version
            _, report = read_qualified_cura_version(quarantine, version)
            if report["source_receipt_sha256"] != receipt:
                raise WorkerError("Retired Cura receipt mismatch.")
            for directory in (quarantine, root):
                fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            result = {**identity, "status": "removed"}
            _write(root, root / (".cura-removal-" + token + ".json"), result)
            return result


def cleanup_retired_version(root, version, receipt, token):
    """Remove only the private quarantine belonging to a terminal operation.

    The durable terminal journal is retained for future app reconciliation.
    Never follow symlinks or delete a published runtime.
    """
    import shutil

    root, _, identity = _identity(root, version, receipt, token)
    fd = os.open(root / ".removal.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "rb+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if _read_status(root, version, receipt, token)["status"] != "removed":
            raise WorkerError("Cura removal is not terminal.")
        quarantine = root / (".cura-retired-" + token)
        if not quarantine.exists() and not quarantine.is_symlink():
            return
        info = quarantine.stat(follow_symlinks=False)
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & 0o077 or not shutil.rmtree.avoids_symlink_attacks):
            raise WorkerError("Unsafe Cura cleanup quarantine.")
        if any(entry.name not in {version, "selection.json"} for entry in quarantine.iterdir()):
            raise WorkerError("Unexpected Cura quarantine contents.")
        shutil.rmtree(quarantine)
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
