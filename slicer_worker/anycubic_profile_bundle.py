"""Version-pinned Anycubic native preset catalogue from an installed vendor runtime.

A trusted, checksum-approved official DEB can ship newer Kobra X profiles
than public GitHub source. Use exact installed application version and read
only bundled resources. No network fallback or cross-version profile mixing.
"""
import hashlib
import json
from pathlib import Path
from pathlib import PurePosixPath
import re


ENGINE = "anycubicslicernext"
KIND_KEYS = {
    "printer": ("machine_list", "machine"),
    "process": ("process_list", "process"),
    "filament": ("filament_list", "filament"),
}
VENDOR = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_ -]{0,79}$")
VERSION = re.compile(r"^[0-9]+(?:\.[0-9]+){3}$")


class AnycubicBundleError(ValueError):
    pass


def _file(root, relative, limit):
    target = root / relative
    if target.is_symlink() or not target.is_file() or not target.resolve().is_relative_to(root.resolve()):
        raise AnycubicBundleError("Unsafe or absent native Anycubic resource.")
    size = target.stat().st_size
    if not 0 < size <= limit:
        raise AnycubicBundleError("Unexpected native Anycubic resource size.")
    return target.read_bytes()


def _package_root(path, version):
    root = Path(path)
    if root.is_symlink() or not root.is_dir() or not VERSION.fullmatch(version):
        raise AnycubicBundleError("Invalid version-pinned Anycubic runtime.")
    raw = _file(root, "resources/build-version.txt", 80)
    if raw.decode("utf-8", errors="strict").strip() != version:
        raise AnycubicBundleError("Anycubic preset resources differ from the installed version.")
    profiles = root / "resources/profiles"
    if (profiles.is_symlink() or not profiles.is_dir() or
            not profiles.resolve().is_relative_to(root.resolve())):
        raise AnycubicBundleError("Unsafe bundled vendor profile directory.")
    return profiles


def _vendor_root(root, vendor):
    if not isinstance(vendor, str) or not VENDOR.fullmatch(vendor):
        raise AnycubicBundleError("Invalid installed vendor.")
    folder = root / vendor
    if folder.is_symlink() or not folder.is_dir() or folder.resolve().parent != root.resolve():
        raise AnycubicBundleError("Unsafe or absent installed vendor.")
    return folder


def _entries(path, version, kind, vendor="Anycubic"):
    if kind not in KIND_KEYS:
        raise AnycubicBundleError("Unknown native profile kind.")
    root = _package_root(path, version)
    _vendor_root(root, vendor)
    index = json.loads(_file(root, vendor + ".json", 512 * 1024).decode("utf-8-sig"))
    if not isinstance(index, dict) or index.get("name") != vendor:
        raise AnycubicBundleError("Invalid native vendor catalogue.")
    key, folder = KIND_KEYS[kind]
    records = index.get(key)
    if not isinstance(records, list) or not records or len(records) > 5000:
        raise AnycubicBundleError("Native Anycubic catalogue is absent or oversized.")
    rows = []
    identities = set()
    for entry in records:
        if not isinstance(entry, dict):
            raise AnycubicBundleError("Invalid Anycubic preset entry.")
        name = entry.get("name")
        source = entry.get("sub_path")
        if not isinstance(name, str) or not 0 < len(name) <= 200 or not isinstance(source, str):
            raise AnycubicBundleError("Invalid Anycubic preset identity.")
        p = PurePosixPath(source)
        if (not 2 <= len(p.parts) <= 5 or p.parts[0] != folder
                or p.suffix != ".json" or any(part in (".", "..") for part in p.parts)
                or any(c in source for c in "\\?%#") or source.startswith("/")):
            raise AnycubicBundleError("Untrusted Anycubic catalogue path.")
        identity = (name, source)
        if identity in identities:
            raise AnycubicBundleError("Duplicate Anycubic profile identity.")
        identities.add(identity)
        # Large official catalogues may contain thousands of presets.
        # Resolve and hash only the visible 40 results, never thousands of
        # user-controlled files during a single browse request.
        rows.append({"name": name, "sub_path": source})
    return root, rows


def search_installed_anycubic_profiles(path, *, version, kind, query="", offset=0, vendor="Anycubic"):
    """Read-only profile list; candidate import remains a separate operation."""
    if (not isinstance(query, str) or len(query) > 80
            or type(offset) is not int or not 0 <= offset <= 5000):
        raise AnycubicBundleError("Invalid Anycubic native profile search.")
    root, rows = _entries(path, version, kind, vendor)
    matches = [row for row in rows if query.casefold() in row["name"].casefold()]
    matches.sort(key=lambda row: (row["name"].casefold(), row["sub_path"].casefold()))
    selected = []
    for row in matches[offset:offset + 40]:
        contents = _file(_vendor_root(root, vendor), row["sub_path"], 1024 * 1024)
        obj = json.loads(contents.decode("utf-8-sig"))
        if not isinstance(obj, dict) or obj.get("name") != row["name"]:
            raise AnycubicBundleError("Bundled Anycubic profile identity disagrees with index.")
        selected.append({**row, "sha256": hashlib.sha256(contents).hexdigest()})
    return {
        "engine": ENGINE, "vendor": vendor,
        "engine_version": version,
        "kind": kind,
        "source": "installed-official-vendor-runtime",
        "profiles": selected,
        "total_matches": len(matches),
        "import_status": "candidate_only",
    }


def installed_vendors(path, version, kind):
    """Discover only real, bounded manifests from the exact approved package."""
    root = _package_root(path, version)
    candidates = sorted(root.glob("*.json"))
    if len(candidates) > 256:
        raise AnycubicBundleError("Too many installed vendor manifests.")
    vendors = []
    for manifest in candidates:
        vendor = manifest.stem
        try:
            _entries(path, version, kind, vendor)
        except (AnycubicBundleError, ValueError, UnicodeError, OSError):
            continue
        vendors.append(vendor)
    return vendors
