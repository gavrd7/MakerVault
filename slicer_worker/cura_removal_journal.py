"""Internal installer removal journal; no public mutation endpoint yet."""
import json
import os
import tempfile
import uuid
import fcntl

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


def removal_status(root, version, receipt, token):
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
        existing = removal_status(root, version, receipt, token)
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
