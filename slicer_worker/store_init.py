"""One-shot engine store migration, run before the restricted slicer."""
import os
import stat
import sys

STORE = "/opt/engine-store"
INSTALLER_UID = 10002


def initialise(path=STORE):
    # Operate on the mounted directory itself, never on descendants or links.
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        before = os.fstat(fd)
        mode = stat.S_IMODE(before.st_mode)
        # Only migrate known legacy root ownership or the current installer.
        if before.st_uid not in (0, INSTALLER_UID):
            raise PermissionError(f"Unexpected store owner UID {before.st_uid}")
        # Installer must be able to write; the worker needs read/traverse.
        desired = (mode | 0o755) & ~0o7022
        if mode != desired:
            os.fchmod(fd, desired)
        if before.st_uid != INSTALLER_UID:
            os.fchown(fd, INSTALLER_UID, -1)
        after = os.fstat(fd)
        if after.st_uid != INSTALLER_UID or stat.S_IMODE(after.st_mode) != desired:
            raise PermissionError("Filesystem did not retain requested ownership/mode")
    finally:
        os.close(fd)


def main():
    try:
        initialise()
    except OSError as exc:
        print(f"Engine store initialisation failed: {exc}. "
              "Check SLICER_ENGINE_STORAGE on the Docker host; the store must "
              "support installer UID 10002 (mapped UID for rootless Docker), "
              "owner write and worker read/traverse, without group/world write. "
              "Do not delete the store or recursively relax permissions.",
              file=sys.stderr)
        return 1
    print("Slicer engine store ready.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
