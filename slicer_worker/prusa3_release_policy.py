"""Permanent Prusa 3 release admission is closed until maintainer approval.

The temporary Actions artifact and independently reviewed source bytes do
not constitute a permanent download. In a later reviewed commit, set the
exact release tag/asset pair only after approved publication. No environment
override, arbitrary browser URL or source-only discovery.
"""
import json
import re

from .prusa3_worker_contract import REVIEWED

SOURCE = "makervault-reviewed-prusa3"
# Maintainer approval and actual permanent asset publication are outstanding.
APPROVED_ASSET = None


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
    if (row.get("browser_download_url") != url or row.get("digest") != "sha256:" + REVIEWED.archive_sha256
            or type(row.get("size")) is not int or row["size"] != REVIEWED.archive_size):
        return None
    return {"engine": "prusaslicer", "version": REVIEWED.version, "source": SOURCE,
            "architecture": "linux/amd64", "bundle_url": url,
            "bundle_sha256": REVIEWED.archive_sha256, "asset_size": REVIEWED.archive_size,
            "binary_sha256": REVIEWED.binary_sha256, "prerelease": True,
            "notes": "Experimental MakerVault-reviewed Prusa 3 source build; stock STL only."}
