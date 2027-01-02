"""Publisher-direct application assembly; not a release admission mechanism.

Only an independently reviewed app-only archive and complete normalized tree
digest may be used. Runtime and material bytes are obtained directly from the
original publishers by the existing installer role. The worker stays offline.
"""
from __future__ import annotations

from dataclasses import asdict
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tarfile
import tempfile
import urllib.request

from .prusa3_candidate_identity import CandidateReceipt, HEX, RUNTIME, sha256_file
from .prusa3_candidate_staging import _checked_members, _stage_reviewed_tree
from .prusa3_candidate_repackage import repack
from .prusa_flatpak_distribution import ensure_flathub, run_flatpak

MATDB = Path("app/resources/matdb/matdb.zip")
LOADER = Path("app/bin/ld-linux-x86-64.so.2")
MATDB_SHA = "fa50dabd7db3809ee498f30628baa2c78713b2df56575c9a41afa0c84133e9be"
MATDB_SIZE = 1392187
MATDB_URL = f"https://slicer-assets.prusa3d.com/versions/{MATDB_SHA}/matdb.zip"
MATDB_CDN = f"https://storage.googleapis.com/prusa3d-content-prod-14e8-slicer-assets/versions/{MATDB_SHA}/matdb.zip"
MAX_TREE_FILES = 60000
MAX_TREE_BYTES = 3 * 1024**3


def tree_receipt(root):
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Invalid review tree")
    items, total = {}, 0
    def fail(exc):
        raise ValueError("Incomplete Prusa 3 tree") from exc
    for base, dirs, files in os.walk(root, followlinks=False, onerror=fail):
        for name in sorted(dirs + files):
            path = Path(base) / name
            relative = path.relative_to(root).as_posix()
            mode = path.lstat().st_mode
            if len(items) >= MAX_TREE_FILES:
                raise ValueError("Prusa 3 tree exceeds file limit")
            if stat.S_ISLNK(mode):
                items[relative] = ("link", os.readlink(path))
            elif stat.S_ISDIR(mode):
                items[relative] = ("dir",)
            elif stat.S_ISREG(mode):
                size = path.stat().st_size
                total += size
                if total > MAX_TREE_BYTES:
                    raise ValueError("Prusa 3 tree exceeds size limit")
                with path.open("rb") as stream:
                    digest = hashlib.file_digest(stream, "sha256").hexdigest()
                items[relative] = ("file", bool(mode & 0o111), size, digest)
            else:
                raise ValueError("Unexpected special file in review tree")
    return items


