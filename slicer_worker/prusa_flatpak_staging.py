"""Installer-side staging of *unchanged* GPG-verified Flathub Prusa files.

The installer (UID 10002) must first ask Flatpak to download and verify
the app/runtime from the official GPG-authenticated Flathub repository.
It may then copy those immutable native publisher files into a fresh,
private engine-store staging directory. No slicer build, patch or shell
launch is performed here. The worker never downloads or modifies them.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat

from .engine_store_permissions import make_runtime_worker_readable
from .prusa_flatpak_identity import (
    APP_REF, COLLECTION, ORIGIN, parse_official_prusa_info)
from .prusa_flatpak_launcher import PROVENANCE

RUNTIME_REF = re.compile(r"runtime/org\.gnome\.Platform/x86_64/([0-9]+)\Z")
HASH = re.compile(r"[0-9a-f]{64}\Z")
MAX_INFO_BYTES = 16384
MAX_TREE_FILES = 60_000
MAX_TREE_BYTES = 3 * 1024 * 1024 * 1024


def _info_field(data: str, key: str) -> str:
    if not isinstance(data, str) or not 0 < len(data) < MAX_INFO_BYTES:
        raise ValueError("Official upstream runtime metadata is invalid.")
    values = [line.partition(":")[2].strip() for line in data.splitlines()
              if line.strip().startswith(key + ":")]
    if len(values) != 1 or not values[0]:
        raise ValueError("Official upstream runtime identity is missing.")
    return values[0]


def _publisher_runtime_info(raw: str) -> tuple[str, str]:
    ref = _info_field(raw, "Ref")
    digest = _info_field(raw, "Commit")
    if (not RUNTIME_REF.fullmatch(ref)
            or _info_field(raw, "Origin") != ORIGIN
            or _info_field(raw, "Collection") != COLLECTION
            or HASH.fullmatch(digest) is None):
        raise ValueError("Official Prusa GNOME runtime identity is unapproved.")
    return ref.removeprefix("runtime/"), digest


def _fingerprint(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _checked_upstream_tree(root: Path) -> None:
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Publisher runtime root is unsafe.")
    files, total = 0, 0

    def unreadable(exc):
        raise ValueError("Official upstream runtime tree cannot be inspected.") from exc

    visited = 0
    for folder, subdirectories, filenames in os.walk(
            root, followlinks=False, onerror=unreadable):
        visited += 1
        for name in subdirectories + filenames:
            path = Path(folder) / name
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode):
                # Flatpak bundles routinely contain self-referential /usr
                # links. Never traverse them as part of staging.
                continue
            if stat.S_ISREG(info.st_mode):
                files += 1
                total += info.st_size
            elif not stat.S_ISDIR(info.st_mode):
                raise ValueError("Official upstream runtime contains a special device.")
            if files > MAX_TREE_FILES or total > MAX_TREE_BYTES:
                raise ValueError("Official upstream runtime exceeds staging budget.")
    if not visited or not files:
        raise ValueError("Official upstream runtime source is empty.")


def stage_official_prusa(
        staging: Path, *, version: str, app_files: Path, runtime_files: Path,
        app_info: str, runtime_info: str, installed_binary: Path
) -> dict:
    """Create a fully verified, worker-readable version stage.

    `staging` must be empty and private. `installed_binary` is the
    canonical final /opt/engine-store/versions/prusaslicer/<version> path
    which the existing activation and rollback subsystem understands.
    """
    app = parse_official_prusa_info(app_info)
    runtime_ref, runtime_commit = _publisher_runtime_info(runtime_info)
    staging, app_files, runtime_files = map(Path, (staging, app_files, runtime_files))
    if (version != app.version
            or not staging.is_dir() or staging.is_symlink()
            or any(staging.iterdir())
            or app_files == runtime_files):
        raise ValueError("Official Prusa staging destination is invalid.")
    _checked_upstream_tree(app_files)
    _checked_upstream_tree(runtime_files)
    try:
        shutil.copytree(app_files, staging / "flatpak-app", symlinks=True)
        shutil.copytree(runtime_files, staging / "flatpak-runtime", symlinks=True)
        binary = staging / "flatpak-app/bin/prusa-slicer"
        runtime = staging / "flatpak-runtime"
        if binary.is_symlink() or not binary.is_file():
            raise ValueError("Official Prusa executable is missing.")
        loaders = sorted(path for path in runtime.rglob("ld-linux-x86-64.so.2")
                         if path.is_file() and not path.is_symlink())
        if len(loaders) < 1:
            raise ValueError("Official Prusa runtime interpreter is missing.")
        loader = loaders[0]
        with binary.open("rb") as source:
            if source.read(5) != bytes([127, 69, 76, 70, 2]):
                raise ValueError("Official Prusa executable is not Linux AMD64.")
        expected_binary = Path(installed_binary)
        version_root = expected_binary.parent.parent.parent
        # Engine-store root is configurable; test/staging stores need not be
        # mounted at /opt/engine-store. Bind the target to this version's
        # parent, not to any browser-controlled path or global hardcode.
        if (not expected_binary.is_absolute()
                or expected_binary != version_root / "flatpak-app/bin/prusa-slicer"
                or version_root.name != version
                or version_root.parent.name != "prusaslicer"
                or version_root.parent.parent.name != "versions"
                or not (
                    staging.parent == version_root.parent
                    or (staging.name == version and staging.parent.name == "prusaslicer"
                        and staging.parent.parent.name == "versions"))
                or version_root.is_symlink()):
            raise ValueError("Official Prusa active executable location is invalid.")
        digest = _fingerprint(binary)
        metadata = {
            "schema": 1, "engine": "prusaslicer", "version": version,
            "app_ref": APP_REF, "app_commit": app.ostree_commit,
            "runtime_ref": runtime_ref, "runtime_commit": runtime_commit,
            "origin": ORIGIN, "collection": COLLECTION,
            "binary_sha256": digest, "loader_sha256": _fingerprint(loader),
            "loader_relative": loader.relative_to(runtime).as_posix(),
        }
        (staging / PROVENANCE).write_text(
            json.dumps(metadata, separators=(",", ":"), sort_keys=True), encoding="utf-8")
        (staging / "approved-identity.json").write_text(json.dumps({
            "engine": "prusaslicer", "version": version,
            "binary": str(expected_binary), "binary_sha256": digest,
        }, separators=(",", ":"), sort_keys=True), encoding="utf-8")
        make_runtime_worker_readable(
            staging, required_executables=(
                "flatpak-app/bin/prusa-slicer",
                "flatpak-runtime/" + metadata["loader_relative"]))
        return metadata
    except Exception:
        # Caller owns atomic staging cleanup; never publish partial files.
        raise
