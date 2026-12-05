"""Official Anycubic APT release discovery and exact-DEB retrieval.

Vendor package *discovery* is not native feature qualification. Only Anycubic's
allowlisted HTTPS origin is contacted; no community build, guessed URL,
redirect or user-provided download target enters the managed engine store.
"""
import hashlib
import hmac
import math
from pathlib import Path
import re
import urllib.request

from .anycubic_release_index import (
    AnycubicReleaseIndexError, parse_packages_index, validate_official_package_url,
    PACKAGE_LIMIT,
)

INDEX_URL = "https://cdn-universe-slicer.anycubic.com/prod/dists/noble/main/binary-amd64/Packages"
APP_VERSION = re.compile(r"(?:^|/)AnycubicSlicerNext_linux-v([0-9]+(?:\.[0-9]+){3})-[0-9]{8,14}\.deb$")
MAX_DOWNLOAD = 650 * 1024 * 1024


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise AnycubicReleaseIndexError("The official Anycubic CDN redirected a package request.")


def _open_exact(url, *, timeout=35):
    request = urllib.request.Request(
        url, headers={"User-Agent": "MakerVault-Anycubic-Official/1",
                      "Accept": "application/octet-stream"})
    return urllib.request.build_opener(_NoRedirect).open(request, timeout=timeout)


def official_anycubic_releases(raw):
    """Expose every unambiguous version from a vendor APT index.

    Debian's Version is *not* the installed app version. Only the native
    four-component version encoded in a recognised official package filename
    may be shown; extraction later checks build-version.txt exactly.
    """
    releases = {}
    for entry in parse_packages_index(raw):
        match = APP_VERSION.search(entry["download_url"])
        if match is None or entry["size_bytes"] > MAX_DOWNLOAD:
            continue  # Unknown naming/layout needs review, not a guessed version.
        version = match.group(1)
        candidate = {
            "engine": "anycubicslicernext", "version": version,
            "bundle_sha256": entry["package_sha256"],
            "bundle_url": validate_official_package_url(entry["download_url"]),
            "binary_sha256": entry["package_sha256"],
            "asset_size": entry["size_bytes"],
            "architecture": "linux/amd64", "source": "official-anycubic-apt",
            "package_version": entry["package_version"],
            "notes": "Official Anycubic Ubuntu 24.04 DEB; native features require per-version qualification",
        }
        if version in releases and releases[version] != candidate:
            raise AnycubicReleaseIndexError(
                "Conflicting official Anycubic packages share an application version.")
        releases[version] = candidate
    return [releases[key] for key in sorted(
        releases, key=lambda x: tuple(int(v) for v in x.split(".")), reverse=True)]


def discover_official_anycubic_versions():
    with _open_exact(INDEX_URL, timeout=18) as response:
        if response.geturl() != INDEX_URL:
            raise AnycubicReleaseIndexError("Official Anycubic APT metadata redirected.")
        raw = response.read(PACKAGE_LIMIT + 1)
    return official_anycubic_releases(raw)


def download_official_anycubic_deb(release, destination, progress):
    """Download only the exact APT-indexed vendor DEB, hash before staging."""
    if (not isinstance(release, dict) or release.get("source") != "official-anycubic-apt"
            or release.get("engine") != "anycubicslicernext"
            or not isinstance(release.get("asset_size"), int)
            or not 0 < release["asset_size"] <= MAX_DOWNLOAD
            or not isinstance(release.get("bundle_sha256"), str)
            or not re.fullmatch(r"[a-f0-9]{64}", release["bundle_sha256"])):
        raise AnycubicReleaseIndexError("Invalid selected Anycubic package identity.")
    url = validate_official_package_url(release.get("bundle_url"))
    if not APP_VERSION.search(url) or APP_VERSION.search(url).group(1) != release.get("version"):
        raise AnycubicReleaseIndexError("Official Anycubic URL and selected version disagree.")
    target = Path(destination)
    digest = hashlib.sha256()
    count = 0
    try:
        with _open_exact(url) as response, target.open("xb") as output:
            if response.geturl() != url:
                raise AnycubicReleaseIndexError("Official Anycubic package redirected.")
            while chunk := response.read(1024 * 1024):
                count += len(chunk)
                if count > release["asset_size"]:
                    raise AnycubicReleaseIndexError("Official Anycubic DEB exceeds indexed size.")
                digest.update(chunk)
                output.write(chunk)
                progress(min(65, int(count * 65 / release["asset_size"])))
        if count != release["asset_size"] or digest.hexdigest() != release["bundle_sha256"]:
            raise AnycubicReleaseIndexError("Official Anycubic package differs from indexed SHA-256.")
    except Exception:
        target.unlink(missing_ok=True)
        raise