def tree_digest(root):
    payload = json.dumps(tree_receipt(root), sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def pack_application(reference, destination, receipt):
    """Review-side deterministic app archive with no runtime, loader or matdb."""
    reference, destination = Path(reference), Path(destination)
    receipt.verify_extracted_runtime(reference)
    entries = tree_receipt(reference)
    for path, digest in ((MATDB, MATDB_SHA), (LOADER, receipt.loader_sha256)):
        matches = {name for name, value in entries.items()
                   if name.startswith("app/") and value[0] == "file" and value[-1] == digest}
        if matches != {path.as_posix()}:
            raise ValueError("Publisher payload appears at unexpected application paths")
    with destination.open("xb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as stream:
        with tarfile.open(fileobj=stream, mode="w|", format=tarfile.PAX_FORMAT) as archive:
            for name, value in sorted(entries.items()):
                if name != "app" and not name.startswith("app/"):
                    continue
                if name in {MATDB.as_posix(), LOADER.as_posix()}:
                    continue
                member = tarfile.TarInfo(name)
                if value[0] == "dir":
                    member.type, member.mode = tarfile.DIRTYPE, 0o755
                    archive.addfile(member)
                elif value[0] == "link":
                    member.type, member.mode, member.linkname = tarfile.SYMTYPE, 0o777, value[1]
                    archive.addfile(member)
                else:
                    member.size, member.mode = value[2], 0o755 if value[1] else 0o644
                    with (reference/name).open("rb") as src:
                        archive.addfile(member, src)
    digest, size = sha256_file(destination)
    return {"app_sha256": digest, "app_size": size, "tree_sha256": tree_digest(reference)}


def fetch_runtime(scratch, staging):
    """Private installer-only signed Flatpak runtime; no existing store mutation."""
    store = scratch / "publisher-store"
    store.mkdir(mode=0o700)
    ensure_flathub(store)
    ref = "org.gnome.Platform/x86_64/51"
    run_flatpak(store, ["install", "--noninteractive", "--assumeyes", "--no-related", "flathub", ref], timeout=1200)
    run_flatpak(store, ["update", "--noninteractive", "--assumeyes", "--no-related", "--commit="+RUNTIME, ref], timeout=1200)
    if (run_flatpak(store, ["info", "--show-commit", ref]).strip() != RUNTIME
            or run_flatpak(store, ["info", "--show-origin", ref]).strip() != "flathub"):
        raise ValueError("Published GNOME runtime differs from reviewed identity")
    location = Path(run_flatpak(store, ["info", "--show-location", ref]).strip()) / "files"
    if (not location.is_dir() or location.is_symlink()
            or not location.resolve(strict=True).is_relative_to(store.resolve(strict=True))):
        raise ValueError("Unsafe publisher runtime location")
    source = scratch / "runtime-input"
    source.mkdir()
    shutil.copytree(location, source / "runtime", symlinks=True)
    raw, normalized = scratch / "runtime-raw.tar.gz", scratch / "runtime-normalized.tar.gz"
    subprocess.run(["tar", "-C", str(source), "-czf", str(raw), "runtime"], check=True, timeout=300)
    repack(raw, normalized)
    with tarfile.open(normalized) as archive:
        archive.extractall(staging, filter="data")


def fetch_material(target):
    """Exact public vendor archive, no credentials and no untrusted redirect."""
    class PublisherRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if req.full_url != MATDB_URL or newurl != MATDB_CDN:
                raise ValueError("Vendor material archive redirected outside reviewed location")
            return super().redirect_request(req, fp, code, msg, headers, newurl)
    opener = urllib.request.build_opener(PublisherRedirect)
    request = urllib.request.Request(MATDB_URL, headers={"User-Agent":"MakerVault-Slicer-Installer/1"})
    total = 0
    with opener.open(request, timeout=35) as response, target.open("xb") as out:
        while data := response.read(65536):
            total += len(data)
            if total > MATDB_SIZE:
                raise ValueError("Publisher material archive exceeds reviewed size")
            out.write(data)
    if sha256_file(target) != (MATDB_SHA, MATDB_SIZE):
        raise ValueError("Publisher material archive differs from reviewed identity")


def stage_split_prusa3(store, archive, receipt, *, app_digest, app_size, full_tree_digest,
                      qualify, runtime_fetch=fetch_runtime, material_fetch=fetch_material):
    """Verify complete assembly prior to native qualification and atomic install.

    Pin inputs must come from code-owned review policy, never release metadata
    alone or a browser. No app release is currently admitted by this module.
    """
    store, archive = Path(store), Path(archive)
    if (not isinstance(receipt, CandidateReceipt) or not store.is_absolute()
            or not all(isinstance(x, str) and HEX.fullmatch(x) for x in (app_digest, full_tree_digest))
            or type(app_size) is not int or sha256_file(archive) != (app_digest, app_size)):
        raise ValueError("Application-only package is not independently reviewed")
    receipt = CandidateReceipt.parse(asdict(receipt))
    if not callable(qualify):
        raise ValueError("Native split package qualification is mandatory")

    def assemble(staging):
        with tarfile.open(archive, "r:gz") as package:
            _checked_members(package, application_only=True)
            package.extractall(staging, filter="data")
        if sha256_file(archive) != (app_digest, app_size):
            raise ValueError("Application-only package changed")
        # Verify no unexpected path can redirect the installed vendor files.
        for relative in (MATDB.parent, LOADER.parent):
            path = staging
            for part in relative.parts:
                path = path / part
                if path.is_symlink() or not path.is_dir():
                    raise ValueError("Invalid application-only resource directory")
        with tempfile.TemporaryDirectory(prefix=".prusa3-publisher-", dir=store) as temp:
            runtime_fetch(Path(temp), staging)
        material_fetch(staging / MATDB)
        if sha256_file(staging / MATDB) != (MATDB_SHA, MATDB_SIZE):
            raise ValueError("Material archive differs from reviewed identity")
        (staging/MATDB).chmod(0o644)
        matches = [p for p in (staging/"runtime").rglob(LOADER.name)
                   if not p.is_symlink() and p.is_file() and sha256_file(p)[0] == receipt.loader_sha256]
        if not matches:
            raise ValueError("Reviewed publisher loader is missing")
        shutil.copyfile(matches[0], staging/LOADER)
        (staging/LOADER).chmod(0o755)
        if tree_digest(staging) != full_tree_digest:
            raise ValueError("Reassembled Prusa 3 tree differs from reviewed identity")
        (staging/"prusa3-split-source-receipt.json").write_text(json.dumps({
            "app_sha256":app_digest, "app_size":app_size, "tree_sha256":full_tree_digest,
            "runtime_commit":RUNTIME, "matdb_sha256":MATDB_SHA,
            "reference_archive_sha256":receipt.archive_sha256},sort_keys=True),encoding="utf-8")

    return _stage_reviewed_tree(store, receipt, assemble, qualify=qualify)
