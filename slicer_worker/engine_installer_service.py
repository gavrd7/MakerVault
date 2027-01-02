"""Restricted, opt-in multi-engine installation service.

Not part of Django or the slice worker. Runs in an isolated container with a
single writable engine-store volume, no Docker socket, no app database/media,
and bounded CPU/RAM/PIDs. Only predeclared official GitHub repositories are
queried, and the GitHub release API SHA-256 digest is mandatory.

No arbitrary paths, URLs, archives, commands or arguments come from clients.
"""
import errno
import hashlib
import io
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile
from threading import Lock, Thread
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from .engine_store_admin import (
    _manifest, _write, _sha256, seed_bundled_orca, activate,
    EXPECTED_ORCA_SHA, APPROVAL_VERSION, rollback as rollback_store,
)
from .engine_store_lifecycle import installed_versions, activate_installed, uninstall_engine, preserve_active_identities, IDENTITY
from .engine_registry import SUPPORTED as INSTALLED_ENGINE_TYPES, BAMBU_VERSION, BAMBU_RUNTIME_SHA256
from .engine_update_policy import automatically_activate_installed_engine
from .engine_compatibility_qualification import (
    qualification_record, write_qualification, installed_qualification_reports,
)
from .engine_store_permissions import make_runtime_worker_readable
from .prusa_flatpak_distribution import (
    discover_official_prusa, discover_official_prusa_versions,
    ensure_flathub, run_flatpak, installed_official_prusa)
from .prusa_flatpak_identity import parse_official_prusa_info
from .prusa_flatpak_staging import stage_official_prusa
from .prusa_flatpak_native_acceptance import verify_official_prusa_native
from .anycubic_official_distribution import (
    discover_official_anycubic_versions, download_official_anycubic_deb,
    copy_verified_official_anycubic_cache,
    save_official_anycubic_release_snapshot,
    load_official_anycubic_release_snapshot,
)
from .anycubic_community_distribution import discover_community_anycubic_candidates
from .anycubic_community_policy import eligible_community_candidates, verify_community_release
from .anycubic_community_inspection import stage_community_candidate
from .anycubic_community_review import reviewed_community_offline_receipt
from .anycubic_native_staging import stage_verified_official_deb
from .anycubic_display_runtime import (
    anycubic_display_command, anycubic_display_environment,
)

STORE = Path(os.environ.get("SLICER_ENGINE_STORE", "/opt/engine-store"))
TOKEN = os.environ.get("SLICER_INSTALLER_TOKEN", "")
SUPPORTED = {"crealityprint": "CrealityOfficial/CrealityPrint",
             "orcaslicer": "OrcaSlicer/OrcaSlicer"}
SUPPORTED["bambustudio"] = "bambulab/BambuStudio"
# Official PrusaSlicer Linux binary and GNOME dependencies are distributed
# through GPG-authenticated Flathub; only Orca uses a MakerVault-built binary.
SUPPORTED["prusaslicer"] = "prusa3d/PrusaSlicer"
SUPPORTED["snapmakerorca"] = "Snapmaker/OrcaSlicer"
SUPPORTED["elegooslicer"] = "elegooofficial/ElegooSlicer"
SUPPORTED["anycubicslicernext"] = "ANYCUBIC-3D/AnycubicSlicerNext"
# Exact official Elegoo Linux v1.5.3.5 release identity: verified from
# the publisher's GitHub release metadata. Native slicing qualification
# remains a separate gate, not implied by the asset's published checksum.
ELEGOO_VERSION = "1.5.3.5"
ELEGOO_ASSET = "ElegooSlicer_Linux_V1.5.3.5.AppImage"
ELEGOO_SHA256 = "7b3b3f08e0d0d51bb472c85865d1be9b0c28385423daba1cb0c3b225d0101afc"
ELEGOO_SIZE = 153942520
# Official Snapmaker Orca v2.4.1 Linux Ubuntu 24.04 x86_64 AppImage.
# Immutable release digest (GitHub release asset SHA-256, not a source build).
SNAPMAKER_VERSION = "2.4.1"
SNAPMAKER_ASSET = "Snapmaker_Orca_Linux_AppImage_Ubuntu2404_V2.4.1.AppImage"
SNAPMAKER_SHA256 = "2b5117e22d04a3a27bcdfc5a873c55d28ff3b7ce9721946de1f134fa97d2cc06"
SNAPMAKER_SIZE = 137423352
# Publisher changed the Ubuntu AppImage name in 2.4.3. Keep both reviewed
# releases and bind the new exact asset identity, including its size.
SNAPMAKER_243_VERSION = "2.4.3"
SNAPMAKER_243_ASSET = "Snapmaker_Orca_Linux_ubuntu_V2.4.3_x86_64.AppImage"
SNAPMAKER_243_SHA256 = "6d87682e140862ebbcbb223d7854f3cc5919ba57d73f12ceeb57668d21407d94"
SNAPMAKER_243_SIZE = 137730552
SNAPMAKER_242_ASSET = "Snapmaker_Orca_Linux_ubuntu_2404_V2.4.2.AppImage"
SNAPMAKER_242_SHA256 = "aa0a0fd603f8070911edd6346dafc388daf75e1d3fe08cff8f8c910e36f07b58"
SNAPMAKER_242_SIZE = 137746936
SNAPMAKER_BETA_ASSET = "Snapmaker_Orca_linux_x86_x64_AppImage_Ubuntu2404_v2.5.0-beta.AppImage"
SNAPMAKER_BETA_SHA256 = "263a0e99dc0389733a9bb4041122d03a9be534e2641195df2f2ffa700f57298e"
SNAPMAKER_BETA_SIZE = 143628792
SNAPMAKER_RELEASE_VERSION = re.compile(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}(?:-(?:alpha|beta|rc)(?:[.-]?[0-9]{1,4})?)?")
SNAPMAKER_REVIEWED_IDENTITIES = {
    "2.4.1": (SNAPMAKER_ASSET, SNAPMAKER_SHA256, SNAPMAKER_SIZE),
    "2.4.2": (SNAPMAKER_242_ASSET, SNAPMAKER_242_SHA256, SNAPMAKER_242_SIZE),
    "2.4.3": (SNAPMAKER_243_ASSET, SNAPMAKER_243_SHA256, SNAPMAKER_243_SIZE),
    "2.5.0-beta": (SNAPMAKER_BETA_ASSET, SNAPMAKER_BETA_SHA256, SNAPMAKER_BETA_SIZE),
}
# The official v2.4.1 U1 native STL fixture now passes through the
# extracted AppRun AND MakerVault's existing Orca worker (real extrusion G-code).
# The process preset receives the printer's exact nozzle vector transiently;
# production startup must use the same Snapmaker-only adapter. This approves
# runtime installation, NOT multi-tool firmware submission or feature parity.
SNAPMAKER_NATIVE_VERIFIED = True
BAMBU_APPIMAGE_SHA256 = "668dabb1be53c758189ed6bc89935285dea5e0af46216546b1bafd6882e9aff0"
BAMBU_ASSET = "BambuStudio_ubu24-v02.09.01.70-20261103183404.AppImage"

# Orca 2.5.0 is NOT compatible with the native Creality K2 profile as
# published upstream: the profile asks for 30 mm cut retraction while the
# official executable caps it at 18 mm. Never substitute the stock AppImage
# for the independently reviewed, source-patched MakerVault build.
# 2.4.2 is an upstream-only version, with NO K2 compatibility approval.
# Stock 2.5.5 includes the upstream CLI cut-retraction and Arachne fixes.
# Keep older patched versions separate; never relabel an upstream build.
ORCA_255_VERSION = "2.5.5"
ORCA_255_SHA256 = "9b54233d2d9bea7f670a5a80db4b4c27c8368e9f07950832caf476ea811586d6"
ORCA_255_ASSET = "OrcaSlicer_Linux_AppImage_Ubuntu2404_V2.5.5.AppImage"
ORCA_255_SIZE = 202275320
APPROVED_ORCA = {
    "2.4.2": "d12fb8c8eac1aecd2dfb6377acd48f994f8fa439ed5292fa532dd82880f029fd",
    ORCA_255_VERSION: ORCA_255_SHA256,
}
REVIEWED_ORCA_VERSION = "2.5.0"
REVIEWED_ORCA_SHA256 = EXPECTED_ORCA_SHA
REVIEWED_ORCA_253_VERSION = "2.5.3"
REVIEWED_ORCA_253_SHA256 = "ca5d61cafa9a640856797b35235ec774e2c6c03493de8e2ec48a4c28ee83d38b"
REVIEWED_ORCA_253_TAG = "orcaslicer-2.5.3-mv1"
REVIEWED_ORCA_253_ASSET = "OrcaSlicer_Linux_V2.5.3_MakerVault.AppImage"
REVIEWED_ORCA_254_VERSION = "2.5.4"
REVIEWED_ORCA_254_SHA256 = "1e4c69aa2f3a18b601a289616df93a996cc863535896d54d0d750ab98c21555f"
REVIEWED_ORCA_254_TAG = "orcaslicer-2.5.4-mv1"
REVIEWED_ORCA_254_ASSET = "OrcaSlicer_Linux_V2.5.4_MakerVault.AppImage"
REVIEWED_ORCA_DOWNLOADS = {
    REVIEWED_ORCA_253_VERSION: (REVIEWED_ORCA_253_TAG, REVIEWED_ORCA_253_ASSET, REVIEWED_ORCA_253_SHA256),
    REVIEWED_ORCA_254_VERSION: (REVIEWED_ORCA_254_TAG, REVIEWED_ORCA_254_ASSET, REVIEWED_ORCA_254_SHA256),
}
# This is the independently compiled, K1/K2/two-tool tested MakerVault
# candidate, NOT the unpatched official OrcaSlicer 2.5.3 AppImage.
# Only an explicitly published, digest-matched MakerVault release is listed.

# Dockerfile.generic is based on the exact approved, immutable reviewed
# Orca bootstrap image. The installer runs from that image too: reinstallation
# copies its own bundled AppImage after checking the audited checksum.
# Do not depend on expiring Actions artifacts or an unneeded Github release.
REVIEWED_ORCA_SOURCE = Path("/opt/engines/orcaslicer.AppImage")
REVIEWED_ORCA_APPDIR = Path("/opt/engines/squashfs-root")


def _reviewed_orca_release():
    """Offer reviewed 2.5.0 only when the embedded source passes SHA-256."""
    if (REVIEWED_ORCA_SOURCE.is_symlink() or not REVIEWED_ORCA_SOURCE.is_file()
            or REVIEWED_ORCA_APPDIR.is_symlink()
            or not (REVIEWED_ORCA_APPDIR / "AppRun").is_file()):
        return None
    try:
        if _sha256(REVIEWED_ORCA_SOURCE) != REVIEWED_ORCA_SHA256:
            return None
    except OSError:
        return None
    return {
        "engine": "orcaslicer", "version": REVIEWED_ORCA_VERSION,
        "bundle_sha256": REVIEWED_ORCA_SHA256,
        "bundle_url": None, "binary_sha256": REVIEWED_ORCA_SHA256,
        "architecture": "linux/amd64",
        "notes": "MakerVault-reviewed OrcaSlicer 2.5.0 (K2 30 mm compatible)",
        "asset_size": REVIEWED_ORCA_SOURCE.stat().st_size,
        "source": "bundled-reviewed-image",
    }

MAX_BYTES = 650 * 1024 * 1024
PRERELEASE_SUFFIX = r"(?:-(?:alpha|beta|rc)(?:[.-]?[0-9]{1,4})?)?"
VERSION = re.compile(r"^v?([0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}" + PRERELEASE_SUFFIX + r")$")
BAMBU_RELEASE_VERSION = re.compile(r"[0-9]{2}\.[0-9]{2}\.[0-9]{2}\.[0-9]{2}")
ELEGOO_RELEASE_VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+")
HEX = re.compile(r"^[a-f0-9]{64}$")
OPERATIONS = {}
LOCK = Lock()
MAX_OPERATIONS = 50
RELEASE_CACHE = {"time": 0.0, "items": []}
RELEASE_CACHE_SECONDS = 60 * 60
# Explicit refresh is bounded globally and still respects upstream backoff.
LAST_FORCED_REFRESH = 0.0
FORCED_METADATA_AFTER = 0.0
RELEASE_FAILURE_CACHE_SECONDS = 15 * 60
# A missing asset can outlive cached publisher metadata or be re-uploaded.
# Temporarily suppress only its exact approved identity, never its installed
# runtime or a legitimate replacement digest.
MISSING_DOWNLOADS = {}
MISSING_DOWNLOAD_SECONDS = RELEASE_FAILURE_CACHE_SECONDS
MAX_MISSING_DOWNLOADS = 100
APPIMAGE_EXTRACTION_TIMEOUT = 900
ENGINE_CLI_TIMEOUT = 180
CATALOGUE_REFRESH_LOCK = Lock()
GITHUB_METADATA_LOCK = Lock()
# Serialize the entire private Flatpak transaction, including staging and cleanup.
PRUSA_FLATPAK_LOCK = Lock()
CATALOGUE_HTTP_LOCK = Lock()
CATALOGUE_REFRESHING = False
CATALOGUE_PARTIAL = []
CATALOGUE_REFRESH_FAILED = False
GITHUB_RETRY_AT = 0.0
CATALOGUE_RECOVERY_INTERVAL = 30
OPERATION_FILE = STORE / "installer-operations.json"
LOGGER = logging.getLogger("makervault.slicer.installer")


