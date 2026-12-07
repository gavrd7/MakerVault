"""Cura-specific adapter around MakerVault's existing verified installer I/O.

The managed preview download is separate from the shared production engine
catalogue and active worker inventory. It reuses the installer service's already-reviewed authenticated
GitHub API cache and strict approved-redirect SHA256 downloader.
"""
import json
import os
import platform
import stat
from pathlib import Path
import re
import shutil
import tempfile

from .engine_installer_service import _request, _download
from .cura_official_distribution import CuraReleaseIdentityError, inspect_cura_official_release
from .cura_official_stage import prepare_official_cura_staging

# Intentionally not listed in SUPPORTED (the public installer catalogue).
# This is installer-internal evidence acquisition only. An administrator must
# independently provision this trusted keyring; do not download signing keys
# from the same release as the executable.
CURA_TRUSTED_KEYRING = Path("/etc/makervault/cura-official-signers.gpg")
CURA_VERSION = re.compile(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}")


def managed_cura_preview_available():
    """Only a host-provisioned trust root enables managed preview downloads."""
    keyring = CURA_TRUSTED_KEYRING
    try:
        info = keyring.stat(follow_symlinks=False)
        return (platform.system() == "Linux" and platform.machine() in ("x86_64", "AMD64")
                and keyring.resolve() == keyring
                and stat.S_ISREG(info.st_mode) and info.st_uid == 0
                and not info.st_mode & 0o022 and 0 < info.st_size <= 256 * 1024
                and os.access(keyring, os.R_OK)
                and os.access("/usr/bin/gpgv", os.X_OK))
    except OSError:
        return False



def _release_metadata(url):
    limit = 8 * 1024 * 1024
    with _request(url) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Cura release metadata exceeds limit.")
    return json.loads(data)


def list_official_cura_preview_releases():
    """Return recent versions with a signed Linux asset pair; never qualify here."""
    if not managed_cura_preview_available():
        raise ValueError("Cura preview installation is unavailable.")
    rows = _release_metadata("https://api.github.com/repos/Ultimaker/Cura/releases?per_page=30")
    if not isinstance(rows, list) or len(rows) > 30:
        raise ValueError("Invalid Cura release listing.")
    versions = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            release = inspect_cura_official_release(row, row.get("tag_name"))
        except CuraReleaseIdentityError:
            continue
        versions.add(release.version)
    return sorted(versions, key=lambda value: tuple(map(int, value.split("."))), reverse=True)


def _stage_official_cura_candidate(version, destination, *, trusted_keyring=None,
                                   restrict_native_network=False):
    """Fetch an exact official signed release through existing safe download.

    The result is a candidate staging folder ONLY. No activation, store
    identity, native feature receipt, public catalogue or worker API access.
    """
    if not isinstance(version, str) or not CURA_VERSION.fullmatch(version):
        raise ValueError("Invalid requested official Cura version.")
    upstream = (
        f"https://api.github.com/repos/Ultimaker/Cura/releases/tags/{version}"
    )
    metadata = _release_metadata(upstream)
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
        if restrict_native_network:
            # This runs on the managed install's dedicated thread after the
            # final download. The filter is permanent on that thread and
            # inherited by AppImage extraction and CuraEngine qualification.
            from .combined_service import block_worker_outbound_connections
            block_worker_outbound_connections()
        return prepare_official_cura_staging(
            version=version, appimage=appimage,
            signature=signature, trusted_keyring=keyring,
            expected_appimage_sha256=identity.image_sha256,
            destination=target,
        )
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


