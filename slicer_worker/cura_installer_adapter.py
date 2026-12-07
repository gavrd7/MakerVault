"""Cura-specific adapter around MakerVault's existing verified installer I/O.

This module is intentionally NOT registered in the shared engine catalogue,
installer endpoint or active worker inventory until Cura qualification gates
are complete. It reuses the installer service's already-reviewed authenticated
GitHub API cache and strict approved-redirect SHA256 downloader.
"""
import json
from pathlib import Path
import re
import shutil
import tempfile

from .engine_installer_service import _request, _download
from .cura_official_distribution import inspect_cura_official_release
from .cura_official_stage import prepare_official_cura_staging

# Intentionally not listed in SUPPORTED (the public installer catalogue).
# This is installer-internal evidence acquisition only. An administrator must
# independently provision this trusted keyring; do not download signing keys
# from the same release as the executable.
CURA_TRUSTED_KEYRING = Path("/etc/makervault/cura-official-signers.gpg")


def _stage_official_cura_candidate(version, destination, *, trusted_keyring=None):
    """Fetch an exact official signed release through existing safe download.

    The result is a candidate staging folder ONLY. No activation, store
    identity, native feature receipt, public catalogue or worker API access.
    """
    if not isinstance(version, str) or not re.fullmatch(
            r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}", version):
        raise ValueError("Invalid requested official Cura version.")
    upstream = (
        f"https://api.github.com/repos/Ultimaker/Cura/releases/tags/{version}"
    )
    with _request(upstream) as response:
        metadata = json.loads(response.read(8 * 1024 * 1024 + 1))
    identity = inspect_cura_official_release(metadata, version)
    keyring = CURA_TRUSTED_KEYRING if trusted_keyring is None else Path(trusted_keyring)
    if (not keyring.is_absolute() or keyring.is_symlink()
            or not keyring.is_file()):
        raise ValueError("Trusted Cura signing keyring is not provisioned.")
    target = Path(destination)
    if (not target.is_absolute() or target.is_symlink() or target.exists()
            or target.name != version or not target.parent.is_dir()):
        raise ValueError("Unsafe Cura installer stage location.")
    scratch = Path(tempfile.mkdtemp(prefix=".cura-download-", dir=target.parent))
    try:
        appimage = scratch / identity.image_name
        signature = scratch / identity.signature_name
        _download({
            "bundle_url": identity.image_url,
            "asset_size": identity.image_size,
            "bundle_sha256": identity.image_sha256,
        }, appimage, lambda _: None)
        _download({
            "bundle_url": identity.signature_url,
            "asset_size": identity.signature_size,
            "bundle_sha256": identity.signature_sha256,
        }, signature, lambda _: None)
        return prepare_official_cura_staging(
            version=version, appimage=appimage,
            signature=signature, trusted_keyring=keyring,
            expected_appimage_sha256=identity.image_sha256,
            destination=target,
        )
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


