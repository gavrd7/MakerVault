"""Installer-only preparation of a signature-verified official Cura runtime.

The normal installer must independently fetch the exact stable Ultimaker/Cura
release and supply the official AppImage + .asc and a separately trusted GPG
keyring. Nothing here advertises Cura, activates it, or makes a worker job
available. A staged runtime is merely a candidate for further qualification.
"""
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from .cura_manifest_builder import build_cura_staging_manifest
from .cura_resource_manifest import create_cura_resource_manifest
from .cura_runtime_libraries import hash_staged_cura_library, staged_cura_library_names
from .cura_signature import (verify_official_cura_appimage, CuraSignatureError,
                             MAX_APPIMAGE_BYTES, MAX_SIGNATURE_BYTES)
from .cura_provenance import OFFICIAL_CURA_SIGNER, write_cura_source_receipt, _digest
from .runner import WorkerError

# Documented by the UltiMaker build server maintainer. A changed upstream
# signer requires a separate deliberate review, never automatic acceptance.
_VERSION = re.compile(r"^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$")
_DIGEST = re.compile(r"^[a-f0-9]{64}$")
MAX_EXTRACTED_FILES = 50000
MAX_EXTRACTED_BYTES = 3 * 1024 * 1024 * 1024


def _source_digest(path):
    path = Path(path)
    if not path.is_absolute() or path.is_symlink() or not path.is_file():
        raise WorkerError("Invalid staged Cura AppImage source.")
    if not 0 < path.stat().st_size <= MAX_APPIMAGE_BYTES:
        raise WorkerError("Staged Cura AppImage exceeds its bounded size.")
    digest = sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def _verify_extracted_tree(root):
    """Check bounds and symlink destinations before copying signed resources."""
    if root.is_symlink() or not root.is_dir():
        raise WorkerError("Missing extracted Cura runtime.")
    canonical = root.resolve(strict=True)
    entries = 0
    size = 0
    for item in root.rglob("*"):
        entries += 1
        if entries > MAX_EXTRACTED_FILES:
            raise WorkerError("Cura official bundle has too many entries.")
        if item.is_symlink():
            try:
                # The official AppImage may contain optional links whose
                # targets are absent from this specific distribution. They
                # must stay inside the signed tree; required runtime paths
                # are independently checked for existence and exact hashes.
                final = item.resolve(strict=False)
            except (OSError, RuntimeError):
                raise WorkerError("Cyclic Cura bundled runtime symlink.") from None
            if not final.is_relative_to(canonical):
                raise WorkerError("Cura runtime symlink escapes its verified release.")
        elif item.is_file():
            size += item.stat().st_size
            if size > MAX_EXTRACTED_BYTES:
                raise WorkerError("Cura official extracted bundle exceeds its limit.")
        elif not item.is_dir():
            raise WorkerError("Unrecognised Cura bundle file type.")
    return entries


