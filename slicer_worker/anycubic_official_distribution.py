"""Official Anycubic APT release discovery and exact-DEB retrieval.

Vendor package *discovery* is not native feature qualification. Only Anycubic's
allowlisted HTTPS origin is contacted; no community build, guessed URL,
redirect or user-provided download target enters the managed engine store.
"""
import hashlib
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
