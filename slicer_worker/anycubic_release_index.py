"""Parse official Anycubic Ubuntu package metadata without guessing URLs.

Input must come from the independently pinned Anycubic APT Packages index.
This module performs no network, installation, execution or runtime approval.
Only the caller's verified metadata and an independently checked downloaded
SHA-256 can be submitted to the existing engine-store installer.
"""
import re
from urllib.parse import urlsplit

ENGINE = "anycubicslicernext"
APT_ORIGIN = "https://cdn-universe-slicer.anycubic.com"
APT_POOL = "prod/pool/main/a/anycubicslicernext/"
PACKAGE_LIMIT = 8 * 1024 * 1024
HEX = re.compile(r"^[0-9a-fA-F]{64}$")
VERSION = re.compile(r"^[0-9][0-9A-Za-z.+:~_-]{0,79}$")
PATH = re.compile(r"^(?:prod/)?pool/main/a/anycubicslicernext/[A-Za-z0-9_.+~-]+\.deb$")


class AnycubicReleaseIndexError(ValueError):
    pass


def parse_packages_index(raw):
    """Return version-addressed official amd64 DEB candidates, not approved runtimes.

    APT indices may contain multiple architectures or older builds; preserve
    each exact filename rather than constructing it from an inferred version.
    """
    if not isinstance(raw, bytes) or not 0 < len(raw) <= PACKAGE_LIMIT:
        raise AnycubicReleaseIndexError("Expected a bounded official APT Packages document.")
    try:
        content = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AnycubicReleaseIndexError("Invalid official package index encoding.") from exc
    entries = []
    indexed_paths = {}
    for paragraph in re.split(r"\n\s*\n", content.strip()):
        fields = {}
        for line in paragraph.splitlines():
            if line.startswith((" ", "\t")):
                continue  # Never accept multiline paths or digests.
            if ":" not in line:
                continue
            key, value = line.split(":", 1)
            if key in fields:
                raise AnycubicReleaseIndexError("Duplicate APT package metadata field.")
            fields[key] = value.strip()
        name = fields.get("Package", "").lower()
        if name not in ("anycubicslicernext", "anycubicslicernext-linux"):
            continue
        version = fields.get("Version", "")
        filename = fields.get("Filename", "")
        sha = fields.get("SHA256", "")
        arch = fields.get("Architecture", "")
        size = fields.get("Size", "")
        if not (VERSION.fullmatch(version) and PATH.fullmatch(filename)
                and HEX.fullmatch(sha) and arch == "amd64"
                and size.isascii() and size.isdecimal()
                and 0 < int(size) <= 1024 * 1024 * 1024):
            raise AnycubicReleaseIndexError("Incomplete or untrusted Anycubic package identity.")
        # APT Filename fields are relative to the repository root (/prod);
        # older repository snapshots can prefix prod/ explicitly. Normalize
        # only those two fixed shapes, never an arbitrary package path.
        relative_filename = filename[5:] if filename.startswith("prod/") else filename
        download_path = "prod/" + relative_filename
        # A filename must identify one immutable package. A conflicting duplicate
        # stanza (including the two accepted root-relative spellings) could make
        # the installer choose an arbitrary digest for the same download URL.
        identity = (sha.lower(), int(size), version)
        prior = indexed_paths.get(download_path)
        if prior is not None:
            if prior != identity:
                raise AnycubicReleaseIndexError("Conflicting Anycubic package index entries.")
            continue  # Identical duplicate entry, not a second release.
        indexed_paths[download_path] = identity
        entries.append({
            "engine": ENGINE, "package_version": version, "architecture": "linux/amd64",
            "filename": filename, "download_url": APT_ORIGIN + "/" + download_path,
            "package_sha256": sha.lower(), "size_bytes": int(size),
            "runtime_approved": False,
        })
    return entries


def validate_official_package_url(url):
    """Reject arbitrary URLs and origin substitutions before download."""
    if not isinstance(url, str) or len(url) > 512:
        raise AnycubicReleaseIndexError("Invalid Anycubic package URL.")
    parts = urlsplit(url)
    if (parts.scheme != "https" or parts.netloc != "cdn-universe-slicer.anycubic.com"
            or parts.username or parts.password or parts.query or parts.fragment
            or not parts.path.startswith("/prod/pool/")
            or not PATH.fullmatch(parts.path[1:])):
        raise AnycubicReleaseIndexError("Not an official indexed Anycubic package URL.")
    return url


def select_official_package(candidates, *, package_sha256=None):
    """Choose an exact indexed DEB, never infer 'latest' from Debian versions.

    APT indices legitimately contain multiple releases, and the Debian package
    version can differ from the native application build-version.txt. For a
    multi-release index require a deliberately selected immutable SHA-256.
    This is source selection only, not publisher signing or runtime approval.
    """
    if not isinstance(candidates, list) or not candidates:
        raise AnycubicReleaseIndexError("No official Anycubic Linux package candidates.")
    if package_sha256 is not None and (
            not isinstance(package_sha256, str) or not HEX.fullmatch(package_sha256)):
        raise AnycubicReleaseIndexError("Invalid selected Anycubic package checksum.")
    if package_sha256 is None:
        if len(candidates) != 1:
            raise AnycubicReleaseIndexError(
                "Select an exact indexed Anycubic package SHA-256 when multiple releases exist.")
        chosen = candidates[0]
    else:
        matches = [candidate for candidate in candidates
                   if isinstance(candidate, dict)
                   and candidate.get("package_sha256") == package_sha256.lower()]
        if len(matches) != 1:
            raise AnycubicReleaseIndexError(
                "Selected Anycubic package checksum is missing or ambiguous.")
        chosen = matches[0]
    if (not isinstance(chosen, dict) or chosen.get("engine") != ENGINE
            or chosen.get("architecture") != "linux/amd64"
            or chosen.get("runtime_approved") is not False
            or not isinstance(chosen.get("size_bytes"), int)
            or not 0 < chosen["size_bytes"] <= 1024 * 1024 * 1024
            or not isinstance(chosen.get("package_sha256"), str)
            or not HEX.fullmatch(chosen["package_sha256"])):
        raise AnycubicReleaseIndexError("Invalid selected Anycubic package identity.")
    validate_official_package_url(chosen.get("download_url"))
    return chosen