def _persist_operations():
    """Atomic restart-safe status journal, accessible to installer only."""
    temp = OPERATION_FILE.parent / (".operations-" + uuid.uuid4().hex + ".tmp")
    try:
        with temp.open("x", encoding="utf-8") as handle:
            json.dump(list(OPERATIONS.values())[-MAX_OPERATIONS:], handle,
                      separators=(",", ":"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, OPERATION_FILE)
    finally:
        if temp.exists():
            temp.unlink()


def _restore_operations():
    if OPERATION_FILE.is_symlink() or not OPERATION_FILE.exists():
        return
    if OPERATION_FILE.stat().st_size > 128000:
        raise ValueError("Installer operation journal is oversized.")
    records = json.loads(OPERATION_FILE.read_text(encoding="utf-8"))
    if not isinstance(records, list):
        raise ValueError("Invalid installer operation journal.")
    with LOCK:
        for row in records[-MAX_OPERATIONS:]:
            try:
                operation_id = str(uuid.UUID(row["id"]))
            except (KeyError, ValueError, TypeError):
                continue
            if (row.get("engine") not in SUPPORTED and not (
                    row.get("engine") == "cura" and row.get("action") == "install"
                )) or not isinstance(row.get("version"), str):
                continue
            restored = {key: row.get(key) for key in (
                "id", "engine", "version", "action", "status",
                "progress", "message", "binary_sha256",
            ) if key in row}
            if restored.get("status") not in {"completed", "failed"}:
                restored.update(status="failed", progress=0,
                                message="Installer restarted before completion; retry installation.")
            OPERATIONS[operation_id] = restored
        _persist_operations()
ALLOWED_DOWNLOAD_HOSTS = {"github.com", "release-assets.githubusercontent.com",
                          "objects.githubusercontent.com"}


GITHUB_TOKEN_MAGIC = b"MVGH1"


def _github_token_cipher():
    # Domain-separated key from the existing high-entropy installer secret,
    # which is supplied separately from the persistent engine volume.
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if len(TOKEN) < 32:
        raise ValueError("Installer encryption key is unavailable.")
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
               info=b"MakerVault/installer/github-token/v1").derive(TOKEN.encode("utf-8"))
    return AESGCM(key)


def _github_token():
    configured = os.environ.get("MAKERVAULT_GITHUB_TOKEN", "").strip()
    if configured:
        return configured
    path = STORE / ".github-api-token"
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
            return ""
        if path.stat().st_size > 512:
            return ""
        raw = path.read_bytes()
        if not raw.startswith(GITHUB_TOKEN_MAGIC):
            return ""
        offset = len(GITHUB_TOKEN_MAGIC)
        value = _github_token_cipher().decrypt(
            raw[offset:offset + 12], raw[offset + 12:], GITHUB_TOKEN_MAGIC).decode("ascii")
        return value if re.fullmatch(r"[A-Za-z0-9_]{20,255}", value) else ""
    except Exception:
        # Never disclose credential material, including decryption failures.
        return ""


def _set_github_token(value):
    global GITHUB_RETRY_AT
    if os.environ.get("MAKERVAULT_GITHUB_TOKEN", "").strip():
        raise ValueError("GitHub token is managed by the server environment.")
    if not isinstance(value, str) or (value and not re.fullmatch(r"[A-Za-z0-9_]{20,255}", value)):
        raise ValueError("Invalid GitHub token format.")
    # Serialize with GitHub requests, not the potentially slow Prusa history.
    with GITHUB_METADATA_LOCK:
        path = STORE / ".github-api-token"
        if value:
            nonce = os.urandom(12)
            encrypted = GITHUB_TOKEN_MAGIC + nonce + _github_token_cipher().encrypt(
                nonce, value.encode("ascii"), GITHUB_TOKEN_MAGIC)
            with tempfile.NamedTemporaryFile(dir=STORE, delete=False) as handle:
                temp = Path(handle.name)
                try:
                    handle.write(encrypted)
                    handle.flush()
                    os.fsync(handle.fileno())
                    os.replace(temp, path)
                finally:
                    temp.unlink(missing_ok=True)
        else:
            path.unlink(missing_ok=True)
        GITHUB_RETRY_AT = 0
        with LOCK:
            RELEASE_CACHE["time"] = 0
            RELEASE_CACHE["retry_at"] = 0


def _discard_legacy_plaintext_github_token():
    # Earlier draft builds stored plaintext. Do not retain or migrate it
    # silently; an administrator can re-enter it using encrypted storage.
    path = STORE / ".github-api-token"
    if path.is_symlink() or not path.is_file():
        return
    with path.open("rb") as handle:
        prefix = handle.read(len(GITHUB_TOKEN_MAGIC))
    if prefix != GITHUB_TOKEN_MAGIC:
        path.unlink()
        LOGGER.warning("Removed obsolete unencrypted GitHub credential; re-enter it if needed.")


def _upstream_request(url, *, timeout=12):
    global GITHUB_RETRY_AT
    parsed = urllib.parse.urlsplit(url)
    github_api = parsed.scheme == "https" and parsed.netloc == "api.github.com"
    token = _github_token() if github_api else ""
    if github_api and time.time() < GITHUB_RETRY_AT:
        raise urllib.error.URLError("GitHub API rate limit backoff")
    for credential in ([token, ""] if token else [""]):
        req = urllib.request.Request(url, headers={
            "User-Agent": "MakerVault-Slicer-Installer/1",
            "Accept": "application/vnd.github+json",
        })
        if credential:
            req.add_unredirected_header("Authorization", "Bearer " + credential)
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as exc:
            if credential and exc.code == 401:
                exc.close()
                LOGGER.warning("GitHub credential rejected; retrying anonymously.")
                continue
            if github_api and (exc.code == 429 or (
                    exc.code == 403 and (exc.headers.get("X-RateLimit-Remaining") == "0"
                                         or exc.headers.get("Retry-After")))):
                try:
                    reset = float(exc.headers.get("X-RateLimit-Reset", "0"))
                    retry = float(exc.headers.get("Retry-After", "0"))
                except (TypeError, ValueError):
                    reset, retry = 0, 0
                now = time.time()
                GITHUB_RETRY_AT = now + max(60, reset - now, retry)
                LOGGER.warning("GitHub release discovery rate limited; pausing API requests.")
            raise


def _request(url, *, timeout=12):
    with GITHUB_METADATA_LOCK:
        return _cached_request(url, timeout=timeout)


def _cached_request(url, *, timeout=12):
    """Persist bounded upstream metadata, re-run all release admission checks.

    Never cache executable bytes or accept a URL from a browser. The cache
    is private to the installer UID and is keyed by the exact upstream URL.
    """
    if urllib.parse.urlsplit(url).hostname != "api.github.com":
        return _upstream_request(url, timeout=timeout)
    directory = STORE / ".release-metadata"
    path = directory / (hashlib.sha256(url.encode()).hexdigest() + ".json")
    maximum = 8 * 1024 * 1024
    cached = None
    try:
        directory.mkdir(mode=0o700, exist_ok=True)
        if directory.is_symlink() or directory.stat().st_mode & 0o077:
            raise OSError("Unsafe release cache directory.")
        if not path.is_symlink() and path.is_file() and path.stat().st_size <= maximum:
            cached = path.read_bytes()
            try:
                json.loads(cached)
            except ValueError:
                cached = None
            if (cached is not None and path.stat().st_mtime >= FORCED_METADATA_AFTER
                    and time.time() - path.stat().st_mtime < RELEASE_CACHE_SECONDS):
                return io.BytesIO(cached)
    except OSError:
        cached = None
    try:
        with _upstream_request(url, timeout=timeout) as response:
            raw = response.read(maximum + 1)
        if len(raw) > maximum:
            raise ValueError("Upstream release metadata exceeds size limit.")
        json.loads(raw)
    except (OSError, ValueError) as exc:
        # Do not resurrect an explicitly removed release or a forbidden origin.
        transient = (not isinstance(exc, urllib.error.HTTPError)
                     or exc.code == 429 or exc.code >= 500
                     or (exc.code == 403 and (exc.headers.get("X-RateLimit-Remaining") == "0"
                                              or exc.headers.get("Retry-After"))))
        if cached is not None and transient:
            LOGGER.warning("Using cached official release metadata for %s.", url)
            return io.BytesIO(cached)
        raise
    try:
        if directory.is_symlink() or directory.stat().st_mode & 0o077:
            raise OSError("Unsafe release cache directory.")
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as handle:
            temp = Path(handle.name)
            try:
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())
                os.replace(temp, path)
            finally:
                temp.unlink(missing_ok=True)
    except OSError:
        LOGGER.warning("Could not persist official release metadata.")
    return io.BytesIO(raw)


def _profile_metadata(source, resource):
    # Only exact official release/tag lookups, never an arbitrary proxy URL.
    if not isinstance(source, str) or source not in SUPPORTED.values() or not isinstance(resource, str) or len(resource) > 100:
        raise ValueError("Unsupported profile metadata source.")
    if not re.fullmatch(
            r"(?:releases/tags/|git/ref/tags/)(?:[vV]|version_)(?:[0-9]{1,4}\.){2,3}[0-9]{1,4}(?:-(?:[aA][lL][pP][hH][aA]|[bB][eE][tT][aA]|[rR][cC])(?:[.-]?[0-9]{1,4})?)?|git/tags/[a-f0-9]{40}",
            resource):
        raise ValueError("Unsupported profile metadata resource.")
    with _request(f"https://api.github.com/repos/{source}/{resource}") as response:
        raw = response.read(2 * 1024 * 1024 + 1)
    if len(raw) > 2 * 1024 * 1024:
        raise ValueError("Profile metadata exceeds size limit.")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("Invalid profile metadata.")
    # Return only the fields the resolver uses, not the entire release body.
    return {key: value[key] for key in ("tag_name", "draft", "prerelease", "object") if key in value}


def _catalogue_background_refresh():
    global CATALOGUE_REFRESHING, CATALOGUE_REFRESH_FAILED
    try:
        release_catalogue()
    except Exception:
        LOGGER.exception("Official release catalogue refresh failed.")
        with CATALOGUE_HTTP_LOCK:
            CATALOGUE_REFRESH_FAILED = True
        # Cache a failed attempt briefly rather than spawn a thread per poll.
        with LOCK:
            RELEASE_CACHE["time"] = time.monotonic()
            RELEASE_CACHE["failed"] = True
            RELEASE_CACHE["retry_at"] = GITHUB_RETRY_AT if time.time() < GITHUB_RETRY_AT else 0
    finally:
        with CATALOGUE_HTTP_LOCK:
            CATALOGUE_REFRESHING = False


def _catalogue_cache_seconds():
    if RELEASE_CACHE.get("failed"):
        return RELEASE_FAILURE_CACHE_SECONDS
    return RELEASE_CACHE_SECONDS


def _catalogue_is_fresh():
    checked = RELEASE_CACHE["time"]
    if checked <= 0:
        return False
    # A refresh that observed rate limiting must become due as soon as the
    # upstream reset passes, even when stale metadata made it look successful.
    retry_at = RELEASE_CACHE.get("retry_at", 0)
    if retry_at and time.time() >= retry_at:
        return False
    return time.monotonic() - checked < _catalogue_cache_seconds()


def _catalogue_recovery_loop():
    """Retry independently of browser sessions; coalesce with HTTP polling."""
    while True:
        try:
            catalogue_response()
        except Exception:
            LOGGER.exception("Could not schedule release catalogue recovery.")
        time.sleep(CATALOGUE_RECOVERY_INTERVAL)


def _download_identity(release):
    return (release.get("engine"), release.get("version"), release.get("bundle_sha256"),
            release.get("bundle_url"))


def _available_downloads(rows):
    """Filter confirmed missing archives, including stale/partial catalogues.

    Caller holds LOCK. Expiry permits legitimate publisher re-uploads to be
    retried; the normal URL, size, hash and native compatibility gates remain.
    """
    now = time.monotonic()
    for identity, expires in list(MISSING_DOWNLOADS.items()):
        if expires <= now:
            MISSING_DOWNLOADS.pop(identity, None)
    return [row for row in rows if _download_identity(row) not in MISSING_DOWNLOADS]


def _mark_download_missing(release):
    # No installed-version, receipt, or manifest changes. Keep the tally
    # bounded and in memory; release metadata may be valid again after expiry.
    with LOCK:
        MISSING_DOWNLOADS[_download_identity(release)] = time.monotonic() + MISSING_DOWNLOAD_SECONDS
        if len(MISSING_DOWNLOADS) > MAX_MISSING_DOWNLOADS:
            oldest = min(MISSING_DOWNLOADS, key=MISSING_DOWNLOADS.get)
            MISSING_DOWNLOADS.pop(oldest)
        RELEASE_CACHE["time"] = 0
        RELEASE_CACHE["retry_at"] = 0


def catalogue_response(*, force=False):
    """Serve verified results immediately while upstream discovery runs."""
    global CATALOGUE_REFRESHING, CATALOGUE_REFRESH_FAILED, LAST_FORCED_REFRESH, FORCED_METADATA_AFTER
    with CATALOGUE_HTTP_LOCK:
        with LOCK:
            now = time.time()
            if force and not CATALOGUE_REFRESHING and now >= GITHUB_RETRY_AT and now - LAST_FORCED_REFRESH >= 60:
                LAST_FORCED_REFRESH = FORCED_METADATA_AFTER = now
                RELEASE_CACHE["time"] = 0
            fresh = _catalogue_is_fresh()
            rows = _available_downloads(RELEASE_CACHE["items"])
            failed = RELEASE_CACHE.get("failed", False)
        if not fresh and not CATALOGUE_REFRESHING:
            CATALOGUE_PARTIAL[:] = rows
            CATALOGUE_REFRESH_FAILED = False
            CATALOGUE_REFRESHING = True
            Thread(target=_catalogue_background_refresh, daemon=True).start()
        status = ("refreshing" if CATALOGUE_REFRESHING else
                  "available" if rows else
                  "unavailable" if CATALOGUE_REFRESH_FAILED or failed else "empty")
        with LOCK:
            visible = _available_downloads(CATALOGUE_PARTIAL if CATALOGUE_REFRESHING else rows)
        result = {"releases": visible, "status": status}
        if GITHUB_RETRY_AT > time.time():
            result["github_retry_at"] = int(GITHUB_RETRY_AT)
        return result


def release_catalogue():
    """Coalesce concurrent refreshes, including empty upstream results."""
    with CATALOGUE_REFRESH_LOCK:
        return _refresh_release_catalogue()


