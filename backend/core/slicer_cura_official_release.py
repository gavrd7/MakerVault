"""Non-installing inspection of official UltiMaker Cura release metadata.

CuraEngine's own GitHub release feed has not published the modern desktop
versions. A Cura desktop release can carry matching engine/resources, but
the executable has to be separately identified, hash-checked and audited.
Never treat an asset URL or a detached signature filename as proof of trust.
"""
from dataclasses import dataclass
import re

SOURCE = "Ultimaker/Cura"
_VERSION = re.compile(r"^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$")
_ASSET = re.compile(r"^UltiMaker-Cura-([0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3})-linux-X64\.AppImage(\.asc)?$")


class CuraReleaseError(ValueError):
    pass


@dataclass(frozen=True)
class CuraReleaseCandidate:
    version: str
    source: str
    tag: str
    appimage_name: str
    signature_name: str
    appimage_asset_id: int
    signature_asset_id: int


def inspect_official_release(release, version):
    """Return a candidate only for one exact, stable official release.

    The argument is already-fetched GitHub API JSON from SOURCE. Caller must
    authenticate the fetch source; this function performs no network I/O.
    """
    if not isinstance(version, str) or not _VERSION.fullmatch(version):
        raise CuraReleaseError("Invalid Cura release version.")
    if not isinstance(release, dict):
        raise CuraReleaseError("Invalid Cura release metadata.")
    if (release.get("tag_name") != version
            or release.get("draft") is not False
            or release.get("prerelease") is not False):
        raise CuraReleaseError("Cura release is not an exact stable version.")
    assets = release.get("assets")
    if not isinstance(assets, list) or len(assets) > 100:
        raise CuraReleaseError("Invalid Cura release asset list.")
    found = {}
    for asset in assets:
        if not isinstance(asset, dict):
            raise CuraReleaseError("Invalid Cura release asset.")
        name = asset.get("name")
        if not isinstance(name, str):
            continue
        match = _ASSET.fullmatch(name)
        if not match or match.group(1) != version:
            continue
        ident = asset.get("id")
        if type(ident) is not int or ident <= 0 or name in found:
            raise CuraReleaseError("Ambiguous Cura official release asset.")
        found[name] = ident
    basename = f"UltiMaker-Cura-{version}-linux-X64.AppImage"
    if basename not in found or basename + ".asc" not in found:
        raise CuraReleaseError("Matching official Cura AppImage/signature unavailable.")
    return CuraReleaseCandidate(
        version=version, source=SOURCE, tag=version,
        appimage_name=basename, signature_name=basename + ".asc",
        appimage_asset_id=found[basename],
        signature_asset_id=found[basename + ".asc"],
    )
