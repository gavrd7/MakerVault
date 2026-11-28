"""Prepare the mounted store without CHOWN, FOWNER or DAC_OVERRIDE.

The root-owned layout grants write access only to the dedicated installer
group. The worker has neither that primary group nor supplementary groups.
The original installer-owned layout remains supported unchanged.
"""
import errno
import os
import stat

STORE = "/opt/engine-store"
INSTALLER_UID = 10002


def initialise(path=STORE):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        before = os.fstat(fd)
        mode = stat.S_IMODE(before.st_mode)
        # Do not trust an extended ACL granting unexpected principals access.
        for attr in ("system.posix_acl_access", "system.posix_acl_default"):
            try:
                os.getxattr(fd, attr)
            except OSError as exc:
                if exc.errno not in (errno.ENODATA, errno.ENOTSUP):
                    raise
            else:
                raise PermissionError("Extended engine-store ACL requires administrator review")
        if before.st_uid == INSTALLER_UID:
            if mode & 0o7022 or mode & 0o755 != 0o755:
                raise PermissionError("Installer-owned store has unsafe or insufficient permissions")
            return
        if before.st_uid != 0:
            raise PermissionError(f"Unexpected engine-store owner UID {before.st_uid}")
        # A directory previously writable by unrelated identities is not a
        # trusted migration source; never silently bless its contents.
        if mode & 0o002 or (mode & 0o020 and before.st_gid != INSTALLER_UID):
            raise PermissionError("Legacy store is writable by an unrelated group or other users")
        if before.st_gid != INSTALLER_UID:
            groups = os.getgroups()
            try:
                os.setgroups([INSTALLER_UID])
                # Linux permits a file owner to change its group to one of
                # its own groups, even without CAP_CHOWN.
                os.fchown(fd, -1, INSTALLER_UID)
            finally:
                os.setgroups(groups)
        if mode != 0o775:
            os.fchmod(fd, 0o775)
        after = os.fstat(fd)
        if (after.st_uid, after.st_gid, stat.S_IMODE(after.st_mode)) != (0, INSTALLER_UID, 0o775):
            raise PermissionError("Filesystem did not retain the restricted installer group/mode")
    finally:
        os.close(fd)