def _reviewed_rate_limit_fallback():
    """Immutable release identities reviewed from publisher metadata.

    Only used when discovery is rate limited, never as a replacement for a
    successful upstream catalogue. Downloads still require exact size, SHA256
    and the normal native compatibility probe. New versions are discovered
    dynamically once the API is available.
    """
    entries = (
        ("crealityprint", "7.3.1", "v7.3.1",
         "CrealityPrint-V7.3.1.6378-x86_64-Release.AppImage",
         "f8c8dbf18a6b0d5878961b24490fc20958eefe2f03f6a89f524cb9b21e55a107", 191511032),
        ("crealityprint", "7.3.2", "v7.3.2",
         "CrealityPrint-V7.3.2.6412-x86_64-Release.AppImage",
         "8bb5dc45a8dc5a3cbc8def89cfb8e36fcd19c839b77e9e8b622d97624b0ff05a", 194304504),
        ("bambustudio", "02.09.02.62", "v02.09.02.62",
         "BambuStudio_ubu24-v02.09.02.62-20261124164959.AppImage",
         "01a9d25179df6495ecb3d402628232b31a10cff1f8991f052988383adf680eea", 188738040),
        ("bambustudio", "02.09.02.65", "v02.09.02.65",
         "BambuStudio_ubuntu24.04-v02.09.02.65-20261208142859.AppImage",
         "7a94fed5e851157dd6ec18877a7657dd6d6407284c592736d3144555ed5bc04c", 188738040),
        ("bambustudio", BAMBU_VERSION, "v" + BAMBU_VERSION,
         BAMBU_ASSET, BAMBU_APPIMAGE_SHA256, 255822328),
        ("orcaslicer", "2.4.2", "v2.4.2",
         "OrcaSlicer_Linux_AppImage_Ubuntu2404_V2.4.2.AppImage",
         APPROVED_ORCA["2.4.2"], 137759224),
        ("orcaslicer", ORCA_255_VERSION, "v" + ORCA_255_VERSION,
         ORCA_255_ASSET, ORCA_255_SHA256, ORCA_255_SIZE),
        ("orcaslicer", REVIEWED_ORCA_253_VERSION, REVIEWED_ORCA_253_TAG,
         REVIEWED_ORCA_253_ASSET, REVIEWED_ORCA_253_SHA256, 215177720),
        ("snapmakerorca", "2.4.0", "v2.4.0",
         "Snapmaker_Orca_Linux_AppImage_Ubuntu2404_V2.4.0.AppImage",
         "410338565babf59640d082fae39c1c327034eb98883b597d740eaa587c89b75e", 131983864),
        ("snapmakerorca", SNAPMAKER_VERSION, "v" + SNAPMAKER_VERSION,
         SNAPMAKER_ASSET, SNAPMAKER_SHA256, SNAPMAKER_SIZE),
        ("snapmakerorca", "2.4.2", "v2.4.2", SNAPMAKER_242_ASSET, SNAPMAKER_242_SHA256, SNAPMAKER_242_SIZE),
        ("snapmakerorca", SNAPMAKER_243_VERSION, "v" + SNAPMAKER_243_VERSION,
         SNAPMAKER_243_ASSET, SNAPMAKER_243_SHA256, SNAPMAKER_243_SIZE),
        ("snapmakerorca", "2.5.0-beta", "v2.5.0-beta", SNAPMAKER_BETA_ASSET, SNAPMAKER_BETA_SHA256, SNAPMAKER_BETA_SIZE),
        ("elegooslicer", "1.5.3.4", "v1.5.3.4",
         "ElegooSlicer_Linux_V1.5.3.4.AppImage",
         "5f7a31d6da5700f75d9b6aa0c8135a8cffdb210afd7f0eb59de7930104c5b323", 153848312),
        ("elegooslicer", ELEGOO_VERSION, "v" + ELEGOO_VERSION,
         ELEGOO_ASSET, ELEGOO_SHA256, ELEGOO_SIZE),
    )
    rows = []
    for engine, version, tag, asset, digest, size in entries:
        reviewed = engine == "orcaslicer" and version == REVIEWED_ORCA_253_VERSION
        repo = "gavrd7/MakerVault" if reviewed else SUPPORTED[engine]
        row = {
            "engine": engine, "version": version, "bundle_sha256": digest,
            "bundle_url": f"https://github.com/{repo}/releases/download/{tag}/{asset}",
            "binary_sha256": (BAMBU_RUNTIME_SHA256 if engine == "bambustudio" and version == BAMBU_VERSION
                              else digest if engine in {"orcaslicer", "crealityprint"} else None),
            "architecture": "linux/amd64", "asset_size": size,
            "notes": "Reviewed release metadata (GitHub rate-limit fallback)",
        }
        if engine == "snapmakerorca" and "-" in version:
            row["prerelease"] = True
        if reviewed:
            row["source"] = "makervault-reviewed-release"
        rows.append(row)
    return rows


ORCA_FUTURE_VERSION = re.compile(r"([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})(-(?:alpha|beta|rc)[0-9]{0,3})?")


def _future_orca_version(version):
    match = ORCA_FUTURE_VERSION.fullmatch(version) if isinstance(version, str) else None
    # Do not replace the reviewed pre-2.5.5 builds or admit a prerelease
    # predating the release containing the K2 retraction fix.
    return bool(match and tuple(map(int, match.groups()[:3])) > (2, 5, 5))


def _discover_future_orca(documents):
    """Only exact publisher AMD64 Ubuntu 24.04 identities, never nightly."""
    if not isinstance(documents, list):
        raise ValueError("Invalid official Orca release catalogue.")
    rows = []
    for release in documents:
        if not isinstance(release, dict) or release.get("draft") is not False:
            continue
        tag = release.get("tag_name")
        if not isinstance(tag, str) or not tag.startswith("v"):
            continue
        version = tag[1:]
        if not _future_orca_version(version):
            continue
        prerelease = "-" in version
        if release.get("prerelease") is not prerelease:
            continue
        filename = f"OrcaSlicer_Linux_AppImage_Ubuntu2404_V{version}.AppImage"
        expected = f"https://github.com/OrcaSlicer/OrcaSlicer/releases/download/{tag}/{filename}"
        assets = release.get("assets")
        if not isinstance(assets, list):
            continue
        matches = [item for item in assets if isinstance(item, dict) and item.get("name") == filename]
        if len(matches) != 1:
            continue
        asset = matches[0]
        digest, size = asset.get("digest"), asset.get("size")
        if (not isinstance(digest, str) or not digest.startswith("sha256:")
                or not HEX.fullmatch(digest[7:]) or asset.get("browser_download_url") != expected
                or type(size) is not int or not 10_000_000 <= size <= MAX_BYTES):
            continue
        rows.append({"engine": "orcaslicer", "version": version,
                     "bundle_sha256": digest[7:], "bundle_url": expected,
                     "binary_sha256": digest[7:], "architecture": "linux/amd64",
                     "notes": "Official OrcaSlicer " + version + " (native feature qualification pending)",
                     "asset_size": size, "prerelease": prerelease})
    # An ambiguous repeated identity is not selectable.
    return [row for row in rows if sum(other["version"] == row["version"] for other in rows) == 1]


def _future_orca_profile_commit(version):
    """Require an immutable, version-specific native profile manifest before staging."""
    repo = "OrcaSlicer/OrcaSlicer"
    def fetch(url, maximum):
        with _request(url) as response:
            raw = response.read(maximum + 1)
        if len(raw) > maximum:
            raise ValueError("Oversized official Orca profile source metadata.")
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError("Invalid official Orca profile source metadata.")
        return value
    tag = "v" + version
    obj = fetch(f"https://api.github.com/repos/{repo}/git/ref/tags/{tag}", 128 * 1024).get("object", {})
    for _ in range(4):
        sha = obj.get("sha")
        if not isinstance(sha, str) or not re.fullmatch(r"[a-f0-9]{40}", sha):
            raise ValueError("Invalid official Orca profile source commit.")
        if obj.get("type") == "commit":
            break
        if obj.get("type") != "tag":
            raise ValueError("Invalid official Orca profile source tag.")
        obj = fetch(f"https://api.github.com/repos/{repo}/git/tags/{sha}", 128 * 1024).get("object", {})
    else:
        raise ValueError("Official Orca profile source tag chain is too deep.")
    index = fetch(f"https://raw.githubusercontent.com/{repo}/{sha}/resources/profiles/Creality.json", 512 * 1024)
    if any(not isinstance(index.get(key), list) or not index[key] or len(index[key]) > 5000
           for key in ("machine_list", "process_list", "filament_list")):
        raise ValueError("Matching official Orca profile source is incomplete.")
    return sha


