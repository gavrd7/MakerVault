"""Version-local staging for an independently reviewed Prusa 3 source package.

No release discovery, downloading, activation or admission occurs here.
Call only from the trusted installer with a separately pinned receipt and
archive digest, under the existing serialized engine-store operation lock.
"""
from dataclasses import asdict
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import shutil
import tarfile
import tempfile

from .engine_store_permissions import make_runtime_worker_readable
from .engine_store_lifecycle import IDENTITY
from .prusa3_candidate_identity import CandidateReceipt, VERSION

BINARY = "app/bin/slic3r-app-launcher"
LOADER = "app/bin/ld-linux-x86-64.so.2"
PROVENANCE = "prusa3-source-receipt.json"
MAX_MEMBERS = 60_000
MAX_EXPANDED = 3 * 1024**3


def _checked_members(package, *, application_only=False):
    """Validate archive layout before writing; tar's data filter also checks links."""
    members, expanded = {}, 0
    for member in package:
        path = PurePosixPath(member.name)
        if (not path.parts or path.is_absolute() or ".." in path.parts
                or path.parts[0] not in ({"app"} if application_only else {"app", "runtime"})
                or path.as_posix() != member.name or member.name in members
                or not (member.isdir() or member.isfile() or member.issym() or member.islnk())):
            raise ValueError("Invalid Prusa 3 package member.")
        if member.isfile():
            expanded += member.size
        if len(members) >= MAX_MEMBERS or expanded > MAX_EXPANDED:
            raise ValueError("Prusa 3 archive exceeds staging budget.")
        if member.issym() or member.islnk():
            link = member.linkname
            target = posixpath.normpath(
                posixpath.join(str(path.parent), link) if member.issym() else link)
            if (not link or link.startswith("/") or target.split("/", 1)[0] not in {"app", "runtime"}):
                raise ValueError("Prusa 3 archive link escapes runtime.")
            if member.islnk() and members.get(target) not in {"file", "hardlink"}:
                raise ValueError("Prusa 3 hardlink target is invalid.")
        members[member.name] = ("directory" if member.isdir() else "file" if member.isfile()
                               else "hardlink" if member.islnk() else "symlink")
    for name in members:
        for parent in PurePosixPath(name).parents:
            if parent.as_posix() == ".":
                break
            if members.get(parent.as_posix()) not in {None, "directory"}:
                raise ValueError("Prusa 3 archive writes beneath a non-directory.")
    required = (BINARY,) if application_only else (BINARY, LOADER)
    if any(members.get(name) != "file" for name in required):
        raise ValueError("Prusa 3 native files are missing.")
    if application_only and any(name in members for name in (LOADER, "app/resources/matdb/matdb.zip")):
        raise ValueError("Application-only package includes publisher payload.")


def stage_reviewed_prusa3(store, archive, receipt, *, approved_digest, qualify=None):
    """Publish an inactive version atomically; leave active/previous untouched.

    The archive must be private to the installer; the receipt and digest must
    originate from independently reviewed release metadata, never the browser.
    The caller is responsible for native qualification before admission.
    """
    store, archive = Path(store), Path(archive)
    if not isinstance(receipt, CandidateReceipt) or not store.is_absolute():
        raise ValueError("Reviewed Prusa 3 install identity required.")
    receipt = CandidateReceipt.parse(asdict(receipt))
    receipt.verify_archive(archive, approved_digest=approved_digest)
    def assemble(staging):
        with tarfile.open(archive, "r:gz") as package:
            _checked_members(package)
            package.extractall(staging, filter="data")
        receipt.verify_archive(archive, approved_digest=approved_digest)
    return _stage_reviewed_tree(store, receipt, assemble, qualify=qualify)


def _stage_reviewed_tree(store, receipt, assemble, *, qualify=None):
    """Publish only a locally verified complete tree under the existing store lock."""
    base = store / "versions" / "prusaslicer"
    for directory in (store, store / "versions", base):
        if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
            raise ValueError("Invalid Prusa 3 engine store.")
        directory.mkdir(exist_ok=True)
    target = base / VERSION
    if target.exists() or target.is_symlink():
        raise ValueError("Prusa 3 version already installed.")
    staging = Path(tempfile.mkdtemp(prefix=".prusa3-stage-", dir=base))
    try:
        assemble(staging)
        receipt.verify_extracted_runtime(staging)
        (staging / PROVENANCE).write_text(json.dumps(asdict(receipt), sort_keys=True), encoding="utf-8")
        (staging / IDENTITY).write_text(json.dumps({
            "engine": "prusaslicer", "version": VERSION,
            "binary": str(target / BINARY), "binary_sha256": receipt.binary_sha256,
        }, sort_keys=True), encoding="utf-8")
        make_runtime_worker_readable(staging, required_executables=(BINARY, LOADER))
        if qualify is not None:
            qualify(staging)
        if target.exists() or target.is_symlink():
            raise ValueError("Prusa 3 version already installed.")
        os.rename(staging, target)
        return target
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def reviewed_prusa3_exec_prefix(binary, receipt, *, approved_digest):
    """Construct only the exact version-local loader command for a reviewed runtime."""
    binary = Path(binary)
    root = binary.parent.parent.parent
    receipt = CandidateReceipt.parse(asdict(receipt))
    if (binary != root / BINARY or root.name != VERSION or root.parent.name != "prusaslicer"
            or root.parent.parent.name != "versions"
            or receipt.archive_sha256 != approved_digest):
        raise ValueError("Unapproved Prusa 3 runtime.")
    receipt.verify_extracted_runtime(root)
    provenance = root / PROVENANCE
    if (provenance.is_symlink() or not provenance.is_file() or provenance.stat().st_size > 4096
            or CandidateReceipt.parse(json.loads(provenance.read_text(encoding="utf-8"))) != receipt):
        raise ValueError("Prusa 3 installed receipt does not match reviewed identity.")
    runtime, app = root / "runtime", root / "app"
    if runtime.is_symlink() or not runtime.is_dir():
        raise ValueError("Prusa 3 runtime directory is invalid.")
    libs = [runtime / "lib", runtime / "lib/x86_64-linux-gnu", runtime / "lib64",
            app / "lib", app / "lib64"]
    return [str(root / LOADER), "--library-path", ":".join(map(str, libs)), str(binary)]
