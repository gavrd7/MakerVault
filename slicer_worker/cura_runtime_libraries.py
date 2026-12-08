"""Exact hash admission for libraries shipped inside a reviewed Cura AppImage.

The host's ELF loader is supplied by MakerVault's pinned container OS; Cura's
own application libraries are read from one signed, installer-owned release
tree. The official package uses benign relative symlink aliases; only targets
contained in the same staged root may be followed.

This module does not authenticate downloads. The trusted installer must first
verify the official AppImage detached signature.
"""
from hashlib import sha256
from pathlib import Path
import os
import re

from .runner import WorkerError

SYSTEM_LOADER = Path("/lib64/ld-linux-x86-64.so.2")
REQUIRED_LIBRARIES = (
    "libArcus.so",
    "libcrypto.so.3",
    "libpolyclipping.so.22",
    "libssl.so.3",
    "libtbb.so.12",
    # The signed TBB proxy has a transitive DT_NEEDED dependency.
    "libtbbmalloc.so.2",
    "libtbbmalloc_proxy.so.2",
)
# Official 5.13 routes formula evaluation without a separate shared object;
# newer bundles ship one. Never stage a host copy or an out-of-tree path;
# when shipped it is pinned exactly like the common libraries.
_OPTIONAL_LIBRARY = "libcura-formulae-engine.so"
APPROVED_LIBRARIES = (*REQUIRED_LIBRARIES, _OPTIONAL_LIBRARY)
_SHA = re.compile(r"^[a-f0-9]{64}$")
_MAX_LIB_BYTES = 128 * 1024 * 1024


def hash_staged_cura_library(root, name):
    if (not isinstance(name, str) or name not in APPROVED_LIBRARIES
            or not isinstance(root, Path) or not root.is_absolute()
            or root.is_symlink() or not root.is_dir()):
        raise WorkerError("Invalid Cura staged shared-library identity.")
    source = root / name
    try:
        resolved_root = root.resolve(strict=True)
        resolved = source.resolve(strict=True)
        if (not resolved.is_relative_to(resolved_root) or not resolved.is_file()
                or not 0 < resolved.stat().st_size <= _MAX_LIB_BYTES):
            raise WorkerError("Cura shared library is absent or escapes its release tree.")
        digest = sha256()
        with resolved.open("rb") as stream:
            while block := stream.read(1024 * 1024):
                digest.update(block)
        return digest.hexdigest()
    except (OSError, RuntimeError):
        raise WorkerError("Cura shared library is missing or unsafe.") from None


def staged_cura_library_names(root):
    versioned_library = Path(root) / _OPTIONAL_LIBRARY
    return APPROVED_LIBRARIES if versioned_library.exists() or versioned_library.is_symlink() else REQUIRED_LIBRARIES


def valid_cura_library_manifest_names(names):
    return set(names) in (set(REQUIRED_LIBRARIES), set(APPROVED_LIBRARIES))


def verify_staged_cura_libraries(root, expected_hashes):
    if (not isinstance(expected_hashes, dict)
            or set(expected_hashes) != set(staged_cura_library_names(root))):
        raise WorkerError("Incomplete Cura signed library manifest.")
    for name, digest in expected_hashes.items():
        if not isinstance(digest, str) or not _SHA.fullmatch(digest):
            raise WorkerError("Invalid Cura library digest.")
        if hash_staged_cura_library(Path(root), name) != digest:
            raise WorkerError("Cura signed library digest mismatch.")
    if (not SYSTEM_LOADER.is_file() or not os.access(SYSTEM_LOADER, os.X_OK)):
        raise WorkerError("The pinned worker OS loader is not available.")
    return (str(SYSTEM_LOADER), "--library-path", str(root))