def _refresh_release_catalogue():
    """Return verified official native Linux releases from all providers."""
    if platform.machine() not in {"x86_64", "AMD64"}:
        return []
    with LOCK:
        if _catalogue_is_fresh():
            return _available_downloads(RELEASE_CACHE["items"])
    releases = []
    failed_engines = set()
    with LOCK:
        previous = list(RELEASE_CACHE["items"])
    # Slow signed Flathub history must not hide independent GitHub releases.
    for engine, repo in sorted(SUPPORTED.items(), key=lambda item: item[0] == "prusaslicer"):
        with CATALOGUE_HTTP_LOCK:
            if CATALOGUE_REFRESHING:
                identities = {(row["engine"], row["version"]) for row in releases}
                CATALOGUE_PARTIAL[:] = releases + [row for row in previous
                    if (row["engine"], row["version"]) not in identities]
        if engine == "anycubicslicernext":
            # Only Anycubic's published Ubuntu APT index supplies exact DEB
            # URL + package SHA. Every version undergoes native CLI staging
            # before activation; advanced features remain version-qualified.
            try:
                discovered = discover_official_anycubic_versions()
                releases.extend(discovered)
                if discovered:
                    # The installer owns the cache inside the existing
                    # engine-store volume. A fresh official HTTPS response
                    # takes priority over any previously cached record.
                    try:
                        save_official_anycubic_release_snapshot(
                            discovered, STORE / "official-anycubic-releases.json",
                            secret=TOKEN)
                    except (OSError, ValueError):
                        LOGGER.warning("Could not persist the official Anycubic release snapshot.")
            except (OSError, ValueError, urllib.error.URLError):
                # The publisher's APT index can return HTTP 403 as well as
                # individual DEB assets. Reuse only a bounded, recent snapshot
                # written by this installer from a previous official HTTPS
                # response; never guess versions or source a community mirror.
                saved = load_official_anycubic_release_snapshot(
                    STORE / "official-anycubic-releases.json",
                    secret=TOKEN)
                releases.extend(saved)
                if not saved:
                    failed_engines.add(engine)
                LOGGER.warning(
                    "Official Anycubic APT catalogue unavailable; %s.",
                    "using saved publisher identities" if saved
                    else "no verified recent release identity remains")
            # Official APT remains preferred. Community candidates are distinct
            # approved-digest alternatives, not silent replacements for vendor
            # provenance. List them after official rows even if a known vendor
            # DEB is temporarily inaccessible. Future releases must be reviewed.
            community = eligible_community_candidates(
                discover_community_anycubic_candidates())
            releases.extend(community)
            if community:
                failed_engines.discard(engine)
            continue
        if engine == "prusaslicer":
            from .prusa3_release_policy import reviewed_release
            try:
                beta = reviewed_release(_request)
                if beta is not None:
                    releases.append(beta)
            except (OSError, ValueError, urllib.error.URLError):
                failed_engines.add(engine)
            # Show reviewed fallback choices before slow independent history.
            if time.time() < GITHUB_RETRY_AT:
                identities = {(row["engine"], row["version"]) for row in releases}
                fallback = [row for row in _reviewed_rate_limit_fallback()
                            if row["engine"] in failed_engines
                            and (row["engine"], row["version"]) not in identities]
                releases.extend(fallback)
                with CATALOGUE_HTTP_LOCK:
                    if CATALOGUE_REFRESHING:
                        known = {(row["engine"], row["version"]) for row in CATALOGUE_PARTIAL}
                        CATALOGUE_PARTIAL.extend(row for row in fallback
                            if (row["engine"], row["version"]) not in known)
            # This is a signed OSTree commit identity, not an archive hash.
            # Never advertise the deleted MakerVault-built Prusa release.
            try:
                def publish_prusa(row):
                    with CATALOGUE_HTTP_LOCK:
                        if CATALOGUE_REFRESHING:
                            CATALOGUE_PARTIAL[:] = [
                                old for old in CATALOGUE_PARTIAL
                                if (old["engine"], old["version"]) != (row["engine"], row["version"])
                            ] + [row]
                if PRUSA_FLATPAK_LOCK.acquire(blocking=False):
                    try:
                        releases.extend(discover_official_prusa_versions(STORE, on_release=publish_prusa))
                    finally:
                        PRUSA_FLATPAK_LOCK.release()
                else:
                    # Installation/cleanup owns the repository; retain last known choices.
                    failed_engines.add(engine)
            except (OSError, ValueError) as exc:
                failed_engines.add(engine)
                LOGGER.warning("Prusa release discovery failed (%s): %s", type(exc).__name__, str(exc)[:180])
                # Other slicer engines remain discoverable if Flathub is
                # temporarily offline or the supported Flatpak is absent.
                pass
            continue
        if engine == "bambustudio":
            # Retain the reviewed release and discover newer official AMD64
            # Ubuntu 24 AppImages. No arbitrary hosts, filenames or digests.
            url = f"https://api.github.com/repos/{repo}/releases?per_page=100"
            try:
                with _request(url) as response:
                    raw = response.read(8 * 1024 * 1024 + 1)
                if len(raw) > 8 * 1024 * 1024:
                    failed_engines.add(engine)
                    continue
                documents = json.loads(raw)
            except (OSError, ValueError, urllib.error.URLError):
                failed_engines.add(engine)
                continue
            if isinstance(documents, dict):
                documents = [documents]
            if not isinstance(documents, list):
                failed_engines.add(engine)
                continue
            for release in documents[:100]:
                if not isinstance(release, dict) or release.get("draft"):
                    continue
                tag = release.get("tag_name", "")
                if not isinstance(tag, str) or not tag.startswith("v") or not BAMBU_RELEASE_VERSION.fullmatch(tag[1:]):
                    continue
                version = tag[1:]
                matches = []
                for item in release.get("assets", []):
                    if not isinstance(item, dict):
                        continue
                    name = item.get("name", "")
                    if not isinstance(name, str) or not re.fullmatch(
                            r"BambuStudio_(?:ubu24|ubuntu-?24\.04)[-_]v" + re.escape(version) + r"-[0-9]{8,14}\.AppImage", name):
                        continue
                    digest = item.get("digest")
                    expected_url = f"https://github.com/{repo}/releases/download/{tag}/{name}"
                    if (not isinstance(digest, str) or not digest.startswith("sha256:")
                            or not HEX.fullmatch(digest[7:])
                            or item.get("browser_download_url") != expected_url
                            or type(item.get("size")) is not int
                            or not 10_000_000 <= item["size"] <= MAX_BYTES):
                        continue
                    if version == BAMBU_VERSION and (name != BAMBU_ASSET or digest[7:] != BAMBU_APPIMAGE_SHA256):
                        continue
                    matches.append((item, expected_url, digest[7:]))
                if len(matches) != 1:
                    continue
                item, expected_url, digest = matches[0]
                releases.append({
                    "engine": engine, "version": version,
                    "bundle_sha256": digest, "bundle_url": expected_url,
                    "binary_sha256": BAMBU_RUNTIME_SHA256 if version == BAMBU_VERSION else None,
                    "architecture": "linux/amd64",
                    "notes": "Bambu Studio " + version,
                    "prerelease": bool(release.get("prerelease")),
                    "asset_size": item["size"],
                })
            continue
        if engine == "elegooslicer":
            # Discover every stable, official Linux AMD64 AppImage with a
            # publisher-supplied digest. Exact bytes are verified again on
            # download. Published releases without compatible Linux assets
            # cannot be installed on this architecture.
            try:
                with _request(f"https://api.github.com/repos/{repo}/releases?per_page=100") as response:
                    raw = response.read(8 * 1024 * 1024 + 1)
                if len(raw) > 8 * 1024 * 1024:
                    failed_engines.add(engine)
                    continue
                documents = json.loads(raw)
            except (OSError, ValueError, urllib.error.URLError):
                failed_engines.add(engine)
                continue
            if not isinstance(documents, list):
                failed_engines.add(engine)
                continue
            seen_versions = set()
            for release in documents:
                if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
                    continue
                tag = release.get("tag_name")
                if not isinstance(tag, str) or not tag.startswith("v") or not ELEGOO_RELEASE_VERSION.fullmatch(tag[1:]):
                    continue
                version = tag[1:]
                if version in seen_versions:
                    continue
                expected_names = {
                    f"ElegooSlicer_Linux_V{version}.AppImage",
                    f"ElegooSlicer_Linux_Ubuntu2404_V{version}.AppImage",
                }
                for asset in release.get("assets", []):
                    if not isinstance(asset, dict) or asset.get("name") not in expected_names:
                        continue
                    name = asset["name"]
                    expected_url = f"https://github.com/{repo}/releases/download/{tag}/{name}"
                    digest = asset.get("digest")
                    size = asset.get("size")
                    if (not isinstance(digest, str) or not digest.startswith("sha256:")
                            or not HEX.fullmatch(digest[7:])
                            or asset.get("browser_download_url") != expected_url
                            or type(size) is not int or not 10_000_000 <= size <= MAX_BYTES):
                        continue
                    # Keep the baseline's published identity as a regression
                    # guard, without restricting later or older versions.
                    if (version == ELEGOO_VERSION and
                            (name, digest[7:], size) !=
                            (ELEGOO_ASSET, ELEGOO_SHA256, ELEGOO_SIZE)):
                        continue
                    releases.append({
                        "engine": engine, "version": version,
                        "bundle_sha256": digest[7:], "bundle_url": expected_url,
                        "binary_sha256": None, "architecture": "linux/amd64",
                        "notes": f"Official Elegoo Slicer {version} (native fork)",
                        "asset_size": size,
                    })
                    seen_versions.add(version)
                    break
            continue
        if engine == "snapmakerorca":
            # Stable publisher-signed-by-metadata asset identity, with an
            # immutable SHA-256 bound to the exact release URL at installation.
            try:
                with _request(f"https://api.github.com/repos/{repo}/releases?per_page=100") as response:
                    raw = response.read(8 * 1024 * 1024 + 1)
                if len(raw) > 8 * 1024 * 1024:
                    failed_engines.add(engine)
                    continue
                documents = json.loads(raw)
            except (OSError, ValueError, urllib.error.URLError):
                failed_engines.add(engine)
                continue
            if not isinstance(documents, list):
                failed_engines.add(engine)
                continue
            seen_versions = set()
            for release in documents:
                if not isinstance(release, dict) or release.get("draft"):
                    continue
                tag = release.get("tag_name")
                if (not isinstance(tag, str) or not tag.startswith(("v", "V"))
                        or not SNAPMAKER_RELEASE_VERSION.fullmatch(tag[1:])):
                    continue
                version = tag[1:]
                prerelease = "-" in version
                if release.get("prerelease") is not prerelease:
                    continue
                if version in seen_versions:
                    continue
                expected_names = {
                    f"Snapmaker_Orca_Linux_AppImage_Ubuntu2404_V{version}.AppImage",
                    f"Snapmaker_Orca_Linux_ubuntu_2404_V{version}.AppImage",
                    f"Snapmaker_Orca_Linux_ubuntu_V{version}_x86_64.AppImage",
                    f"Snapmaker_Orca_linux_x86_x64_AppImage_Ubuntu2404_v{version}.AppImage",
                }
                if version in SNAPMAKER_REVIEWED_IDENTITIES:
                    expected_names = {SNAPMAKER_REVIEWED_IDENTITIES[version][0]}
                for asset in release.get("assets", []):
                    if not isinstance(asset, dict) or asset.get("name") not in expected_names:
                        continue
                    name = asset["name"]
                    expected_url = f"https://github.com/{repo}/releases/download/{tag}/{name}"
                    digest, size = asset.get("digest"), asset.get("size")
                    if (not isinstance(digest, str) or not digest.startswith("sha256:")
                            or not HEX.fullmatch(digest[7:])
                            or asset.get("browser_download_url") != expected_url
                            or type(size) is not int or not 10_000_000 <= size <= MAX_BYTES):
                        continue
                    if (version in SNAPMAKER_REVIEWED_IDENTITIES and
                            (name, digest[7:], size) != SNAPMAKER_REVIEWED_IDENTITIES[version]):
                        continue
                    releases.append({
                        "engine": engine, "version": version,
                        "bundle_sha256": digest[7:], "bundle_url": expected_url,
                        "binary_sha256": None, "architecture": "linux/amd64",
                        "notes": f"Official Snapmaker Orca {version}",
                        "asset_size": size, "prerelease": prerelease,
                    })
                    seen_versions.add(version)
                    break
            continue
        if engine == "orcaslicer":
            reviewed = _reviewed_orca_release()
            if reviewed is not None:
                releases.append(reviewed)
            # Only separately published MakerVault binaries qualify for
            # these versions. Never fall back to an upstream AppImage.
            mv_repo = "gavrd7/MakerVault"
            for mv_version, (mv_tag, mv_asset, mv_sha) in REVIEWED_ORCA_DOWNLOADS.items():
                try:
                    with _request(
                        f"https://api.github.com/repos/{mv_repo}/releases/tags/{mv_tag}"
                    ) as response:
                        mv_release = json.load(response)
                    if (not isinstance(mv_release, dict)
                            or mv_release.get("tag_name") != mv_tag
                            or mv_release.get("draft") is not False
                            or mv_release.get("prerelease") is not False
                            or not isinstance(mv_release.get("assets"), list)):
                        continue
                    asset_url = f"https://github.com/{mv_repo}/releases/download/{mv_tag}/{mv_asset}"
                    candidates = [
                        asset for asset in mv_release["assets"]
                        if isinstance(asset, dict)
                        and asset.get("name") == mv_asset
                        and asset.get("browser_download_url") == asset_url
                        and asset.get("digest") == "sha256:" + mv_sha
                        and type(asset.get("size")) is int
                        and 10_000_000 <= asset["size"] <= MAX_BYTES
                    ]
                    if len(candidates) == 1:
                        releases.append({
                            "engine": engine, "version": mv_version,
                            "bundle_sha256": mv_sha, "bundle_url": asset_url,
                            "binary_sha256": mv_sha, "architecture": "linux/amd64",
                            "notes": f"MakerVault-reviewed OrcaSlicer {mv_version} (K2 30 mm compatible)",
                            "asset_size": candidates[0]["size"],
                            "source": "makervault-reviewed-release",
                        })
                except (OSError, ValueError, urllib.error.URLError):
                    failed_engines.add(engine)
            for version, approved_digest in APPROVED_ORCA.items():
                tag = "v" + version
                asset_name = f"OrcaSlicer_Linux_AppImage_Ubuntu2404_V{version}.AppImage"
                url = f"https://api.github.com/repos/{repo}/releases/tags/{tag}"
                try:
                    with _request(url) as response:
                        release = json.load(response)
                except (OSError, ValueError, urllib.error.URLError):
                    failed_engines.add(engine)
                    continue
                if (not isinstance(release, dict) or release.get("tag_name") != tag
                        or release.get("draft") is not False or release.get("prerelease") is not False
                        or not isinstance(release.get("assets"), list)):
                    continue
                expected_url = f"https://github.com/{repo}/releases/download/{tag}/{asset_name}"
                matches = [item for item in release["assets"] if isinstance(item, dict)
                           and item.get("name") == asset_name]
                if len(matches) != 1:
                    continue
                item = matches[0]
                if (item.get("digest") != "sha256:" + approved_digest
                        or item.get("browser_download_url") != expected_url
                        or type(item.get("size")) is not int
                        or not 10_000_000 <= item["size"] <= MAX_BYTES
                        or (version == ORCA_255_VERSION and item["size"] != ORCA_255_SIZE)):
                    continue
                releases.append({
                    "engine": engine, "version": version,
                    "bundle_sha256": approved_digest, "bundle_url": expected_url,
                    "binary_sha256": approved_digest, "architecture": "linux/amd64",
                    "notes": "OrcaSlicer " + version, "asset_size": item["size"],
                })
            # Once the upstream 2.5.5 fix has been established, discover
            # newer exact publisher releases without a MakerVault code update.
            try:
                with _request(f"https://api.github.com/repos/{repo}/releases?per_page=100") as response:
                    raw = response.read(8 * 1024 * 1024 + 1)
                if len(raw) > 8 * 1024 * 1024:
                    raise ValueError("Oversized Orca release catalogue.")
                releases.extend(_discover_future_orca(json.loads(raw)))
            except (OSError, ValueError, urllib.error.URLError):
                failed_engines.add(engine)
            continue
        url = "https://api.github.com/repos/" + repo + "/releases?per_page=100"
        try:
            with _request(url) as response:
                data = json.load(response)
            if not isinstance(data, list):
                raise ValueError("Invalid upstream release catalogue.")
        except (OSError, ValueError, urllib.error.URLError) as exc:
            failed_engines.add(engine)
            LOGGER.warning("Release discovery failed for %s (%s); continuing with other engines.",
                           engine, type(exc).__name__)
            continue
        for release in data[:100]:
            if not isinstance(release, dict) or release.get("draft"):
                continue
            tag = release.get("tag_name", "")
            version_match = VERSION.fullmatch(tag) if isinstance(tag, str) else None
            if not version_match:
                continue
            version = version_match.group(1)
            candidates = []
            for asset in release.get("assets", []):
                if not isinstance(asset, dict):
                    continue
                name = asset.get("name", "")
                match = re.fullmatch(
                    r"CrealityPrint(?:[-_](ubuntu(?:2004|2204|2404)))?-V"
                    + re.escape(version) + r"\.([0-9]{1,8})-x86_64-Release\.AppImage",
                    name, flags=re.IGNORECASE) if isinstance(name, str) else None
                digest, size = asset.get("digest"), asset.get("size")
                download = f"https://github.com/{repo}/releases/download/{tag}/{name}"
                if (not match or not isinstance(digest, str)
                        or not digest.startswith("sha256:") or not HEX.fullmatch(digest[7:])
                        or type(size) is not int or not 10_000_000 <= size <= MAX_BYTES
                        or asset.get("browser_download_url") != download):
                    continue
                distro = (match.group(1) or "").lower()
                rank = (int(match.group(2)), {"ubuntu2404": 3, "": 2,
                                               "ubuntu2204": 1, "ubuntu2004": 0}[distro])
                candidates.append((rank, digest[7:], download, size))
            if not candidates:
                continue
            best = max(item[0] for item in candidates)
            selected = set(item for item in candidates if item[0] == best)
            if len(selected) != 1:
                continue
            _, digest, download, size = selected.pop()
            releases.append({
                "engine": engine, "version": version,
                "bundle_sha256": digest, "bundle_url": download,
                "binary_sha256": digest, "architecture": "linux/amd64",
                "notes": str(release.get("name", ""))[:160],
                "prerelease": bool(release.get("prerelease")) or "-" in version,
                "build": best[0], "asset_size": size,
            })
    if time.time() < GITHUB_RETRY_AT:
        identities = {(row["engine"], row["version"]) for row in releases}
        releases.extend(row for row in _reviewed_rate_limit_fallback()
                        if row["engine"] in failed_engines
                        and (row["engine"], row["version"]) not in identities)
    # Retain previously verified identities only for providers that failed.
    identities = {(row["engine"], row["version"]) for row in releases}
    releases.extend(row for row in previous if row["engine"] in failed_engines
                    and (row["engine"], row["version"]) not in identities)
    with LOCK:
        RELEASE_CACHE["failed"] = bool(failed_engines) or time.time() < GITHUB_RETRY_AT
        RELEASE_CACHE["retry_at"] = GITHUB_RETRY_AT if time.time() < GITHUB_RETRY_AT else 0
        RELEASE_CACHE["items"] = list(releases)
        RELEASE_CACHE["time"] = time.monotonic()
        return _available_downloads(releases)


def _download(release, destination, progress):
    """Stream exact official asset; check every redirect and its signed digest."""
    class SafeRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            parsed = urllib.parse.urlsplit(newurl)
            if parsed.scheme != "https" or parsed.hostname not in ALLOWED_DOWNLOAD_HOSTS:
                raise ValueError("Download redirected outside approved hosts.")
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    opener = urllib.request.build_opener(SafeRedirect)
    req = urllib.request.Request(release["bundle_url"], headers={
        "User-Agent": "MakerVault-Slicer-Installer/1"
    })
    sha = hashlib.sha256()
    total = 0
    last_progress = None
    try:
        with opener.open(req, timeout=35) as response, destination.open("xb") as output:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_BYTES or total > release["asset_size"]:
                    raise ValueError("Release exceeded its published size.")
                sha.update(chunk)
                output.write(chunk)
                percent = min(65, int(total * 65 / release["asset_size"]))
                # A repeated percentage adds no information but would fsync the
                # same operation journal while holding the shared progress lock.
                if percent != last_progress:
                    progress(percent)
                    last_progress = percent
    except urllib.error.HTTPError as exc:
        if exc.code in {404, 410}:
            _mark_download_missing(release)
            raise ValueError(
                "Publisher download is no longer reachable (HTTP " + str(exc.code)
                + "). Existing installed versions are unchanged. Choose another release or retry later."
            ) from exc
        if exc.code in {403, 429} or exc.code >= 500:
            raise ValueError(
                "Publisher download temporarily unavailable (HTTP " + str(exc.code)
                + "). Existing installed versions are unchanged; retry later."
            ) from exc
        raise
    if total != release["asset_size"] or sha.hexdigest() != release["bundle_sha256"]:
        raise ValueError("Official release download failed SHA-256 verification.")


