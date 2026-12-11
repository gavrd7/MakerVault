"""Installer-facing, non-installing official Cura Linux release identity.

Only the authenticated Ultimaker/Cura GitHub release API may supply these
records. A version/name/URL supplied by a browser cannot be used as a release
candidate. The detached signature still MUST be checked against the
independently trusted official public key before extraction.
"""
from dataclasses import dataclass
import re

SOURCE = "Ultimaker/Cura"
_VERSION = re.compile(r"^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$")
_DIGEST = re.compile(r"^sha256:([0-9a-f]{64})$")
MAX_APPIMAGE = 1024 * 1024 * 1024
MAX_SIGNATURE = 64 * 1024


class CuraReleaseIdentityError(ValueError):
    """Upstream metadata is ambiguous, incomplete or not an official release."""


@dataclass(frozen=True)
class CuraOfficialReleaseIdentity:
    source: str
    version: str
    image_name: str
    image_url: str
    image_sha256: str
    image_size: int
    signature_name: str
    signature_url: str
    signature_sha256: str
    signature_size: int


def inspect_cura_official_release(release, version):
    """Require exact stable tag, fixed names, fixed download host and checksums."""
    if (not isinstance(version, str) or not _VERSION.fullmatch(version)
            or not isinstance(release, dict)
            or release.get("tag_name") != version
            or release.get("draft") is not False
            or release.get("prerelease") is not False):
        raise CuraReleaseIdentityError("Cura official version is not a stable exact tag.")
    assets = release.get("assets")
    if not isinstance(assets, list) or not 2 <= len(assets) <= 120:
        raise CuraReleaseIdentityError("Cura official asset catalogue is invalid.")
    name = f"UltiMaker-Cura-{version}-linux-X64.AppImage"
    expected = {
        name: MAX_APPIMAGE,
        name + ".asc": MAX_SIGNATURE,
    }
    rows = {}
    for asset in assets:
        if not isinstance(asset, dict):
            raise CuraReleaseIdentityError("Malformed Cura official release asset.")
        label = asset.get("name")
        if not isinstance(label, str):
            raise CuraReleaseIdentityError("Invalid Cura official asset name.")
        if label not in expected:
            continue
        if label in rows:
            raise CuraReleaseIdentityError("Duplicate Cura official release asset.")
        official_url = f"https://github.com/{SOURCE}/releases/download/{version}/{label}"
        sha = asset.get("digest")
        size = asset.get("size")
        if (asset.get("browser_download_url") != official_url
                or type(size) is not int or not 0 < size <= expected[label]
                or not isinstance(sha, str) or not _DIGEST.fullmatch(sha)
                or type(asset.get("id")) is not int or asset["id"] <= 0):
            raise CuraReleaseIdentityError("Unsafe Cura official release asset identity.")
        rows[label] = (official_url, sha[7:], size)
    if set(rows) != set(expected):
        raise CuraReleaseIdentityError("Official Cura signed Linux asset pair missing.")
    image = rows[name]
    signature = rows[name + ".asc"]
    return CuraOfficialReleaseIdentity(
        source=SOURCE, version=version, image_name=name,
        image_url=image[0], image_sha256=image[1], image_size=image[2],
        signature_name=name + ".asc",
        signature_url=signature[0], signature_sha256=signature[1],
        signature_size=signature[2],
    )
