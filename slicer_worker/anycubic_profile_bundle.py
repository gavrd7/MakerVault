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
    return root / "resources/profiles"


def _entries(path, version, kind):
    if kind not in KIND_KEYS:
        raise AnycubicBundleError("Unknown native profile kind.")
    root = _package_root(path, version)
    index = json.loads(_file(root, "Anycubic.json", 512 * 1024).decode("utf-8-sig"))
    if not isinstance(index, dict):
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
        # Bind every catalogue record to actual installed package bytes.
        contents = _file(root / "Anycubic", source, 1024 * 1024)
        obj = json.loads(contents.decode("utf-8-sig"))
        if not isinstance(obj, dict) or obj.get("name") != name:
            raise AnycubicBundleError("Bundled Anycubic profile identity disagrees with index.")
        rows.append({
            "name": name,
            "sub_path": source,
            "sha256": hashlib.sha256(contents).hexdigest(),
        })
    return rows


def search_installed_anycubic_profiles(path, *, version, kind, query="", offset=0):
    """Read-only profile list; candidate import remains a separate operation."""
    if (not isinstance(query, str) or len(query) > 80
            or type(offset) is not int or not 0 <= offset <= 5000):
        raise AnycubicBundleError("Invalid Anycubic native profile search.")
    matches = [row for row in _entries(path, version, kind)
               if query.casefold() in row["name"].casefold()]
    matches.sort(key=lambda row: (row["name"].casefold(), row["sub_path"].casefold()))
    return {
        "engine": ENGINE,
        "engine_version": version,
        "kind": kind,
        "source": "installed-official-vendor-runtime",
        "profiles": matches[offset:offset + 40],
        "total_matches": len(matches),
        "import_status": "candidate_only",
    }
