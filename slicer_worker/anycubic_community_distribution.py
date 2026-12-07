"""Discover community AppImage candidates without authorizing execution.

Only fixed repositories and exact release asset identities are recognized.
GitHub's digest is discovery metadata, not an independent approval.
"""
import json
import re
import urllib.request

PROVIDERS = ("MineTech13/anycubic-slicer-next", "develonrails/anycubic-slicer-next")
VERSION = re.compile(r"[0-9]{1,6}(?:\.[0-9]{1,6}){3}")
DIGEST = re.compile(r"sha256:([a-f0-9]{64})")
MAX_METADATA = 2 * 1024 * 1024
MAX_ASSET = 650 * 1024 * 1024


def community_candidates(provider, releases):
    """Return stable x86_64 candidates, never installer approval records."""
    if provider not in PROVIDERS or not isinstance(releases, list):
        raise ValueError("Invalid community release source")
    result = []
    for release in releases:
        if not isinstance(release, dict) or release.get("draft") is not False or release.get("prerelease") is not False:
            continue
        tag = release.get("tag_name")
        if not isinstance(tag, str):
            continue
        version = tag.removeprefix("v")
        if not VERSION.fullmatch(version):
            continue
        name = f"AnycubicSlicer-{version}-x86_64.AppImage"
        url = f"https://github.com/{provider}/releases/download/{tag}/{name}"
        assets = release.get("assets")
        if not isinstance(assets, list):
            continue
        matches = [a for a in assets if isinstance(a, dict) and a.get("name") == name]
        if len(matches) != 1:
            continue
        asset = matches[0]
        digest = asset.get("digest")
        size = asset.get("size")
        if (not isinstance(digest, str) or not DIGEST.fullmatch(digest)
                or type(size) is not int or not 0 < size <= MAX_ASSET
                or asset.get("browser_download_url") != url):
            continue
        result.append({"engine": "anycubicslicernext", "version": version,
                       "architecture": "linux/amd64", "provider": provider,
                       "source": "community-anycubic-appimage", "bundle_url": url,
                       "bundle_sha256": digest[7:], "asset_size": size,
                       "runtime_approved": False})
    return result


def order_candidates(rows):
    """Newest numeric application version first, with stable provider tie-break."""
    return sorted(rows, key=lambda row: (
        tuple(int(part) for part in row["version"].split(".")),
        -PROVIDERS.index(row["provider"])), reverse=True)


def discover_community_anycubic_candidates():
    """Bounded public GitHub discovery; an outage at one source is independent."""
    rows = []
    for provider in PROVIDERS:
        url = f"https://api.github.com/repos/{provider}/releases?per_page=30"
        request = urllib.request.Request(url, headers={
            "Accept": "application/vnd.github+json", "User-Agent": "MakerVault"})
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                if response.geturl() != url:
                    continue
                raw = response.read(MAX_METADATA + 1)
            if len(raw) > MAX_METADATA:
                continue
            rows.extend(community_candidates(provider, json.loads(raw)))
        except (OSError, ValueError):
            continue
    return order_candidates(rows)
