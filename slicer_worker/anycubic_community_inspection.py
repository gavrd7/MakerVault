"""Static AppImage inspection for isolated community qualification only.

Do not execute the AppImage runtime, AppRun, or any extracted file.
The caller must use a disposable, resource-limited environment; this is
not a production installer or a sandbox for the SquashFS parser.
"""
import hashlib
import os
from pathlib import Path
import re
import stat
import struct
import subprocess
import tempfile

from .anycubic_community_distribution import MAX_ASSET, VERSION

MAX_FILES = 100000
MAX_EXPANDED = 2 * 1024**3


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def squashfs_offset(path):
    """Locate a type-2 AppImage payload via its ELF64 section table."""
    with Path(path).open("rb") as stream:
        header = stream.read(64)
        if (len(header) != 64 or header[:7] != b"\x7fELF\x02\x01\x01"
                or header[8:11] != b"AI\x02"
                or struct.unpack_from("<H", header, 18)[0] != 62):
            raise ValueError("Expected x86_64 type-2 AppImage")
        section_offset = struct.unpack_from("<Q", header, 40)[0]
        entry_size, count = struct.unpack_from("<HH", header, 58)
        offset = section_offset + entry_size * count
        size = os.fstat(stream.fileno()).st_size
        if entry_size != 64 or not count or not 64 <= section_offset < offset <= size - 96:
            raise ValueError("Invalid AppImage section table")
        stream.seek(offset)
        superblock = stream.read(96)
        if superblock[:4] != b"hsqs":
            raise ValueError("Missing SquashFS payload")
        used = struct.unpack_from("<Q", superblock, 40)[0]
        if not 96 <= used <= size - offset:
            raise ValueError("Invalid SquashFS payload size")
        return offset


def inspect_tree(root, expected_version):
    """Hash the native payload and reject unsafe filesystem objects."""
    root = Path(root)
    if root.is_symlink() or not root.is_dir() or not VERSION.fullmatch(expected_version):
        raise ValueError("Invalid community inspection root/version")
    root = root.resolve(strict=True)
    manifest = {}
    total = 0
    for index, path in enumerate(root.rglob("*"), 1):
        if index > MAX_FILES:
            raise ValueError("Too many extracted entries")
        info = path.lstat()
        rel = path.relative_to(root).as_posix()
        if info.st_mode & (stat.S_ISUID | stat.S_ISGID):
            raise ValueError("Privileged file in community payload")
        if stat.S_ISLNK(info.st_mode):
            link = os.readlink(path)
            if Path(link).is_absolute() or not path.resolve(strict=True).is_relative_to(root):
                raise ValueError("Escaping community payload link")
            manifest[rel] = {"link": link}
        elif stat.S_ISREG(info.st_mode):
            total += info.st_size
            if total > MAX_EXPANDED:
                raise ValueError("Expanded community payload exceeds limit")
            manifest[rel] = {"sha256": sha256_file(path), "size": info.st_size,
                             "executable": bool(info.st_mode & 0o111)}
        elif not stat.S_ISDIR(info.st_mode):
            raise ValueError("Special file in community payload")
    binary = root / "bin/AnycubicSlicerNext"
    version = root / "resources/build-version.txt"
    for path in (binary, version):
        if (path.is_symlink() or not path.is_file()
                or not path.resolve(strict=True).is_relative_to(root)):
            raise ValueError("Missing native community payload")
    if version.stat().st_size > 80 or version.read_text().strip() != expected_version:
        raise ValueError("Native version differs from release")
    with binary.open("rb") as stream:
        elf = stream.read(20)
    if (len(elf) != 20 or elf[:7] != b"\x7fELF\x02\x01\x01"
            or struct.unpack_from("<H", elf, 18)[0] != 62):
        raise ValueError("Unexpected native executable architecture")
    if any(not (root / name).is_dir() or (root / name).is_symlink()
           for name in ("bin", "lib", "resources", "resources/profiles")):
        raise ValueError("Missing native library or profile tree")
    return {"application_version": expected_version,
            "native_elf_sha256": manifest["bin/AnycubicSlicerNext"]["sha256"],
            "files": manifest, "runtime_approved": False,
            "publisher_signature_verified": False}


def inspect_appimage(package, *, expected_sha256, expected_size, expected_version):
    """Inspect an independently selected digest inside a disposable runner."""
    package = Path(package)
    if (package.is_symlink() or not package.is_file()
            or type(expected_size) is not int or not 0 < expected_size <= MAX_ASSET
            or package.stat().st_size != expected_size
            or not isinstance(expected_sha256, str)
            or not re.fullmatch(r"[a-f0-9]{64}", expected_sha256)
            or sha256_file(package) != expected_sha256):
        raise ValueError("Community archive identity mismatch")
    offset = squashfs_offset(package)
    with tempfile.TemporaryDirectory(prefix="anycubic-static-") as tmp:
        root = Path(tmp) / "payload"
        subprocess.run(
            ["/usr/bin/unsquashfs", "-no-progress", "-no-xattrs",
             "-strict-errors", "-processors", "1", "-offset", str(offset),
             "-dest", str(root), str(package.resolve(strict=True))],
            check=True, timeout=180, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"})
        report = inspect_tree(root, expected_version)
        return {**report, "archive_sha256": expected_sha256,
                "archive_size": expected_size}
