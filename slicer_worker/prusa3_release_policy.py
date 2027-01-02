"""Permanent Prusa 3 release admission for the reviewed exact beta.

The maintainer-approved permanent asset matches the independently reviewed
application-only package. A temporary Actions artifact is never installable.
No environment override, arbitrary browser URL or source-only discovery.
"""
import json
import re

from .prusa3_worker_contract import REVIEWED

SOURCE = "makervault-reviewed-prusa3"
# Maintainer-approved publicly verified immutable prerelease.
APPROVED_ASSET = ("prusaslicer-3.0.0-beta1-mv1", "prusaslicer-3.0.0-beta1-mv1-linux-amd64.tar.gz")
# Independently qualified application-only identity (not an admission).
REVIEWED_SPLIT_PACKAGE = (
    "26121f3ee4784d05d486e8ae470e5b15ad1283189c3bb75dce8a7be873d66550",
    147461603,
    "10171099c9e3d7eae33b002f0ae8e8c5296ac1a8094a7c30920ca6fa5ae057f8",
)
# Runtime and vendor material files are fetched directly from their publishers.
SPLIT_PACKAGE = REVIEWED_SPLIT_PACKAGE


def reviewed_split_package():
    if SPLIT_PACKAGE is None:
        return None
    if SPLIT_PACKAGE != REVIEWED_SPLIT_PACKAGE:
        raise ValueError("Invalid reviewed Prusa 3 application-only identity.")
    return SPLIT_PACKAGE


def reviewed_release(request):
    if APPROVED_ASSET is None:
        return None
    tag, asset = APPROVED_ASSET
    if (not re.fullmatch(r"[A-Za-z0-9._+-]{1,80}", tag)
            or not re.fullmatch(r"[A-Za-z0-9._+-]{1,160}\.tar\.gz", asset)):
        raise ValueError("Invalid reviewed Prusa 3 permanent release pin.")
    repo = "gavrd7/MakerVault"
    with request(f"https://api.github.com/repos/{repo}/releases/tags/{tag}") as response:
        release = json.load(response)
    if (not isinstance(release, dict) or release.get("tag_name") != tag
            or release.get("draft") is not False or release.get("prerelease") is not True
            or not isinstance(release.get("assets"), list)):
        return None
    url = f"https://github.com/{repo}/releases/download/{tag}/{asset}"
    matches = [row for row in release["assets"] if isinstance(row, dict) and row.get("name") == asset]
    if len(matches) != 1:
        return None
    row = matches[0]
    split = reviewed_split_package()
    digest, size = split[:2] if split else (REVIEWED.archive_sha256, REVIEWED.archive_size)
    if (row.get("browser_download_url") != url or row.get("digest") != "sha256:" + digest
            or type(row.get("size")) is not int or row["size"] != size):
        return None
    return {"engine": "prusaslicer", "version": REVIEWED.version, "source": SOURCE,
            "architecture": "linux/amd64", "bundle_url": url,
            "bundle_sha256": digest, "asset_size": size,
            "binary_sha256": REVIEWED.binary_sha256, "prerelease": True,
            "notes": "Experimental MakerVault-reviewed Prusa 3 source build; stock STL only."}
