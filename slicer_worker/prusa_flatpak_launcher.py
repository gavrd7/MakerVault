"""Fail-closed launch of the official Flathub Prusa application with its runtime.

The Prusa binary and GNOME runtime are downloaded and signed by Flathub,
not compiled or patched by MakerVault. Installer must publish the two
verified content trees into a version-scoped read-only-to-worker directory.

This module does not install Flatpaks, invoke nested bubblewrap/D-Bus, or
permit an arbitrary caller-provided ELF interpreter or library path.
Legacy reviewed Prusa installations continue using their native binary.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath
import re

from .prusa_flatpak_identity import APP_REF, COLLECTION, ORIGIN

PROVENANCE = "official-flatpak.json"
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+\Z")
HEX = re.compile(r"[0-9a-f]{64}\Z")
RUNTIME_REF = re.compile(r"org\.gnome\.Platform/x86_64/[0-9]+\Z")
LIBRARY_ROOTS = (
    "lib",
    "lib/x86_64-linux-gnu",
    "lib64",
)
APP_LIBRARY_ROOTS = ("lib", "lib64")
MAX_PROVENANCE_BYTES = 4096


class PrusaFlatpakLaunchError(ValueError):
    """Fixed-message refusal without revealing internal worker paths."""


def _hash_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def official_prusa_exec_prefix(binary: Path) -> list[str]:
    """Return the approved native ELF loader prefix, or legacy direct binary.

    A matching Flatpak provenance record is mandatory for the new variant.
    The command is built solely from paths underneath the installed engine
    version, never from a request or a shell fragment.
    """
    binary = Path(binary)
    if binary.name != "prusa-slicer" or binary.parent.name != "bin":
        return [str(binary)]
    if binary.parent.parent.name != "flatpak-app":
        return [str(binary)]
    installation = binary.parent.parent.parent
    meta = installation / PROVENANCE
    if meta.is_symlink() or not meta.is_file() or not 0 < meta.stat().st_size <= MAX_PROVENANCE_BYTES:
        raise PrusaFlatpakLaunchError("Official Prusa installation identity is missing.")
    try:
        identity = json.loads(meta.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        raise PrusaFlatpakLaunchError("Official Prusa installation identity is invalid.") from None
    keys = {"schema", "engine", "version", "app_ref", "app_commit",
            "runtime_ref", "runtime_commit", "origin", "collection",
            "binary_sha256", "loader_sha256", "loader_relative"}
    if (not isinstance(identity, dict) or set(identity) != keys
            or identity["schema"] != 1
            or identity["engine"] != "prusaslicer"
            or identity["version"] != installation.name
            or not VERSION.fullmatch(installation.name)
            or identity["app_ref"] != APP_REF
            or identity["origin"] != ORIGIN
            or identity["collection"] != COLLECTION
            or not isinstance(identity["runtime_ref"], str)
            or not RUNTIME_REF.fullmatch(identity["runtime_ref"])
            or any(not isinstance(identity[key], str) or HEX.fullmatch(identity[key]) is None
                   for key in ("app_commit", "runtime_commit", "binary_sha256", "loader_sha256"))):
        raise PrusaFlatpakLaunchError("Official Prusa installation identity is unapproved.")
    relative = identity["loader_relative"]
    if not isinstance(relative, str) or len(relative) > 200:
        raise PrusaFlatpakLaunchError("Official Prusa runtime interpreter is invalid.")
    parts = PurePosixPath(relative)
    if (parts.is_absolute() or not parts.parts or ".." in parts.parts
            or "." in relative.split("/") or "" in relative.split("/")
            or parts.name != "ld-linux-x86-64.so.2"):
        raise PrusaFlatpakLaunchError("Official Prusa runtime interpreter is invalid.")
    loader = installation / "flatpak-runtime" / Path(*parts.parts)
    expected_binary = installation / "flatpak-app" / "bin" / "prusa-slicer"
    try:
        root = installation.resolve(strict=True)
        if (installation.is_symlink()
                or binary != expected_binary or binary.is_symlink()
                or loader.is_symlink() or not binary.is_file() or not loader.is_file()
                or not binary.resolve(strict=True).is_relative_to(root)
                or not loader.resolve(strict=True).is_relative_to(root)
                or _hash_file(binary) != identity["binary_sha256"]
                or _hash_file(loader) != identity["loader_sha256"]):
            raise PrusaFlatpakLaunchError("Official Prusa runtime identity mismatch.")
    except (OSError, ValueError):
        raise PrusaFlatpakLaunchError("Official Prusa runtime identity mismatch.") from None
    app = installation / "flatpak-app"
    runtime = installation / "flatpak-runtime"
    libs = [str(runtime / name) for name in LIBRARY_ROOTS]
    libs.extend(str(app / name) for name in APP_LIBRARY_ROOTS)
    return [str(loader), "--library-path", ":".join(libs), str(binary)]
