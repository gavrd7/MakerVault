"""Prepare a verified official Anycubic DEB into a relocatable *candidate* runtime.

No vendor code is built or rewritten. The binary and libs stay verbatim;
only the execution wrapper and resource layout are added around the package.
No network, package maintainer scripts, worker activation, or printer dispatch.
"""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from .anycubic_deb_inspection import inspect_official_deb, AnycubicDebInspectionError

from .anycubic_runtime_layout import inspect_extracted_anycubic

class AnycubicStageError(ValueError):
    pass


def _assert_safe_tree(root):
    """Reject escaping symlinks and special files before installer publication."""
    for path in root.rglob("*"):
        if path.is_symlink():
            try:
                resolved = path.resolve(strict=True)
            except (ValueError, OSError) as exc:
                raise AnycubicStageError("Broken package symlink.") from exc
            if not resolved.is_relative_to(root.resolve(strict=True)):
                raise AnycubicStageError("Package symlink escapes extracted source.")
        elif not path.is_file() and not path.is_dir():
            raise AnycubicStageError("Unexpected package filesystem object.")


def prepare_official_anycubic_candidate(extracted, destination):
    """Stage unmodified native files; caller independently verifies .deb hash."""
    source = Path(extracted)
    target = Path(destination)
    identity = inspect_extracted_anycubic(source)
    _assert_safe_tree(source)
    if target.exists() or target.is_symlink():
        raise AnycubicStageError("Candidate destination must not already exist.")
    target.mkdir(parents=False, mode=0o700)
    try:
        usr = source / "usr"
        for dirname in ("bin", "lib"):
            folder = usr / dirname
            if not folder.is_dir() or folder.is_symlink():
                raise AnycubicStageError("Required native Anycubic library tree is absent.")
        # Preserve the vendor's complete /usr runtime layout, including
        # potential future plugin/locale/icon directories. The native ELF,
        # shared libraries and manufacturer resources are never recompiled.
        # A fixed, newly created staging destination and pre-validated source
        # symlinks prevent copying package contents outside this candidate.
        shutil.copytree(usr, target, dirs_exist_ok=True, symlinks=True)
        # The native binary locates profiles through its runtime resource
        # environment rather than searching the original /usr/share prefix.
        resources = target / "share" / "AnycubicSlicerNext" / "resources"
        if not resources.is_dir() or resources.is_symlink():
            raise AnycubicStageError("Vendor resource tree was not preserved.")
        shutil.copytree(resources, target / "resources", symlinks=True)
        launcher = target / "AppRun"
        launcher.write_text("\n".join((
            "#!/bin/sh",
            "set -eu",
            'ROOT="$(dirname "$(readlink -f "$0")")"',
            'export LD_LIBRARY_PATH="$ROOT/lib:$ROOT/lib/AnycubicSlicerNext:$ROOT/lib/x86_64-linux-gnu:$ROOT/bin"',
            'export ANYCUBIC_RESOURCES_PATH="$ROOT/resources"',
            "export LC_ALL=C",
            'exec "$ROOT/bin/AnycubicSlicerNext" "$@"',
            "",
        )), encoding="utf-8")
        launcher.chmod(0o555)
        _assert_safe_tree(target)
        if not (target / "bin" / "AnycubicSlicerNext").is_file():
            raise AnycubicStageError("Native Anycubic executable was not preserved.")
        return {
            "engine": "anycubicslicernext",
            "application_version": identity["application_version"],
            "binary_sha256": identity["binary_sha256"],
            # The managed engine registry hashes the selected entrypoint,
            # while native-origin evidence hashes the original vendor ELF.
            # These are different files and must never be conflated.
            "candidate_entrypoint": str(launcher),
            "candidate_entrypoint_sha256": hashlib.sha256(launcher.read_bytes()).hexdigest(),
            "cli_verified": False,
            "activation_approved": False,
        }
    except Exception:
        shutil.rmtree(target, ignore_errors=True)
        raise

def stage_verified_official_deb(package, destination, *, expected_sha256):
    """Extract an already downloaded, independently hash-identified vendor DEB.

    This is deliberately **not** install/update approval and does not run
    maintainer hooks or any extracted executable. Production availability
    still requires signed/verified publisher catalogue and native CLI audits.
    """
    result = inspect_official_deb(package, expected_sha256=expected_sha256)
    target = Path(destination)
    if target.is_symlink() or target.exists() or not target.parent.is_dir():
        raise AnycubicStageError("An existing runtime cannot be overwritten.")
    with tempfile.TemporaryDirectory(prefix=".anycubic-deb-", dir=target.parent) as work:
        extracted = Path(work) / "extracted"
        extracted.mkdir(mode=0o700)
        try:
            operation = subprocess.run(
                ["dpkg-deb", "--extract", str(Path(package).resolve(strict=True)),
                 str(extracted)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, timeout=180, check=False,
                env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise AnycubicStageError("Bounded vendor package extraction failed.") from exc
        if operation.returncode != 0:
            raise AnycubicStageError("Vendor package extraction was rejected.")
        candidate = prepare_official_anycubic_candidate(extracted, target)
        return {
            **candidate,
            "package_version": result["version"],
            "package_sha256": result["package_sha256"],
            "publisher_signature_verified": False,
            "worker_activation_approved": False,
        }