def prepare_official_cura_staging(*, version, appimage, signature,
                                  trusted_keyring, expected_appimage_sha256,
                                  destination):
    """Prepare an immutable candidate directory from one authenticated release.

    The caller is a trusted installer—not an HTTP request. It must supply
    exact official GitHub release assets from Ultimaker/Cura. The output
    directory is created exclusively, never overwritten, never activated.
    """
    if (not isinstance(version, str) or not _VERSION.fullmatch(version)
            or not isinstance(expected_appimage_sha256, str)
            or not _DIGEST.fullmatch(expected_appimage_sha256)):
        raise WorkerError("Invalid exact official Cura version or digest.")
    target = Path(destination)
    if (not target.is_absolute() or target.name != version
            or target.is_symlink() or target.exists()
            or not target.parent.is_dir() or target.parent.is_symlink()):
        raise WorkerError("Invalid Cura staging destination.")
    source = Path(appimage)
    if _source_digest(source) != expected_appimage_sha256:
        raise WorkerError("Official Cura source SHA-256 mismatch.")
    signature_sha, signature_bytes = _digest(Path(signature), MAX_SIGNATURE_BYTES)
    if not signature_bytes:
        raise WorkerError("Empty Cura detached signature.")
    try:
        identity = verify_official_cura_appimage(
            source, signature, trusted_keyring, OFFICIAL_CURA_SIGNER,
        )
    except CuraSignatureError as exc:
        raise WorkerError("Official Cura detached signature is invalid.") from exc
    if (identity["sha256"] != expected_appimage_sha256
            or _digest(Path(signature), MAX_SIGNATURE_BYTES)[0] != signature_sha):
        raise WorkerError("Authenticated Cura AppImage bytes changed.")
    parent = target.parent
    temp = Path(tempfile.mkdtemp(prefix=".cura-verify-", dir=parent))
    try:
        image = temp / "verified.AppImage"
        shutil.copyfile(source, image)
        if _source_digest(image) != expected_appimage_sha256:
            raise WorkerError("Cura signed source changed during staging.")
        image.chmod(0o500)
        # The ELF AppImage can only execute after the detached signature has
        # succeeded, and only inside the installer's existing OS sandbox.
        try:
            completed = subprocess.run(
                [str(image), "--appimage-extract"], cwd=temp,
                env={"HOME": str(temp), "TMPDIR": str(temp),
                     "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, timeout=900, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise WorkerError("Verified Cura AppImage extraction failed.") from None
        if completed.returncode != 0:
            raise WorkerError("Verified Cura AppImage extraction failed.")
        extracted = temp / "squashfs-root"
        if extracted.is_symlink() or not extracted.is_dir():
            raise WorkerError("Verified Cura AppImage has no extractable runtime.")
        binary = extracted / "CuraEngine"
        if (binary.is_symlink() or not binary.is_file()
                or not os.access(binary, os.X_OK)):
            raise WorkerError("Verified Cura release has no native CuraEngine.")
        resources = extracted / "share" / "cura" / "resources"
        if (resources.is_symlink() or not resources.is_dir()
                or not (resources / "definitions" / "fdmprinter.def.json").is_file()):
            raise WorkerError("Cura release is missing official FDM profiles.")
        # The full signed AppImage includes desktop/UI files and links to OS
        # paths outside the package. They are NOT part of the native worker.
        # Do not relax the worker's symlink policy to admit unrelated assets:
        # build a minimal runtime from three precisely selected components.
        _verify_extracted_tree(resources)
        runtime = temp / "runtime"
        runtime.mkdir(mode=0o700)
        shutil.copy2(binary, runtime / "CuraEngine")
        (runtime / "CuraEngine").chmod(0o500)
        for lib in staged_cura_library_names(extracted):
            # hash_staged_cura_library rejects links outside the signed tree.
            # Copy their actual signed contents, not upstream symlink aliases.
            hash_staged_cura_library(extracted, lib)
            shutil.copyfile((extracted / lib).resolve(strict=True), runtime / lib)
            if hash_staged_cura_library(extracted, lib) != hash_staged_cura_library(runtime, lib):
                raise WorkerError("Copied Cura library differs from its signed release.")
        # Native printer resources must stay within their own verified subtree.
        # Materialize safe contained links into regular files/directories.
        shutil.copytree(resources, runtime / "resources", symlinks=False)
        _verify_extracted_tree(runtime / "resources")
        # Some official archives carry group-writable desktop resource modes.
        # Strip group/other writes and execution from the installer-owned
        # copies instead of weakening worker admission or altering asset bytes.
        for directory, _, files in os.walk(runtime / "resources", followlinks=False):
            parent = Path(directory)
            parent.chmod(0o700)
            for name in files:
                item = parent / name
                if item.is_symlink() or not item.is_file():
                    raise WorkerError("Cura staged resources must be regular files.")
                item.chmod(0o600)
        build_cura_staging_manifest(
            runtime, version=version, machine_id="fdmprinter",
        )
        create_cura_resource_manifest(runtime, version)
        write_cura_source_receipt(
            runtime, version=version, appimage_sha256=expected_appimage_sha256,
            signature_sha256=signature_sha,
        )
        # No activation or engine registry changes: the installer must still
        # qualify this exact release/profile family and own the final publish.
        os.rename(runtime, target)
        return target
    finally:
        shutil.rmtree(temp, ignore_errors=True)
