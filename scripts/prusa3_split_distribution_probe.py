"""Review-only comparison of publisher-direct runtime and data assembly.

Run solely after the full exact compact candidate has been verified. This
does not define an installer source or approve a different release archive.
"""
from pathlib import Path
import hashlib
import os
import shutil
import stat
import sys

from slicer_worker.prusa3_candidate_identity import sha256_file
from slicer_worker.prusa3_worker_contract import REVIEWED

MATDB = Path("app/resources/matdb/matdb.zip")
LOADER = Path("app/bin/ld-linux-x86-64.so.2")
MATDB_SHA = "fa50dabd7db3809ee498f30628baa2c78713b2df56575c9a41afa0c84133e9be"


def tree_receipt(root):
    """Compare every file, directory, link target and normalized execute bit."""
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Invalid review tree")
    items = {}
    for base, dirs, files in os.walk(root, followlinks=False):
        for name in sorted(dirs + files):
            path = Path(base) / name
            relative = path.relative_to(root).as_posix()
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode):
                items[relative] = ("link", os.readlink(path))
            elif stat.S_ISDIR(mode):
                items[relative] = ("dir",)
            elif stat.S_ISREG(mode):
                with path.open("rb") as stream:
                    digest = hashlib.file_digest(stream, "sha256").hexdigest()
                items[relative] = ("file", bool(mode & 0o111), path.stat().st_size, digest)
            else:
                raise ValueError("Unexpected special file in review tree")
    return items


def assemble(reference, runtime, matdb, destination):
    reference, runtime, matdb, destination = map(Path, (reference, runtime, matdb, destination))
    if destination.exists() or destination.is_symlink():
        raise ValueError("Review destination exists")
    REVIEWED.verify_extracted_runtime(reference)
    if sha256_file(reference / MATDB)[0] != MATDB_SHA or sha256_file(matdb)[0] != MATDB_SHA:
        raise ValueError("Publisher material database differs from reviewed data")
    if tree_receipt(reference / "runtime") != tree_receipt(runtime):
        raise ValueError("Publisher runtime tree differs from reviewed normalized runtime")
    loaders = [p for p in runtime.rglob(LOADER.name) if not p.is_symlink() and p.is_file()
               and sha256_file(p)[0] == REVIEWED.loader_sha256]
    if not loaders:
        raise ValueError("Publisher loader differs from reviewed data")

    app_inventory = tree_receipt(reference / "app")
    for expected, digest in ((MATDB, MATDB_SHA), (LOADER, REVIEWED.loader_sha256)):
        matches = {name for name, entry in app_inventory.items()
                   if entry[0] == "file" and entry[-1] == digest}
        if matches != {expected.relative_to("app").as_posix()}:
            raise ValueError("Publisher payload appears at unexpected application paths")

    def exclude(path, names):
        directory = Path(path).relative_to(reference)
        return {name for name in names if directory / name in {MATDB, LOADER}}

    destination.mkdir()
    shutil.copytree(reference / "app", destination / "app", symlinks=True, ignore=exclude)
    shutil.copytree(runtime, destination / "runtime", symlinks=True)
    shutil.copyfile(matdb, destination / MATDB)
    shutil.copyfile(loaders[0], destination / LOADER)
    (destination / MATDB).chmod((reference / MATDB).stat().st_mode & 0o777)
    (destination / LOADER).chmod(0o755)
    REVIEWED.verify_extracted_runtime(destination)
    old, new = tree_receipt(reference), tree_receipt(destination)
    if old != new:
        raise ValueError("Reassembled distribution differs from reviewed tree")
    print("Publisher-direct runtime, loader and material data matched all",
          len(old), "normalized paths/file identities; review only.")


if __name__ == "__main__":
    if len(sys.argv) != 5:
        raise SystemExit("Usage: probe VERIFIED_STAGE NORMALIZED_RUNTIME MATDB OUTPUT")
    assemble(*sys.argv[1:])
