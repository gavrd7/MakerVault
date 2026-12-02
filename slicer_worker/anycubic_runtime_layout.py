"""Unmodified official Anycubic DEB runtime layout discovery.

This is an inspection contract only. It never installs packages, runs vendor
maintainer scripts, launches a slicer, or adds an engine to the active store.
"""
import hashlib
from pathlib import Path
import re

VERSION = re.compile(r"^[0-9]+(?:\.[0-9]+){2,4}$")


class AnycubicRuntimeLayoutError(ValueError):
    pass


def inspect_extracted_anycubic(extracted):
    """Inspect official dpkg-deb --extract output in its private staging tree."""
    root = Path(extracted)
    if root.is_symlink() or not root.is_dir():
        raise AnycubicRuntimeLayoutError("Invalid Anycubic extraction root.")
    binary = root / "usr/bin/AnycubicSlicerNext"
    resources = root / "usr/share/AnycubicSlicerNext/resources"
    version_path = resources / "build-version.txt"
    for name, path in (("binary", binary), ("resources", resources), ("version", version_path)):
        if path.is_symlink() or not path.exists():
            raise AnycubicRuntimeLayoutError("Missing or unsafe official Anycubic " + name + ".")
        try:
            if not path.resolve(strict=True).is_relative_to(root.resolve(strict=True)):
                raise AnycubicRuntimeLayoutError("Anycubic runtime path escapes staging.")
        except OSError as exc:
            raise AnycubicRuntimeLayoutError("Invalid runtime layout.") from exc
    if not binary.is_file() or not resources.is_dir() or not version_path.is_file():
        raise AnycubicRuntimeLayoutError("Invalid official Anycubic runtime layout.")
    if binary.stat().st_size > 1024 * 1024 * 1024 or version_path.stat().st_size > 80:
        raise AnycubicRuntimeLayoutError("Unexpected official Anycubic runtime size.")
    with binary.open("rb") as stream:
        if stream.read(4) != b"\x7fELF":
            raise AnycubicRuntimeLayoutError("Expected an ELF native executable.")
    try:
        version = version_path.read_text(encoding="utf-8").strip()
    except UnicodeError as exc:
        raise AnycubicRuntimeLayoutError("Invalid runtime version encoding.") from exc
    if not VERSION.fullmatch(version):
        raise AnycubicRuntimeLayoutError("Invalid native Anycubic application version.")
    digest = hashlib.sha256()
    with binary.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    return {
        "engine": "anycubicslicernext",
        "application_version": version,
        "binary_sha256": digest.hexdigest(),
        "binary_relative": "usr/bin/AnycubicSlicerNext",
        "resources_relative": "usr/share/AnycubicSlicerNext/resources",
        "native_executable_verified": False,
        "headless_cli_verified": False,
        "worker_installation_approved": False,
    }
