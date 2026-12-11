"""Cross-process leases on published Cura runtime directories (Linux)."""
from contextlib import contextmanager
import fcntl
import os
import stat

from .runner import WorkerError


class CuraRuntimeBusy(WorkerError):
    """Another process holds an incompatible lease on this runtime."""


@contextmanager
def cura_runtime_lease(root, version, *, owner_uid=None, exclusive=False):
    """Yield a pinned directory FD, shared by readers or exclusive for removal.

    The caller requesting removal must first hold the installer publication lock.
    After an atomic rename, an opener can hold the old inode; compare it to the
    currently published entry only after obtaining the lease. No lock files need
    to be created by the read-only worker, including for existing installations.
    """
    from .cura_version_store import _check_readonly_entry, _store

    owner_uid = os.geteuid() if owner_uid is None else owner_uid
    root = _store(root, version, owner_uid=owner_uid)
    entry = root / version
    try:
        _check_readonly_entry(root.parent, owner_uid, directory=True)
        fd = os.open(entry, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError as exc:
        raise WorkerError("The requested Cura runtime is not available.") from exc
    try:
        pinned = os.fstat(fd)
        if not stat.S_ISDIR(pinned.st_mode) or pinned.st_uid != owner_uid or pinned.st_mode & 0o022:
            raise WorkerError("Unsafe Cura runtime lease entry.")
        try:
            fcntl.flock(fd, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise CuraRuntimeBusy("This Cura runtime is in use or being removed.") from exc
        try:
            current = entry.stat(follow_symlinks=False)
        except FileNotFoundError as exc:
            raise WorkerError("The requested Cura runtime is not available.") from exc
        if not os.path.samestat(pinned, current):
            raise WorkerError("The published Cura runtime changed during admission.")
        yield fd
    finally:
        # Never LOCK_UN explicitly: the native child may hold the same open
        # description after parent death. The kernel unlocks on the last close.
        os.close(fd)