def copy_verified_official_anycubic_cache(release, cache_dir, destination, progress):
    """Fallback for blocked publisher CDN, only with exact indexed DEB bytes.

    The persistent store's optional `official-anycubic-cache/<sha>.deb` must
    be operator populated from Anycubic's ORIGINAL unmodified package. It is
    never an executable search path, URL proxy or alternative trusted source.
    The already selected official APT catalogue entry still supplies the
    expected immutable digest, filename, version and byte count. No cache
    entry is accepted when an official release was not discovered.
    """
    from pathlib import Path
    import shutil
    if (not isinstance(release, dict)
            or release.get("source") != "official-anycubic-apt"
            or release.get("engine") != "anycubicslicernext"
            or not isinstance(release.get("asset_size"), int)
            or not 0 < release["asset_size"] <= MAX_DOWNLOAD
            or not isinstance(release.get("bundle_sha256"), str)
            or not re.fullmatch(r"[a-f0-9]{64}", release["bundle_sha256"])):
        raise AnycubicReleaseIndexError("Unverified Anycubic release cannot use local package cache.")
    url = validate_official_package_url(release.get("bundle_url"))
    match = APP_VERSION.search(url)
    if match is None or match.group(1) != release.get("version"):
        raise AnycubicReleaseIndexError("Cached Anycubic package has no matching official version.")

    root = Path(cache_dir)
    if not root.exists() and not root.is_symlink():
        return False
    if root.is_symlink() or not root.is_dir():
        raise AnycubicReleaseIndexError("Unsafe official Anycubic cache directory.")
    source = root / (release["bundle_sha256"] + ".deb")
    if not source.exists() and not source.is_symlink():
        return False
    if (source.is_symlink() or not source.is_file()
            or source.stat().st_size != release["asset_size"]):
        raise AnycubicReleaseIndexError("Cached official Anycubic package identity is invalid.")

    target = Path(destination)
    if target.exists() or target.is_symlink():
        raise AnycubicReleaseIndexError("Official Anycubic staging destination already exists.")
    digest = hashlib.sha256()
    copied = 0
    try:
        with source.open("rb") as reader, target.open("xb") as writer:
            while block := reader.read(1024 * 1024):
                copied += len(block)
                if copied > release["asset_size"]:
                    raise AnycubicReleaseIndexError("Cached Anycubic DEB exceeds official size.")
                digest.update(block)
                writer.write(block)
                progress(min(65, int(copied * 65 / release["asset_size"])))
        if (copied != release["asset_size"]
                or digest.hexdigest() != release["bundle_sha256"]):
            raise AnycubicReleaseIndexError(
                "Cached Anycubic DEB SHA-256 differs from the official index.")
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return True


# A bounded on-disk copy of *previously fetched* official APT release identities.
# This does not invent provenance and never qualifies a native executable.
INDEX_SNAPSHOT_AGE_SECONDS = 7 * 24 * 60 * 60
INDEX_SNAPSHOT_BYTES = 65536