def _write_operation(op_id, **changes):
    with LOCK:
        if op_id not in OPERATIONS:
            return
        OPERATIONS[op_id].update(changes)
        _persist_operations()


def _install(op_id, release):
    engine, version = release["engine"], release["version"]
    if engine == "anycubicslicernext":
        if release.get("source") == "community-anycubic-appimage":
            return _install_community_anycubic(op_id, release)
        return _install_official_anycubic(op_id, release)
    if engine == "prusaslicer":
        from .prusa3_release_policy import SOURCE
        if release.get("source") == SOURCE:
            with PRUSA_FLATPAK_LOCK:
                return _install_reviewed_prusa3(op_id, release)
        # Existing legacy installations remain active through engine_store
        # identity and version management. New installations use only the
        # publisher's GPG-verified Flathub content; never download the
        # deleted MakerVault-specific tarball.
        with PRUSA_FLATPAK_LOCK:
            return _install_official_prusa(op_id, release)
    base = STORE / "versions" / engine
    target = base / version
    stage = None
    try:
        if engine == "snapmakerorca" and version in SNAPMAKER_REVIEWED_IDENTITIES:
            asset, digest, size = SNAPMAKER_REVIEWED_IDENTITIES[version]
            expected_url = f"https://github.com/Snapmaker/OrcaSlicer/releases/download/v{version}/{asset}"
            if (release.get("bundle_url"), release.get("bundle_sha256"), release.get("asset_size")) != (
                    expected_url, digest, size):
                raise ValueError(f"Snapmaker Orca {version} release identity is not approved.")
        bundled_orca = (
            engine == "orcaslicer"
            and version == REVIEWED_ORCA_VERSION
            and release.get("source") == "bundled-reviewed-image"
        )
        if engine == "orcaslicer" and version in REVIEWED_ORCA_DOWNLOADS:
            release_tag, release_asset, release_sha = REVIEWED_ORCA_DOWNLOADS[version]
            expected_url = (
                "https://github.com/gavrd7/MakerVault/releases/download/"
                + release_tag + "/" + release_asset
            )
            if (release.get("source") != "makervault-reviewed-release"
                    or release.get("bundle_sha256") != release_sha
                    or release.get("binary_sha256") != release_sha
                    or release.get("bundle_url") != expected_url):
                raise ValueError(f"Reviewed Orca {version} release identity is not approved.")
        if engine == "orcaslicer" and version == ORCA_255_VERSION:
            expected_url = (
                "https://github.com/OrcaSlicer/OrcaSlicer/releases/download/v"
                + ORCA_255_VERSION + "/" + ORCA_255_ASSET)
            if (release.get("bundle_sha256") != ORCA_255_SHA256
                    or release.get("binary_sha256") != ORCA_255_SHA256
                    or release.get("asset_size") != ORCA_255_SIZE
                    or release.get("bundle_url") != expected_url):
                raise ValueError("Official Orca 2.5.5 release identity is not approved.")
        if engine == "orcaslicer" and _future_orca_version(version):
            name = f"OrcaSlicer_Linux_AppImage_Ubuntu2404_V{version}.AppImage"
            expected_url = f"https://github.com/OrcaSlicer/OrcaSlicer/releases/download/v{version}/{name}"
            if (release.get("bundle_url") != expected_url
                    or release.get("prerelease") is not ("-" in version)
                    or not isinstance(release.get("bundle_sha256"), str)
                    or not HEX.fullmatch(release["bundle_sha256"])
                    or release.get("bundle_sha256") != release.get("binary_sha256")
                    or type(release.get("asset_size")) is not int
                    or not 10_000_000 <= release["asset_size"] <= MAX_BYTES):
                raise ValueError("Future official Orca release identity is invalid.")
            _future_orca_profile_commit(version)
        _write_operation(op_id, status="verifying" if bundled_orca else "downloading",
                         progress=2, message=("Checking bundled MakerVault-reviewed Orca"
                                              if bundled_orca else "Downloading official release"))
        base.mkdir(parents=True, exist_ok=True)
        if STORE.is_symlink() or base.is_symlink() or target.is_symlink():
            raise ValueError("Unsafe engine store path.")
        if target.exists():
            raise ValueError("This engine version is already installed.")
        stage = Path(tempfile.mkdtemp(prefix=".stage-", dir=base))
        image = stage / (engine + ".AppImage")
        if bundled_orca:
            # Source is inside the immutable GHCR bootstrap image (not a user
            # path or an upstream official AppImage). Check the actual bytes
            # before copying, then verify the copy again before extraction.
            if (release.get("source") != "bundled-reviewed-image"
                    or release.get("bundle_sha256") != REVIEWED_ORCA_SHA256
                    or release.get("bundle_url") is not None
                    or REVIEWED_ORCA_SOURCE.is_symlink()
                    or _sha256(REVIEWED_ORCA_SOURCE) != REVIEWED_ORCA_SHA256):
                raise ValueError("MakerVault-reviewed Orca 2.5.0 source is unavailable or modified.")
            shutil.copyfile(REVIEWED_ORCA_SOURCE, image)
            if _sha256(image) != REVIEWED_ORCA_SHA256:
                raise ValueError("Copied Orca 2.5.0 does not match the reviewed build.")
        else:
            _download(release, image, lambda n: _write_operation(op_id, progress=n))
        _write_operation(op_id, status="verifying", progress=70,
                         message="Checking downloaded binary")
        with image.open("rb") as source:
            magic = source.read(4)
        if magic != b"\x7fELF":
            raise ValueError("Official release is not an ELF AppImage.")
        image.chmod(0o555)
        # The AppImage runtime extracts its payload without requiring FUSE.
        # This is restricted to the installer sandbox and a bounded scratch.
        try:
            if bundled_orca:
                # The same immutable image already contains the extracted
                # approved runtime. Copy it, avoiding a second extraction
                # and refusing symlinks escaping the source bundle.
                if REVIEWED_ORCA_APPDIR.is_symlink() or not REVIEWED_ORCA_APPDIR.is_dir():
                    raise ValueError("Bundled reviewed Orca runtime is unavailable.")
                shutil.copytree(REVIEWED_ORCA_APPDIR, stage / "squashfs-root", symlinks=True)
                extracted = subprocess.CompletedProcess([], 0)
            else:
                extracted = subprocess.run([str(image), "--appimage-extract"],
                    cwd=stage, env={"HOME": str(stage), "TMPDIR": str(stage),
                                    "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE, timeout=APPIMAGE_EXTRACTION_TIMEOUT, check=False)
        except subprocess.TimeoutExpired as exc:
            raise ValueError(f"AppImage extraction timed out after {APPIMAGE_EXTRACTION_TIMEOUT} seconds.") from exc
        except OSError as exc:
            raise ValueError(
                f"AppImage extraction could not start ({type(exc).__name__}, errno {exc.errno})."
            ) from exc
        app_run = stage / "squashfs-root" / "AppRun"
        if extracted.returncode != 0 or not app_run.exists():
            raise ValueError(
                f"AppImage extraction failed (exit {extracted.returncode}, "
                f"AppRun present: {app_run.exists()})."
            )
        runtime = app_run.resolve(strict=True)
        if not runtime.is_relative_to((stage / "squashfs-root").resolve(strict=True)):
            raise ValueError("Engine runtime escapes its extracted directory.")
        if not runtime.is_file() or not os.access(runtime, os.X_OK):
            raise ValueError("Engine runtime is not executable.")
        runtime_relative = runtime.relative_to(stage)
        _write_operation(op_id, status="staged", progress=85,
                         message="Testing Linux CLI compatibility")
        # Never mark a release available solely because it downloaded.
        # Known Creality builds can hang by opening the GUI instead of slicing.
        try:
            probe_args = ([str(app_run), "--cli", "--help"] if engine == "crealityprint"
                          else [str(app_run), "--help"])
            probe = subprocess.run(probe_args, cwd=stage,
                env={"HOME": str(stage), "TMPDIR": str(stage),
                     "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8",
                     "DISPLAY": "", "QT_QPA_PLATFORM": "offscreen",
                     "SSL_CERT_FILE": "/etc/ssl/certs/ca-certificates.crt"},
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=ENGINE_CLI_TIMEOUT, check=False)
        except subprocess.TimeoutExpired as exc:
            raise ValueError(f"Engine CLI headless check timed out after {ENGINE_CLI_TIMEOUT} seconds.") from exc
        except OSError as exc:
            raise ValueError(
                f"Engine CLI could not start ({type(exc).__name__}, errno {exc.errno})."
            ) from exc
        if probe.returncode != 0:
            raise ValueError(f"Engine CLI check exited with status {probe.returncode}.")
        # Stage a complete version before publishing it; preserve all older
        # engines and use a single atomic manifest rename for activation.
        binary_hash = _sha256(runtime)
        if engine == "bambustudio" and version == BAMBU_VERSION and binary_hash != BAMBU_RUNTIME_SHA256:
            raise ValueError("Bambu native runtime differs from the reviewed exact release.")
        if not HEX.fullmatch(binary_hash):
            raise ValueError("Engine runtime digest unavailable.")
        (stage / IDENTITY).write_text(json.dumps({
            "engine": engine, "version": version,
            "binary": str(target / "squashfs-root" / "AppRun"),
            "binary_sha256": binary_hash,
        }, separators=(",", ":")), encoding="utf-8")
        if release.get("prerelease") is True or re.search(r"-(?:alpha|beta|rc)(?:[.-]?[0-9]{1,4})?$", version):
            (stage / "release-channel.json").write_text(json.dumps({
                "engine": engine, "version": version,
                "binary_sha256": binary_hash, "prerelease": True,
            }, separators=(",", ":")), encoding="utf-8")
        write_qualification(stage, qualification_record(
            engine, version, binary_hash, cli_passed=True))
        # mkdtemp creates a 0700 staging root. The installer (UID 10002)
        # can inspect it, but the worker (UID 10001) cannot traverse a
        # published version directory unless the root is made searchable.
        # Only expose traversal/read; retain installer-only write access.
        make_runtime_worker_readable(
            stage / "squashfs-root",
            required_executables=("bin/bambu-studio",)
            if engine == "bambustudio" else (),
        )
        stage.chmod(0o755)
        os.rename(stage, target)
        stage = None
        _write_operation(op_id, status="activating", progress=94,
                         message="Activating installed version")
        current = _manifest(STORE)
        existing = current["engines"]
        new_record = {
            "binary": str(target / "squashfs-root" / "AppRun"),
            "version": version, "binary_sha256": binary_hash,
        }
        # Install but do not silently replace any already active slicer.
        # This is shared across AppImage, Prusa Flatpak and Anycubic DEB.
        if not automatically_activate_installed_engine(existing, engine, prerelease=release.get("prerelease") is True or "-" in version):
            _write_operation(op_id, status="completed", progress=100,
                             message=("Experimental version installed; select explicitly to activate" if release.get("prerelease") is True or "-" in version else "New version installed; existing engine version remains active"),
                             binary_sha256=binary_hash)
            return
        new_manifest = {"schema_version": 1,
                        "engines": {**existing, engine: new_record}}
        if existing:
            preserve_active_identities(STORE)
            _write(STORE, current)  # Ensure manifest formatting is consistent.
            previous = STORE / "previous.json"
            previous.write_text(json.dumps(current, separators=(",", ":")), encoding="utf-8")
        _write(STORE, new_manifest)
        _write_operation(op_id, status="completed", progress=100,
                         message="Installed and activated", binary_sha256=binary_hash)
    except Exception as exc:
        # Remove a failed, unpublished stage before attempting to persist
        # failure. Extraction can exhaust the volume and prevent the status
        # journal from being written until its scratch directory is reclaimed.
        if stage is not None:
            shutil.rmtree(stage, ignore_errors=True)
            stage = None
        # No raw paths, URLs, command output or credentials in the UI.
        if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
            reason = ("Not enough free space in the engine store. Existing versions have not "
                      "been removed. Free space and check installed versions before retrying.")
        else:
            reason = str(exc) if isinstance(exc, ValueError) else (
                f"Installer failed during {OPERATIONS.get(op_id, {}).get('status', 'unknown')} "
                f"({type(exc).__name__})."
            )
        LOGGER.error("Engine installation %s %s failed: %s", engine, version, reason[:180])
        try:
            _write_operation(op_id, status="failed", message=reason[:180], progress=0)
        except OSError:
            # The in-memory operation is already marked failed. On restart
            # the existing journal's unfinished operation is marked failed.
            LOGGER.error("Could not persist failed engine installation status.")
    finally:
        if stage is not None:
            shutil.rmtree(stage, ignore_errors=True)


def _install_community_anycubic(op_id, release):
    """Install only a reviewed exact community archive, never its AppRun.

    A community build is a distinct provenance and remains feature-unqualified
    until its *installed* native executable receives independent suite evidence.
    Any upgrade to an installed version requires explicit removal; never
    replace another distribution in-place.
    """
    from .anycubic_community_inspection import inspect_tree, sha256_file
    engine = "anycubicslicernext"
    stage = None
    version = release.get("version", "?")
    try:
        if not verify_community_release(release):
            raise ValueError("Anycubic community distribution is not independently reviewed.")
        version = release["version"]
        base = STORE / "versions" / engine
        target = base / version
        if any(p.is_symlink() for p in (STORE, STORE / "versions", base, target)):
            raise ValueError("Unsafe Anycubic engine store path.")
        base.mkdir(parents=True, exist_ok=True)
        if target.exists():
            raise ValueError("An Anycubic installation already owns this version; no in-place overwrite.")
        stage = Path(tempfile.mkdtemp(prefix=".stage-", dir=base))
        archive = stage / "community.AppImage"
        _write_operation(op_id, status="downloading", progress=2,
                         message="Downloading exact reviewed community AppImage")
        _download(release, archive, lambda p: _write_operation(op_id, progress=p))
        _write_operation(op_id, status="verifying", progress=68,
                         message="Statically inspecting community payload without AppImage execution")
        candidate = stage_community_candidate(
            archive, stage / "runtime", expected_sha256=release["bundle_sha256"],
            expected_size=release["asset_size"], expected_version=version)
        archive.unlink()
        from .anycubic_community_policy import REVIEWED_NATIVE_ELF
        if (candidate["application_version"] != version
                or candidate["archive_sha256"] != release["bundle_sha256"]
                or candidate["native_elf_sha256"] != REVIEWED_NATIVE_ELF.get(
                    (release["provider"], version))):
            raise ValueError("Community native payload differs from reviewed archive and ELF.")
        launcher = stage / "runtime/AppRun"
        if launcher.is_symlink() or not launcher.is_file() or not os.access(launcher, os.X_OK):
            raise ValueError("MakerVault native community launcher is invalid.")
        # The actual Anycubic CLI writes result.json in its current working
        # directory even for --help. Never run it from the immutable native
        # library/profile tree or preserve that untrusted output in the store.
        # Use a fresh throwaway HOME/workdir, not the published runtime.
        probe_dir = stage / ".startup-probe"
        probe_dir.mkdir(mode=0o700)
        env = anycubic_display_environment({
            "HOME": str(probe_dir), "TMPDIR": str(probe_dir),
            "XDG_CONFIG_HOME": str(probe_dir / "config"),
            "XDG_CACHE_HOME": str(probe_dir / "cache"),
            "PATH": "/usr/bin:/bin", "LC_ALL": "C",
            "WEBKIT_DISABLE_DMABUF_RENDERER": "1",
        })
        _write_operation(op_id, status="staged", progress=85,
                         message="Testing community native CLI in isolated environment")
        try:
            probe = subprocess.run(
                anycubic_display_command([str(launcher), "--help"], workdir=probe_dir),
                cwd=probe_dir, env=env,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE, timeout=45, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ValueError("Community Anycubic native CLI did not start.") from exc
        finally:
            shutil.rmtree(probe_dir, ignore_errors=True)
        if probe.returncode != 0:
            raise ValueError("Community Anycubic CLI startup qualification failed.")
        digest = _sha256(launcher)
        if digest != candidate["launcher_sha256"]:
            raise ValueError("Community launcher changed after static staging.")
        # Publish worker-readable file modes before recording the installed
        # manifest. The native ELF may require an explicit +x bit that is not
        # present in the source archive; permission-only normalization must
        # never invalidate the worker's subsequently rechecked identity.
        make_runtime_worker_readable(
            stage / "runtime", required_executables=("bin/AnycubicSlicerNext",))
        from .anycubic_community_inspection import native_manifest_sha256
        observed_files = inspect_tree(stage / "runtime", version)["files"]
        source_files = candidate["staged_files"]
        if set(observed_files) != set(source_files):
            unexpected = sorted(set(observed_files) - set(source_files))
            missing = sorted(set(source_files) - set(observed_files))
            # File names are package-relative, never absolute host paths.
            raise ValueError(
                "Community native file inventory changed during CLI qualification "
                f"(added={unexpected[:2]}, missing={missing[:2]}).")
        for name, entry in observed_files.items():
            prior = source_files[name]
            for field in ("sha256", "size", "link"):
                if entry.get(field) != prior.get(field):
                    raise ValueError(
                        f"Community native payload changed after CLI qualification "
                        f"({name}: {field}).")
            if (entry.get("executable") != prior.get("executable")
                    and name != "bin/AnycubicSlicerNext"):
                raise ValueError(
                    f"Community native executable bit changed after CLI qualification "
                    f"({name}).")
        payload_digest = native_manifest_sha256(observed_files)
        (stage / "anycubic-origin.json").write_text(json.dumps({
            "source": "community-anycubic-appimage",
            "provider": release["provider"],
            "application_version": version,
            "archive_sha256": release["bundle_sha256"],
            "archive_size": release["asset_size"],
            "native_elf_sha256": candidate["native_elf_sha256"],
            "payload_manifest_sha256": payload_digest,
            "advanced_features_qualified": False,
        }, separators=(",", ":")), encoding="utf-8")
        (stage / IDENTITY).write_text(json.dumps({
            "engine": engine, "version": version,
            "binary": str(target / "runtime/AppRun"),
            "binary_sha256": digest,
        }, separators=(",", ":")), encoding="utf-8")
        audited = reviewed_community_offline_receipt(
            release, candidate, installed_launcher_sha256=digest)
        write_qualification(stage, audited if audited is not None else
                            qualification_record(engine, version, digest, cli_passed=True))
        stage.chmod(0o755)
        os.rename(stage, target)
        stage = None
        current = _manifest(STORE)
        if not automatically_activate_installed_engine(current["engines"], engine):
            _write_operation(op_id, status="completed", progress=100,
                             message="Community candidate installed; active version preserved pending reviewed native features",
                             binary_sha256=digest)
            return
        if current["engines"]:
            preserve_active_identities(STORE)
            (STORE / "previous.json").write_text(
                json.dumps(current, separators=(",", ":")), encoding="utf-8")
        _write(STORE, {"schema_version": 1,
                       "engines": {**current["engines"], engine: {
                           "binary": str(target / "runtime/AppRun"),
                           "version": version, "binary_sha256": digest}}})
        _write_operation(op_id, status="completed", progress=100,
                         message="Community native CLI installed; source-specific slicing features await review",
                         binary_sha256=digest)
    except Exception as exc:
        reason = str(exc) if isinstance(exc, ValueError) else (
            "Anycubic community installation failed (" + type(exc).__name__ + ").")
        LOGGER.error("Anycubic community install %s failed: %s", version, reason[:180])
        _write_operation(op_id, status="failed", progress=0, message=reason[:180])
    finally:
        if stage is not None:
            shutil.rmtree(stage, ignore_errors=True)


def _install_official_anycubic(op_id, release):
    """Install an unchanged official DEB, preserving all other engine versions.

    The official publisher APT URL and SHA originate in our authenticated
    catalogue, never in the user's request. Native CLI acceptance is mandatory
    for *every* version before the atomic manifest activation. Advanced
    painting and material combinations have separate per-version gates.
    """
    engine, version = "anycubicslicernext", release["version"]
    base = STORE / "versions" / engine
    target = base / version
    stage = None
    try:
        if (release.get("source") != "official-anycubic-apt"
                or not ELEGOO_RELEASE_VERSION.fullmatch(version)
                or release.get("architecture") != "linux/amd64"):
            raise ValueError("Anycubic selection does not identify an official Linux release.")
        _write_operation(op_id, status="downloading", progress=2,
                         message="Downloading checksum-identified official Anycubic DEB")
        if any(node.is_symlink() for node in (STORE, STORE / "versions", base, target)):
            raise ValueError("Unsafe Anycubic engine store path.")
        base.mkdir(parents=True, exist_ok=True)
        if target.exists():
            raise ValueError("This Anycubic engine version is already installed.")
        stage = Path(tempfile.mkdtemp(prefix=".stage-", dir=base))
        package = stage / "official-anycubic.deb"
        try:
            download_official_anycubic_deb(
                release, package, lambda percent: _write_operation(op_id, progress=percent))
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
            # Some official Anycubic CDN regions return persistent 403s.
            # A previously obtained ORIGINAL vendor DEB can be staged from
            # this same persistent engine-store volume, but only when its
            # exact SHA-256/size/version match the selected official APT
            # catalogue entry. This never trusts community AppImages.
            cached = copy_verified_official_anycubic_cache(
                release, STORE / "official-anycubic-cache", package,
                lambda percent: _write_operation(op_id, progress=percent))
            if not cached:
                # An exact-version community alternative can recover a vendor
                # package HTTP outage, but must be independently reviewed.
                # Never silently downgrade a user's selected application version.
                candidates = eligible_community_candidates(
                    discover_community_anycubic_candidates())
                selected = next((row for row in candidates
                                 if row["version"] == version), None)
                if selected is None:
                    raise ValueError(
                        "Official Anycubic package unavailable; choose an independently reviewed community version."
                    ) from exc
                shutil.rmtree(stage, ignore_errors=True)
                stage = None
                return _install_community_anycubic(op_id, selected)
        _write_operation(op_id, status="verifying", progress=69,
                         message="Validating the untouched official Anycubic package")
        candidate = stage_verified_official_deb(
            package, stage / "runtime", expected_sha256=release["bundle_sha256"])
        if candidate["application_version"] != version:
            raise ValueError("Official Anycubic application version differs from the selected release.")
        if candidate["package_version"] != release.get("package_version"):
            raise ValueError("Official Anycubic DEB control version differs from the indexed release.")
        if candidate["package_sha256"] != release["bundle_sha256"]:
            raise ValueError("Official Anycubic DEB checksum differs from the indexed release.")
        package.unlink()  # Never expose unnecessary vendor installation scripts to worker.
        launcher = stage / "runtime" / "AppRun"
        if not launcher.is_file() or launcher.is_symlink() or not os.access(launcher, os.X_OK):
            raise ValueError("Official Anycubic candidate is not executable.")
        _write_operation(op_id, status="staged", progress=85,
                         message="Checking native Anycubic CLI compatibility")
        env = {
            "HOME": str(stage), "TMPDIR": str(stage),
            "XDG_CONFIG_HOME": str(stage / "config"),
            "XDG_CACHE_HOME": str(stage / "cache"),
            "PATH": "/usr/bin:/bin", "LC_ALL": "C",
            "QT_QPA_PLATFORM": "offscreen",
            "WEBKIT_DISABLE_DMABUF_RENDERER": "1",
        }
        env = anycubic_display_environment(env)
        try:
            probe = subprocess.run(
                anycubic_display_command(
                    [str(launcher), "--help"], workdir=stage / "runtime"),
                cwd=stage / "runtime", env=env,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE, timeout=45, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ValueError("Official Anycubic native CLI did not start.") from exc
        if probe.returncode != 0:
            raise ValueError("Official Anycubic native CLI compatibility check failed.")
        digest = _sha256(launcher)
        if digest != candidate["candidate_entrypoint_sha256"]:
            raise ValueError("Anycubic staged launcher changed after extraction.")
        # Keep publisher-origin evidence separately from the active manifest's
        # launcher identity; neither a successful --help nor a DEB checksum
        # automatically qualifies all native 3MF/painting features.
        (stage / "anycubic-origin.json").write_text(json.dumps({
            "source": "official-anycubic-apt",
            "package_sha256": candidate["package_sha256"],
            "package_version": candidate["package_version"],
            "native_elf_sha256": candidate["binary_sha256"],
            "application_version": version,
            "advanced_features_qualified": False,
        }, separators=(",", ":")), encoding="utf-8")
        (stage / IDENTITY).write_text(json.dumps({
            "engine": engine, "version": version,
            "binary": str(target / "runtime" / "AppRun"),
            "binary_sha256": digest,
        }, separators=(",", ":")), encoding="utf-8")
        write_qualification(stage, qualification_record(
            engine, version, digest, cli_passed=True))
        make_runtime_worker_readable(
            stage / "runtime", required_executables=("bin/AnycubicSlicerNext",))
        stage.chmod(0o755)
        os.rename(stage, target)
        stage = None
        _write_operation(op_id, status="activating", progress=94,
                         message="Activating the validated official Anycubic version")
        current = _manifest(STORE)
        record = {"binary": str(target / "runtime" / "AppRun"),
                  "version": version, "binary_sha256": digest}
        # The shared update policy applies to Anycubic exactly as it does
        # to every other engine. An installed update remains selectable, but
        # never silently replaces a working active runtime.
        if not automatically_activate_installed_engine(current["engines"], engine):
            _write_operation(
                op_id, status="completed", progress=100,
                message="Official version installed; prior engine remains active until native feature qualification",
                binary_sha256=digest)
            return
        if current["engines"]:
            preserve_active_identities(STORE)
            previous = STORE / "previous.json"
            previous.write_text(json.dumps(current, separators=(",", ":")), encoding="utf-8")
        _write(STORE, {"schema_version": 1,
                       "engines": {**current["engines"], engine: record}})
        _write_operation(op_id, status="completed", progress=100,
                         message="Official Anycubic version installed; advanced features require qualification",
                         binary_sha256=digest)
    except Exception as exc:
        reason = str(exc) if isinstance(exc, ValueError) else (
            "Official Anycubic installation failed (" + type(exc).__name__ + ").")
        LOGGER.error("Anycubic install %s failed: %s", version, reason[:180])
        _write_operation(op_id, status="failed", progress=0, message=reason[:180])
    finally:
        if stage is not None:
            shutil.rmtree(stage, ignore_errors=True)


def _install_reviewed_prusa3(op_id, release):
    """Install only the independently reviewed permanent prerelease asset.

    No download is possible while the code-owned permanent asset pin is
    unset. Never activate a beta automatically, even on a first install.
    """
    from .prusa3_release_policy import reviewed_release, reviewed_split_package
    from .prusa3_worker_contract import REVIEWED, verify_staged_prusa3
    from .prusa3_candidate_staging import stage_reviewed_prusa3
    try:
        approved = reviewed_release(_request)
        if approved is None or release != approved:
            raise ValueError("Reviewed Prusa 3 release is not available or approved.")
        _write_operation(op_id, status="downloading", progress=2,
                         message="Downloading reviewed Prusa 3 beta package")
        if STORE.is_symlink() or not STORE.is_dir():
            raise ValueError("Unsafe Prusa 3 engine store.")
        with tempfile.TemporaryDirectory(prefix=".prusa3-download-", dir=STORE) as tmp:
            archive = Path(tmp) / "candidate.tar.gz"
            _download(approved, archive, lambda percent: _write_operation(
                op_id, status="downloading", progress=percent))
            _write_operation(op_id, status="verifying", progress=70,
                             message="Checking exact Prusa 3 package and native CLI")
            split = reviewed_split_package()
            if split is not None:
                from .prusa3_split_distribution import stage_split_prusa3
                _write_operation(op_id, status="verifying", progress=70,
                                 message="Fetching exact publisher runtime and material data")
                stage_split_prusa3(STORE, archive, REVIEWED, app_digest=split[0],
                                   app_size=split[1], full_tree_digest=split[2],
                                   qualify=verify_staged_prusa3)
            else:
                stage_reviewed_prusa3(STORE, archive, REVIEWED, approved_digest=REVIEWED.archive_sha256,
                                      qualify=verify_staged_prusa3)
        _write_operation(op_id, status="completed", progress=100,
                         message="Experimental Prusa 3 installed; select explicitly to activate",
                         binary_sha256=REVIEWED.binary_sha256)
    except Exception as exc:
        reason = str(exc) if isinstance(exc, ValueError) else (
            "Reviewed Prusa 3 installation failed (" + type(exc).__name__ + ").")
        LOGGER.error("Reviewed Prusa 3 installation failed: %s", reason[:180])
        _write_operation(op_id, status="failed", progress=0, message=reason[:180])


def _install_official_prusa(op_id, release):
    """Install unmodified upstream Prusa app+GNOME files into the shared store.

    Official Flatpak/OSTree verifies signatures in the installer subprocess.
    The separate worker never runs Flatpak, never downloads packages, and
    executes only the checked GNOME loader and native published application.
    """
    engine, version = "prusaslicer", release["version"]
    base = STORE / "versions" / engine
    target = base / version
    stage = None
    try:
        if (release.get("source") != "official-flathub"
                or not VERSION.fullmatch(version) or version.startswith("v")
                or not HEX.fullmatch(str(release.get("bundle_sha256", "")))
                or release.get("bundle_url") is not None):
            raise ValueError("Official Prusa selection identity is invalid.")
        if any(path.is_symlink() for path in (STORE, STORE / "versions", base, target)):
            raise ValueError("Unsafe official Prusa version store.")
        base.mkdir(parents=True, exist_ok=True)
        if target.exists():
            raise ValueError("This PrusaSlicer version is already installed; existing runtime preserved.")
        _write_operation(op_id, status="downloading", progress=2,
                         message="Installing GPG-authenticated official PrusaSlicer from Flathub")
        ensure_flathub(STORE)
        # Select and verify the same current published commit that the
        # authenticated catalogue offered before starting any installation.
        from .prusa_flatpak_distribution import parse_official_prusa_release
        published = parse_official_prusa_release(run_flatpak(STORE, [
            "remote-info", "--commit=" + release["bundle_sha256"],
            "flathub", "com.prusa3d.PrusaSlicer"], timeout=90))
        if (published["version"] != version
                or published["bundle_sha256"] != release["bundle_sha256"]):
            raise ValueError("Official Prusa release changed since selection.")
        _write_operation(op_id, status="downloading", progress=10,
                         message="Downloading official Prusa application and GNOME runtime")
        run_flatpak(STORE, [
            "install", "--noninteractive", "--assumeyes",
            "flathub", "com.prusa3d.PrusaSlicer"], timeout=1200)
        # Flatpak install is a no-op when another Prusa commit already
        # exists in this private installer home. Explicitly deploy the
        # requested signed commit for BOTH upgrades and downgrades.
        # This preserves each previously staged MakerVault engine version.
        _write_operation(op_id, status="downloading", progress=45,
                         message="Deploying selected signed Prusa release")
        run_flatpak(STORE, [
            "update", "--noninteractive", "--assumeyes",
            "--commit=" + release["bundle_sha256"],
            "com.prusa3d.PrusaSlicer"], timeout=1200)
        app_info, app_loc, runtime_info, runtime_loc = installed_official_prusa(STORE)
        approved = parse_official_prusa_info(app_info)
        if approved.version != version or approved.ostree_commit != release["bundle_sha256"]:
            raise ValueError("Downloaded official Prusa commit differs from selected release.")
        home = STORE / ".prusa-flatpak-installer" / ".local" / "share" / "flatpak"
        app_root = Path(app_loc) / "files"
        runtime_root = Path(runtime_loc) / "files"
        if (not app_root.resolve(strict=True).is_relative_to(home.resolve(strict=True))
                or not runtime_root.resolve(strict=True).is_relative_to(home.resolve(strict=True))):
            raise ValueError("Official Prusa files escaped the private installer source.")
        _write_operation(op_id, status="verifying", progress=65,
                         message="Checking signed Prusa and GNOME runtime identities")
        stage = Path(tempfile.mkdtemp(prefix=".prusa-upstream-", dir=base))
        active_binary = target / "flatpak-app" / "bin" / "prusa-slicer"
        metadata = stage_official_prusa(
            stage, version=version, app_files=app_root,
            runtime_files=runtime_root, app_info=app_info,
            runtime_info=runtime_info, installed_binary=active_binary)
        _write_operation(op_id, status="staged", progress=85,
                         message="Validating real native Prusa CLI extrusion")
        positive = verify_official_prusa_native(stage)
        if positive < 20:
            raise ValueError("Native Prusa release did not pass G-code acceptance.")
        write_qualification(stage, qualification_record(
            engine, version, metadata["binary_sha256"],
            cli_passed=True, single_material_gcode=True))
        stage.chmod(0o755)
        os.rename(stage, target)
        stage = None
        _write_operation(op_id, status="activating", progress=94,
                         message="Checking official PrusaSlicer version activation")
        current = _manifest(STORE)
        if not automatically_activate_installed_engine(current["engines"], engine, prerelease=release.get("prerelease") is True or "-" in version):
            _write_operation(op_id, status="completed", progress=100,
                             message=("Experimental version installed; select explicitly to activate" if release.get("prerelease") is True or "-" in version else "New version installed; existing engine version remains active"),
                             binary_sha256=metadata["binary_sha256"])
            return
        if current["engines"]:
            preserve_active_identities(STORE)
            (STORE / "previous.json").write_text(
                json.dumps(current, separators=(",", ":")), encoding="utf-8")
        _write(STORE, {"schema_version": 1, "engines": {
            **current["engines"], engine: {
                "binary": str(active_binary), "version": version,
                "binary_sha256": metadata["binary_sha256"]},
        }})
        _write_operation(op_id, status="completed", progress=100,
                         message="Official upstream PrusaSlicer installed and activated",
                         binary_sha256=metadata["binary_sha256"])
    except Exception as exc:
        reason = str(exc) if isinstance(exc, ValueError) else (
            "Official upstream Prusa installation failed (" + type(exc).__name__ + ").")
        LOGGER.error("Official Prusa installation failed: %s", reason[:180])
        _write_operation(op_id, status="failed", progress=0,
                         message=reason[:180])
    finally:
        if stage is not None:
            shutil.rmtree(stage, ignore_errors=True)


def _install_cura_preview(op_id, version):
    """Download and baseline-qualify a signed runtime; never activate it."""
    from backend.core.slicer_cura_preview_contract import cura_workbench_enabled
    from .cura_installer_adapter import managed_cura_preview_available
    from .cura_version_store import publish_cura_version

    try:
        if not managed_cura_preview_available():
            raise ValueError("Cura trust prerequisites are unavailable.")
        _write_operation(op_id, status="downloading", progress=5,
                         message="Downloading and checking the signed Cura release")
        # Do not create any active registry identities. The opt-in test
        # transport may read the sealed candidate, never write or activate it.
        root = STORE / "cura-versions"
        root.mkdir(mode=0o700, exist_ok=True)
        share = cura_workbench_enabled()
        options = {"share_with_worker": True} if share else {}
        publish_cura_version(root, version, restrict_native_network=True, **options)
        _write_operation(op_id, status="completed", progress=100,
                         message=("Cura is installed and ready to select." if share else
                                  "Cura is installed. Slicing is disabled."))
    except Exception:
        LOGGER.exception("Cura preview installation failed")
        _write_operation(op_id, status="failed", progress=0,
                         message="Could not download or qualify the signed Cura release. "
                                 "Check the version and installer logs.")


def start_cura_preview(version):
    """Queue only an exact official stable version, with no user source inputs."""
    from .cura_installer_adapter import CURA_VERSION, managed_cura_preview_available

    if (not isinstance(version, str) or not CURA_VERSION.fullmatch(version)
            or not managed_cura_preview_available()):
        raise ValueError("Cura preview installation is unavailable.")
    op_id = str(uuid.uuid4())
    with LOCK:
        if any(op["status"] not in {"completed", "failed"} for op in OPERATIONS.values()):
            raise ValueError("Another engine operation is running.")
        OPERATIONS[op_id] = {"id": op_id, "engine": "cura", "version": version,
                             "action": "install", "status": "queued", "progress": 0,
                             "message": "Waiting to prepare the signed Cura preview"}
        while len(OPERATIONS) > MAX_OPERATIONS:
            OPERATIONS.pop(next(iter(OPERATIONS)))
        _persist_operations()
        queued = dict(OPERATIONS[op_id])
    try:
        Thread(target=_install_cura_preview, args=(op_id, version), daemon=True).start()
    except RuntimeError:
        _write_operation(op_id, status="failed", message="Could not start Cura preview installer")
    return queued


def start_install(engine, version, digest):
    version_ok = (isinstance(version, str) and bool(ELEGOO_RELEASE_VERSION.fullmatch(version)) if engine in {"elegooslicer", "anycubicslicernext"}
                  else isinstance(version, str) and bool(BAMBU_RELEASE_VERSION.fullmatch(version)) if engine == "bambustudio"
                  else isinstance(version, str) and (bool(VERSION.fullmatch(version)) or version == "3.0.0-beta1") if engine == "prusaslicer"
                  else isinstance(version, str) and bool(VERSION.fullmatch(version)))
    if engine not in SUPPORTED or not version_ok or version.startswith("v") or not isinstance(digest, str) or not HEX.fullmatch(digest):
        raise ValueError("Unknown engine release.")
    with LOCK:
        if any(op["status"] not in {"completed", "failed"} for op in OPERATIONS.values()):
            raise ValueError("Another engine install is running.")
    # The catalogue endpoint already serves verified rows while refreshing.
    # Submitting an approved version must not wait for upstream discovery.
    releases = catalogue_response()["releases"]
    release = next((row for row in releases if row["engine"] == engine and
                    row["version"] == version and row["bundle_sha256"] == digest), None)
    if not release:
        raise ValueError("This engine version is not in the approved release catalogue. Refresh releases or retry later.")
    op_id = str(uuid.uuid4())
    with LOCK:
        if not _available_downloads([release]):
            raise ValueError("The publisher download is temporarily unavailable. Refresh and choose another release or retry later.")
        if any(op["status"] not in {"completed", "failed"} for op in OPERATIONS.values()):
            raise ValueError("Another engine install is running.")
        OPERATIONS[op_id] = {"id": op_id, "engine": engine, "version": version,
                             "action": "install", "status": "queued", "progress": 0,
                             "message": "Waiting to download"}
        while len(OPERATIONS) > MAX_OPERATIONS:
            key = next(iter(OPERATIONS))
            if OPERATIONS[key]["status"] not in {"completed", "failed"}:
                break
            OPERATIONS.pop(key)
        try:
            _persist_operations()
        except OSError as exc:
            # No worker has started; don't leave a permanently queued
            # operation blocking future installs when the journal is full.
            OPERATIONS.pop(op_id, None)
            raise ValueError("Could not save installation request. Check free space and installer storage.") from exc
        queued = dict(OPERATIONS[op_id])
    Thread(target=_install, args=(op_id, release), daemon=True).start()
    return queued


def _rollback_operation(op_id):
    try:
        _write_operation(op_id, status="verifying", progress=30,
                         message="Checking previous engine versions")
        rollback_store(STORE)
        _write_operation(op_id, status="completed", progress=100,
                         message="Previous engine selection restored")
    except Exception:
        _write_operation(op_id, status="failed", progress=0,
                         message="Previous versions could not be restored safely")


def start_rollback():
    previous = STORE / "previous.json"
    if previous.is_symlink() or not previous.is_file():
        raise ValueError("No previous engine selection.")
    with LOCK:
        if any(op["status"] not in {"completed", "failed"} for op in OPERATIONS.values()):
            raise ValueError("Another engine change is running.")
        op_id = str(uuid.uuid4())
        OPERATIONS[op_id] = {
            "id": op_id, "engine": "crealityprint", "version": "previous",
            "action": "rollback", "status": "queued", "progress": 0,
            "message": "Restoring previous engine selection",
        }
        _persist_operations()
        queued = dict(OPERATIONS[op_id])
    Thread(target=_rollback_operation, args=(op_id,), daemon=True).start()
    return queued



def _lifecycle_operation(op_id, engine, version, action):
    try:
        _write_operation(op_id, status="verifying", progress=30,
                         message="Checking installed engine versions")
        if action == "activate":
            activate_installed(STORE, engine, version)
            message = "Installed version activated"
        elif action == "uninstall":
            if engine == "prusaslicer":
                with PRUSA_FLATPAK_LOCK:
                    uninstall_engine(STORE, engine)
                    try:
                        from .prusa_flatpak_distribution import cleanup_official_prusa
                        cleanup_official_prusa(STORE)
                    except (OSError, ValueError) as exc:
                        LOGGER.warning("Prusa removed from engine store; upstream cache cleanup deferred: %s", str(exc)[:180])
                        _write_operation(op_id, status="completed", progress=100,
                                         message="Prusa removed; private Flatpak cache cleanup deferred. Other engines preserved.")
                        return
            else:
                uninstall_engine(STORE, engine)
            message = "Engine uninstalled; other engines preserved"
        else:
            raise ValueError("Unsupported engine operation.")
        _write_operation(op_id, status="completed", progress=100, message=message)
    except Exception as exc:
        LOGGER.warning("Engine %s %s failed: %s", action, engine, type(exc).__name__)
        _write_operation(op_id, status="failed", progress=0,
                         message="Engine operation refused; check the installed version and active jobs.")


def start_lifecycle(engine, version, action):
    if action not in {"activate", "uninstall"} or engine not in INSTALLED_ENGINE_TYPES:
        raise ValueError("Unsupported engine operation.")
    if not isinstance(version, str) or (action == "activate" and not (VERSION.fullmatch(version) or (engine == "bambustudio" and BAMBU_RELEASE_VERSION.fullmatch(version))
                                                                          or (engine == "prusaslicer" and version == "3.0.0-beta1")
                                                                          or (engine in {"elegooslicer", "anycubicslicernext"} and ELEGOO_RELEASE_VERSION.fullmatch(version)))):
        raise ValueError("Invalid installed engine version.")
    if action == "uninstall" and version != "all":
        raise ValueError("Uninstall requires an explicit all-versions selection.")
    choices = installed_versions(STORE).get(engine, [])
    if not choices or (action == "activate" and version not in {
            entry["version"] for entry in choices if not entry["active"]}):
        raise ValueError("Installed version is unavailable.")
    with LOCK:
        if any(op["status"] not in {"completed", "failed"} for op in OPERATIONS.values()):
            raise ValueError("Another engine change is running.")
        op_id = str(uuid.uuid4())
        OPERATIONS[op_id] = {
            "id": op_id, "engine": engine, "version": version,
            "action": action, "status": "queued", "progress": 0,
            "message": "Waiting for engine change",
        }
        _persist_operations()
        queued = dict(OPERATIONS[op_id])
    Thread(target=_lifecycle_operation,
           args=(op_id, engine, version, action), daemon=True).start()
    return queued


class Handler(BaseHTTPRequestHandler):
    server_version = "MakerVaultEngineInstaller/1"
    def log_message(self, *args):
        pass
    def respond(self, code, data):
        raw = json.dumps(data, separators=(",", ":")).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)
    def authenticated(self):
        return (len(TOKEN) >= 32 and hmac.compare_digest(
            self.headers.get("Authorization", ""), "Bearer " + TOKEN))
    def do_GET(self):
        from backend.core.slicer_cura_preview_contract import cura_removal_enabled
        if not self.authenticated():
            return self.respond(403, {"error": "Unauthorized"})
        if self.path in {"/catalog", "/catalog?refresh=1"}:
            try:
                return self.respond(200, catalogue_response(force=True) if self.path.endswith("?refresh=1")
                                    else catalogue_response())
            except Exception:
                return self.respond(503, {"error": "Official engine releases are unavailable."})
        if self.path == "/cura-preview-releases":
            from .cura_installer_adapter import list_official_cura_preview_releases
            try:
                versions = list_official_cura_preview_releases()
            except (OSError, ValueError):
                return self.respond(503, {"error": "Cura preview releases are unavailable."})
            return self.respond(200, {"versions": versions})
        if self.path == "/status":
            from .cura_installer_adapter import managed_cura_preview_available
            with LOCK:
                # Snapshot before scanning the store so a newly terminal
                # operation is never paired with pre-operation inventory.
                operations = [dict(row) for row in list(OPERATIONS.values())[-30:]]
            versions = installed_versions(STORE)
            return self.respond(200, {"operations": operations,
                                      "installed_versions": versions,
                                      "cura_preview_install_available": managed_cura_preview_available(),
                                      "cura_removal_enabled": cura_removal_enabled(),
                                      "compatibility": installed_qualification_reports(STORE, versions),
                                      "github_token_configured": bool(_github_token()),
                                      "github_token_environment": bool(os.environ.get("MAKERVAULT_GITHUB_TOKEN", "").strip()),
                                      "rollback_available": (STORE / "previous.json").is_file()})
        return self.respond(404, {"error": "Not found"})
    def do_POST(self):
        from backend.core.slicer_cura_preview_contract import cura_removal_enabled
        if self.path not in {"/install", "/rollback", "/activate", "/uninstall", "/github-token", "/profile-metadata", "/native-profiles", "/cura-profiles", "/cura-preview-install", "/cura-preview-select", "/cura-removal-status", "/cura-remove"} or not self.authenticated():
            return self.respond(403, {"error": "Unauthorized"})
        if self.path in {"/cura-removal-status", "/cura-remove"}:
            from .cura_removal_journal import removal_status, request_removal, cleanup_retired_version
            from .runner import WorkerError
            # Keep mutation disabled until matched app/worker qualification.
            if self.path == "/cura-remove" and not cura_removal_enabled():
                return self.respond(403, {"error": "Cura removal is disabled."})
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 2048:
                    raise ValueError("Invalid removal request size.")
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict) or set(data) != {"version", "receipt", "token"}:
                    raise ValueError("Invalid removal identity.")
                operation = request_removal if self.path == "/cura-remove" else removal_status
                result = operation(STORE / "cura-versions", **data)
                if result["status"] == "removed":
                    try:
                        cleanup_retired_version(STORE / "cura-versions", **data)
                    except (WorkerError, OSError, ValueError):
                        LOGGER.warning("Cura retirement confirmed; quarantine cleanup deferred.")
                return self.respond(200, result)
            except (WorkerError, ValueError, TypeError, OSError, UnicodeError):
                # Never imply a terminal rejection after a possible mutation.
                return self.respond(503, {"error": "Cura removal outcome unavailable."})
        if self.path == "/cura-preview-select":
            from .cura_version_store import select_cura_preview_version
            from .runner import WorkerError
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 2048:
                    raise ValueError("Invalid Cura preview selection size.")
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict) or set(data) != {"version"}:
                    raise ValueError("Invalid Cura preview selection.")
                selection = select_cura_preview_version(STORE / "cura-versions", data["version"])
                return self.respond(200, {"engine": "cura", "status": "preview_only",
                                          "selection": selection})
            except (WorkerError, ValueError, TypeError, OSError, UnicodeError):
                return self.respond(422, {"error": "Cura preview version unavailable."})
        if self.path == "/cura-profiles":
            from backend.core.slicer_cura_preview_contract import MAX_ARTWORK_REPLY
            from .runner import WorkerError
            # Independently authenticated, installer-owned, preview-only Cura
            # index. No path, executable or source URL may be supplied by a
            # browser, and this endpoint cannot activate a slicer version.
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 2048:
                    raise ValueError("Invalid Cura catalogue request size.")
                data = json.loads(self.rfile.read(length))
                if isinstance(data, dict) and data.get("action") == "artwork":
                    from .cura_artwork_service import read_installed_cura_artwork
                    result = read_installed_cura_artwork(STORE, data)
                else:
                    from .cura_profile_service import read_installed_cura_profiles
                    result = read_installed_cura_profiles(STORE, data)
                encoded = json.dumps(result, separators=(",", ":")).encode()
                limit = (MAX_ARTWORK_REPLY if isinstance(data, dict)
                         and data.get("action") == "artwork" else 1500 * 1024
                         if isinstance(data, dict) and (data.get("action"), data.get("operation")) ==
                         ("official-profiles", "import") else 128 * 1024)
                if len(encoded) > limit:
                    raise ValueError("Oversized Cura profile or artwork response.")
                return self.respond(200, result)
            except (WorkerError, ValueError, TypeError, OSError, UnicodeError):
                return self.respond(422, {"error": "Cura candidate profile selection unavailable."})
        if self.path == "/native-profiles":
            # Read-only, auth-protected native-profile IPC. Browser clients
            # supply only exact typed selectors, never paths or URLs; the
            # approved engine store owns the source identity.
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 2048:
                    raise ValueError("Invalid native catalogue request size.")
                data = json.loads(self.rfile.read(length))
                from .anycubic_profile_service import read_installed_anycubic_catalogue
                from .anycubic_profile_bundle import AnycubicBundleError
                result = read_installed_anycubic_catalogue(STORE, data)
                encoded = json.dumps(result, separators=(",", ":")).encode()
                if len(encoded) > 6 * 1024 * 1024:
                    raise ValueError("Native catalogue response exceeds its size limit.")
                return self.respond(200, result)
            except (ValueError, TypeError, OSError, UnicodeError):
                return self.respond(422, {"error": "Native installed profile selection unavailable."})
        if self.path == "/native-profiles":
            # Read-only, auth-protected native-profile IPC. Browser clients
            # supply only exact typed selectors, never paths or URLs; the
            # approved engine store owns the source identity.
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 2048:
                    raise ValueError("Invalid native catalogue request size.")
                data = json.loads(self.rfile.read(length))
                from .anycubic_profile_service import read_installed_anycubic_catalogue
                from .anycubic_profile_bundle import AnycubicBundleError
                result = read_installed_anycubic_catalogue(STORE, data)
                encoded = json.dumps(result, separators=(",", ":")).encode()
                if len(encoded) > 6 * 1024 * 1024:
                    raise ValueError("Native catalogue response exceeds its size limit.")
                return self.respond(200, result)
            except (ValueError, TypeError, OSError, UnicodeError):
                return self.respond(422, {"error": "Native installed profile selection unavailable."})
        if self.path == "/rollback":
            try:
                return self.respond(202, {"operation": start_rollback()})
            except ValueError:
                return self.respond(409, {"error": "Rollback is not available."})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 2048:
                return self.respond(413, {"error": "Invalid request size"})
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("Invalid engine selection.")
            if self.path == "/profile-metadata":
                if set(data) != {"source", "resource"}:
                    raise ValueError("Invalid profile metadata request.")
                return self.respond(200, _profile_metadata(data["source"], data["resource"]))
            if self.path == "/github-token":
                if set(data) != {"token"}:
                    raise ValueError("Invalid credential request.")
                _set_github_token(data["token"])
                return self.respond(200, {"configured": bool(_github_token())})
            if self.path == "/cura-preview-install":
                if set(data) != {"version"}:
                    raise ValueError("Invalid Cura preview release selection.")
                result = start_cura_preview(data["version"])
            elif self.path == "/install":
                if set(data) != {"engine", "version", "bundle_sha256"}:
                    raise ValueError("Invalid release selection.")
                result = start_install(data["engine"], data["version"], data["bundle_sha256"])
            else:
                if set(data) != {"engine", "version"}:
                    raise ValueError("Invalid installed engine selection.")
                result = start_lifecycle(data["engine"], data["version"],
                                         self.path.removeprefix("/"))
        except (ValueError, KeyError, TypeError):
            return self.respond(400, {"error": "Requested version is not available or another update is running."})
        except Exception:
            return self.respond(503, {"error": "Official release service is unavailable."})
        return self.respond(202, {"operation": result})


def bootstrap_existing_orca():
    """Import the exact staging Orca binary rather than a different bundled one.

    Its staging manifest provides the originally validated SHA-256. Only the
    already-configured local AppImage is read, never a user-supplied path.
    """
    staging = Path("/opt/staging-orca")
    manifest = staging / "manifest.json"
    binary = staging / "orcaslicer.AppImage"
    if not manifest.exists():
        root = STORE / "versions" / "orcaslicer" / APPROVAL_VERSION
        if not root.exists():
            seed_bundled_orca(store=STORE)
        activate(STORE, engine="orcaslicer", version=APPROVAL_VERSION,
                 sha256=EXPECTED_ORCA_SHA)
        return
    if (staging.is_symlink() or binary.is_symlink() or manifest.is_symlink()
            or not binary.is_file() or not manifest.is_file()):
        raise ValueError("Existing Orca stage is unsafe.")
    if manifest.stat().st_size > 16384:
        raise ValueError("Existing Orca stage manifest is oversized.")
    entries = json.loads(manifest.read_text(encoding="utf-8")).get("engines", {})
    item = entries.get("orcaslicer")
    if not isinstance(item, dict):
        raise ValueError("No existing staged Orca engine.")
    version = item.get("version")
    digest = item.get("binary_sha256")
    if (not isinstance(version, str) or not VERSION.fullmatch(version)
            or not isinstance(digest, str) or not HEX.fullmatch(digest)
            or item.get("binary") != "/opt/engines/orcaslicer.AppImage"
            or _sha256(binary) != digest):
        raise ValueError("Existing Orca SHA-256 does not match staged identity.")
    target = STORE / "versions" / "orcaslicer" / version
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        stage = Path(tempfile.mkdtemp(prefix=".orca-", dir=target.parent))
        try:
            shutil.copy2(binary, stage / "orcaslicer.AppImage")
            (stage / "orcaslicer.AppImage").chmod(0o555)
            result = subprocess.run([str(stage / "orcaslicer.AppImage"),
                                     "--appimage-extract"], cwd=stage,
                env={"HOME": str(stage), "TMPDIR": str(stage),
                     "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL, timeout=240, check=False)
            if result.returncode != 0 or not (stage / "squashfs-root" / "AppRun").exists():
                raise ValueError("Existing Orca AppImage extraction failed.")
            os.rename(stage, target)
        finally:
            if stage.exists():
                shutil.rmtree(stage)
    activate(STORE, engine="orcaslicer", version=version, sha256=digest)


def repair_active_bambu_runtime_permissions():
    """Repair legacy Bambu AppImage directories as installer UID, not worker.

    Previously published extracted trees could retain 0700 directories and
    appear healthy despite failing native slicing for worker UID 10001.
    Reapply the read-only publication policy only to an exact, pinned active
    Bambu installation. No reinstallation or engine manifest rewrite.
    """
    active = STORE / "active.json"
    if active.is_symlink() or not active.is_file():
        return
    manifest = _manifest(STORE)
    record = manifest.get("engines", {}).get("bambustudio")
    if not isinstance(record, dict) or record.get("version") != BAMBU_VERSION:
        return
    root = STORE / "versions" / "bambustudio" / BAMBU_VERSION / "squashfs-root"
    binary = root / "bin" / "bambu-studio"
    if (record.get("binary") != str(root / "AppRun")
            or record.get("binary_sha256") != BAMBU_RUNTIME_SHA256
            or root.is_symlink() or not root.is_dir()
            or binary.is_symlink() or not binary.is_file()
            or _sha256(binary) != BAMBU_RUNTIME_SHA256):
        # Repair is best-effort maintenance, not an installation admission
        # gate. An older active manifest may identify a different pinned
        # launcher, or its runtime may be unavailable. Leave the store
        # untouched and allow the already-installed other engines to start.
        # The worker independently verifies active runtime identities.
        LOGGER.warning(
            "Skipping Bambu runtime permissions repair: pinned identity is not verified.")
        return
    make_runtime_worker_readable(
        root, required_executables=("bin/bambu-studio",))
    LOGGER.info("Verified Bambu runtime subtree traversal for the unprivileged worker.")


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    if len(TOKEN) < 32 or STORE.is_symlink() or not STORE.is_dir():
        raise SystemExit("Installer requires a restricted engine volume and a strong token.")
    if not os.access(STORE, os.W_OK):
        raise SystemExit("Engine-store volume is not writable by installer user.")
    # Preserve the already-working OrcaSlicer installation when an additional
    # engine is first installed; otherwise the new active manifest would
    # accidentally hide Orca. Bootstrap once from the pinned bundle.
    if not (STORE / "active.json").exists():
        bootstrap_existing_orca()
    repair_active_bambu_runtime_permissions()
    _restore_operations()
    _discard_legacy_plaintext_github_token()
    server = ThreadingHTTPServer(("0.0.0.0", 8091), Handler)
    Thread(target=_catalogue_recovery_loop, daemon=True).start()
    server.serve_forever()


if __name__ == "__main__":
    main()
