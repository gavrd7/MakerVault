"""Application-side Prusa 3 release gate; independent of installer validation.

Set the same exact permanent tag/asset in this module and the installer only
after the maintainer approves publication and the public metadata/bytes match
the independently reviewed receipt. A temporary Actions artifact is not an
installable release. No environment override or caller-supplied URL.
"""
import re

from .slicer_prusa3_stock import VERSION, BINARY_SHA256

SOURCE = "makervault-reviewed-prusa3"
ARCHIVE_SHA256 = "6213d07863a19821557e734b7a17a1fed7d82037f191258782ca30d48f8aa82a"
ARCHIVE_SIZE = 551512942
APPROVED_ASSET = None


def is_prusa3_version(engine, version):
    return engine == "prusaslicer" and isinstance(version,str) and version.startswith("3.")


def approved_url():
    if APPROVED_ASSET is None:
        return None
    if not isinstance(APPROVED_ASSET,tuple) or len(APPROVED_ASSET)!=2:
        return None
    tag,asset=APPROVED_ASSET
    if (not isinstance(tag,str) or not re.fullmatch(r"[A-Za-z0-9._+-]{1,80}",tag)
            or not isinstance(asset,str) or not re.fullmatch(r"[A-Za-z0-9._+-]{1,160}\.tar\.gz",asset)):
        return None
    return f"https://github.com/gavrd7/MakerVault/releases/download/{tag}/{asset}"


def approved_prusa3_release(row):
    url=approved_url()
    return (url is not None and isinstance(row,dict)
            and row.get("engine")=="prusaslicer" and row.get("version")==VERSION
            and row.get("source")==SOURCE and row.get("architecture")=="linux/amd64"
            and row.get("bundle_url")==url and row.get("bundle_sha256")==ARCHIVE_SHA256
            and type(row.get("asset_size")) is int and row["asset_size"]==ARCHIVE_SIZE
            and row.get("binary_sha256")==BINARY_SHA256 and row.get("prerelease") is True)


def prusa3_runtime_admitted(engine,version,digest):
    if not is_prusa3_version(engine,version):
        return True
    return approved_url() is not None and version==VERSION and digest==BINARY_SHA256