def _checked_official_snapshot_rows(rows):
    """Verify every cached identity, not just the first selected release."""
    if not isinstance(rows, list) or not 1 <= len(rows) <= 64:
        raise AnycubicReleaseIndexError("Invalid saved Anycubic release catalogue.")
    seen = set()
    checked = []
    for row in rows:
        if not isinstance(row, dict) or set(row) != {
            "engine", "version", "bundle_sha256", "bundle_url",
            "binary_sha256", "asset_size", "architecture", "source",
            "package_version", "notes",
        }:
            raise AnycubicReleaseIndexError("Untrusted Anycubic catalogue entry.")
        if (row["engine"] != "anycubicslicernext"
                or row["architecture"] != "linux/amd64"
                or row["source"] != "official-anycubic-apt"
                or type(row["asset_size"]) is not int
                or not 0 < row["asset_size"] <= MAX_DOWNLOAD
                or not isinstance(row["bundle_sha256"], str)
                or not re.fullmatch(r"[a-f0-9]{64}", row["bundle_sha256"])
                or row["binary_sha256"] != row["bundle_sha256"]
                or not isinstance(row["package_version"], str)
                or not 0 < len(row["package_version"]) <= 80
                or not isinstance(row["notes"], str)
                or not 0 < len(row["notes"]) <= 180):
            raise AnycubicReleaseIndexError("Unverified Anycubic cached identity.")
        url = validate_official_package_url(row["bundle_url"])
        match = APP_VERSION.search(url)
        if not match or match.group(1) != row["version"]:
            raise AnycubicReleaseIndexError("Cached Anycubic release URL/version mismatch.")
        key = (row["version"], row["bundle_sha256"])
        if key in seen or any(prior["version"] == row["version"] for prior in checked):
            raise AnycubicReleaseIndexError("Conflicting cached Anycubic releases.")
        seen.add(key)
        checked.append(dict(row))
    return checked


def _snapshot_key(secret):
    # The authenticated installer token is supplied by the operator's
    # deployment environment, never read from the writable engine store.
    if not isinstance(secret, str) or len(secret) < 32:
        raise AnycubicReleaseIndexError("Official release snapshot requires installer authentication.")
    return secret.encode("utf-8")


def _snapshot_mac(record, secret):
    import json
    signed = json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
    return hmac.new(_snapshot_key(secret), signed, hashlib.sha256).hexdigest()


def save_official_anycubic_release_snapshot(rows, path, *, secret, now=None):
    """Persist only exact publisher-derived catalogue entries, never a user URL."""
    import json
    import os
    import time
    import uuid
    checked = _checked_official_snapshot_rows(rows)
    timestamp = time.time() if now is None else now
    if type(timestamp) not in (int, float) or not math.isfinite(timestamp) or timestamp <= 0:
        raise AnycubicReleaseIndexError("Invalid Anycubic release snapshot timestamp.")
    target = Path(path)
    if target.is_symlink() or not target.parent.is_dir() or target.parent.is_symlink():
        raise AnycubicReleaseIndexError("Unsafe Anycubic snapshot path.")
    record = {"schema": 1, "created": timestamp, "releases": checked}
    payload = json.dumps({**record, "hmac_sha256": _snapshot_mac(record, secret)},
                         sort_keys=True, separators=(",", ":")).encode()
    if len(payload) > INDEX_SNAPSHOT_BYTES:
        raise AnycubicReleaseIndexError("Anycubic catalogue snapshot exceeds limit.")
    temporary = target.parent / (".anycubic-catalogue-" + uuid.uuid4().hex)
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def load_official_anycubic_release_snapshot(path, *, secret, now=None):
    """Use a recent trusted-installer snapshot only when vendor HTTPS is down.

    The installed engine-store owner must match the snapshot file owner.
    World/group writable or linked files are never trusted. An old or absent
    snapshot returns no releases rather than silently extending validity.
    """
    import json
    import os
    import time
    import stat
    target = Path(path)
    if not target.exists() or target.is_symlink() or target.parent.is_symlink():
        return []
    try:
        info = target.stat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & 0o022 or not 0 < info.st_size <= INDEX_SNAPSHOT_BYTES):
            return []
        data = json.loads(target.read_bytes())
        timestamp = time.time() if now is None else now
        if (not isinstance(data, dict) or set(data) != {
                "schema", "created", "releases", "hmac_sha256"}
                or type(data["hmac_sha256"]) is not str
                or not re.fullmatch(r"[0-9a-f]{64}", data["hmac_sha256"])
                or not hmac.compare_digest(
                    data["hmac_sha256"],
                    _snapshot_mac({k: v for k, v in data.items() if k != "hmac_sha256"},
                                  secret))
                or data["schema"] != 1
                or type(data["created"]) not in (int, float)
                or type(timestamp) not in (int, float)
                or not math.isfinite(data["created"])
                or not math.isfinite(timestamp)
                or not 0 <= timestamp - data["created"] <= INDEX_SNAPSHOT_AGE_SECONDS):
            return []
        return _checked_official_snapshot_rows(data["releases"])
    except (OSError, ValueError, TypeError, OverflowError):
        return []
