"""Safe installed-version inventory, activation and uninstall for the host installer.

Never accept arbitrary filesystem paths from the browser. Existing versions
stay intact on activation; uninstall explicitly removes only that engine's
version directory after updating the active manifest. No printer dispatch.
"""
import json
from pathlib import Path
import re
import shutil

from .engine_registry import SUPPORTED
from .engine_store_admin import _manifest, _sha256, _write

VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,79}$")
HEX = re.compile(r"^[a-f0-9]{64}$")
IDENTITY = "approved-identity.json"


def _engine_root(store, engine):
    if engine not in SUPPORTED:
        raise ValueError("Unsupported engine.")
    store = Path(store)
    root = store / "versions" / engine
    if any(path.is_symlink() for path in (store, store / "versions", root)):
        raise ValueError("Unsafe engine store directory.")
    return root


def _optional_inventory_record(path, maximum):
    """Read a bounded sidecar that may disappear during an uninstall."""
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > maximum:
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (FileNotFoundError, ValueError, TypeError):
        return {}


def _inventory_selections(store):
    active = _manifest(store)["engines"]
    data = _optional_inventory_record(Path(store) / "previous.json", 16384)
    previous = data.get("engines") if data.get("schema_version") == 1 else None
    return active, previous if isinstance(previous, dict) else {}


def _approved_versions(store, engine):
    root = _engine_root(store, engine)
    active, previous = _inventory_selections(store)
    return _approved_runtime_rows(root, engine, active.get(engine), previous.get(engine))


def _approved_runtime_rows(root, engine, active, previous):
    """Return only versions with trusted, recorded runtime SHA-256."""
    results = []
    if not root.is_dir():
        return results
    try:
        directories = list(root.iterdir())
    except FileNotFoundError:
        return results
    for directory in directories:
        version = directory.name
        if not VERSION_RE.fullmatch(version) or version in {".", ".."} or directory.is_symlink() or not directory.is_dir():
            continue
        row = None
        candidate = _optional_inventory_record(directory / IDENTITY, 4096)
        if (candidate.get("engine") == engine and candidate.get("version") == version
                and set(candidate) == {"engine", "version", "binary", "binary_sha256"}):
            row = candidate
        if row is None:
            for known in (active, previous):
                if known and known.get("version") == version:
                    row = {"engine": engine, "version": version,
                           "binary": known.get("binary"), "binary_sha256": known.get("binary_sha256")}
                    break
        if not row or not isinstance(row.get("binary"), str) or not isinstance(row.get("binary_sha256"), str):
            continue
        binary = Path(row["binary"])
        if (not binary.is_absolute() or not HEX.fullmatch(row["binary_sha256"])
                or binary.parent == directory.parent or not binary.is_file()):
            continue
        try:
            if (not binary.resolve(strict=True).is_relative_to(directory.resolve(strict=True))
                    or (binary.is_symlink() and binary.name != "AppRun")):
                continue
        except (ValueError, OSError):
            continue
        item = {"engine": engine, "version": version,
                "binary_sha256": row["binary_sha256"],
                "active": bool(active and active.get("version") == version)}
        channel = _optional_inventory_record(directory / "release-channel.json", 4096)
        if channel == {"engine": engine, "version": version,
                       "binary_sha256": row["binary_sha256"], "prerelease": True}:
            item["prerelease"] = True
        if engine == "anycubicslicernext":
            origin = directory / "anycubic-origin.json"
            try:
                provenance = _optional_inventory_record(origin, 4096)
                if provenance.get("source") in {
                        "official-anycubic-apt", "community-anycubic-appimage"}:
                    item["source"] = provenance["source"]
                    if provenance["source"] == "community-anycubic-appimage":
                        from .anycubic_community_policy import REVIEWED_ARCHIVES
                        provider = provenance.get("provider")
                        if REVIEWED_ARCHIVES.get((provider, version), (None,))[0] == provenance.get("archive_sha256"):
                            item["provider"] = provider
            except (OSError, ValueError, TypeError):
                pass
        results.append(item)
    return sorted(results, key=lambda row: row["version"], reverse=True)


def preserve_active_identities(store):
    """Record SHA-checked active versions before a later update obscures them.

    Older installations predate the per-version identity file. Preserve each
    verified active selection once, so multiple upgrades do not erase the
    ability to return to those original binaries.
    """
    for engine, row in _manifest(store)["engines"].items():
        if engine not in SUPPORTED or not isinstance(row, dict):
            continue
        version = row.get("version")
        if not isinstance(version, str) or not VERSION_RE.fullmatch(version):
            raise ValueError("Active engine version is invalid.")
        base = _engine_root(store, engine) / version
        identity = base / IDENTITY
        if identity.exists() or identity.is_symlink():
            if identity.is_symlink() or not identity.is_file():
                raise ValueError("Unsafe existing engine identity.")
            continue
        binary = Path(row.get("binary", ""))
        digest = row.get("binary_sha256")
        if (not binary.is_absolute() or not isinstance(digest, str)
                or not HEX.fullmatch(digest) or not binary.is_file()):
            raise ValueError("Active engine identity is incomplete.")
        if (base.is_symlink() or not binary.resolve(strict=True).is_relative_to(base.resolve(strict=True))
                or (binary.is_symlink() and binary.name != "AppRun")
                or _sha256(binary) != digest):
            raise ValueError("Active engine identity no longer matches the binary.")
        identity.write_text(json.dumps({
            "engine": engine, "version": version, "binary": str(binary),
            "binary_sha256": digest,
        }, separators=(",", ":")), encoding="utf-8")


def installed_versions(store):
    # Take fresh selections once per response, not once per engine. Directory
    # validation and per-version identity checks still apply to every entry.
    roots = {engine: _engine_root(store, engine) for engine in sorted(SUPPORTED)}
    active, previous = _inventory_selections(store)
    return {
        engine: _approved_runtime_rows(root, engine, active.get(engine), previous.get(engine))
        for engine, root in roots.items()
    }


def activate_installed(store, engine, version):
    """Switch to a previously verified version, checking the actual binary."""
    if not isinstance(version, str) or not VERSION_RE.fullmatch(version):
        raise ValueError("Invalid installed version.")
    matches = [row for row in _approved_versions(store, engine) if row["version"] == version]
    if len(matches) != 1:
        raise ValueError("Version has no verified installation identity.")
    root = _engine_root(store, engine) / version
    identity = root / IDENTITY
    current = _manifest(store)
    known = None
    if identity.is_file() and not identity.is_symlink():
        known = json.loads(identity.read_text(encoding="utf-8"))
    else:
        previous = Path(store) / "previous.json"
        if previous.is_file() and not previous.is_symlink():
            data = json.loads(previous.read_text(encoding="utf-8"))
            known = data.get("engines", {}).get(engine) if data.get("schema_version") == 1 else None
        if not known or known.get("version") != version:
            known = current["engines"].get(engine)
    if not isinstance(known, dict) or known.get("version") != version:
        raise ValueError("Installed version identity is unavailable.")
    binary = Path(known["binary"])
    digest = known["binary_sha256"]
    if (not binary.is_file() or not binary.resolve(strict=True).is_relative_to(root.resolve(strict=True))
            or _sha256(binary) != digest):
        raise ValueError("Installed version no longer matches its approved SHA-256.")
    if current["engines"].get(engine) == {"binary": str(binary), "version": version, "binary_sha256": digest}:
        raise ValueError("This engine version is already active.")
    preserve_active_identities(store)
    previous = Path(store) / "previous.json"
    if current["engines"]:
        previous.write_text(json.dumps(current, separators=(",", ":")), encoding="utf-8")
    new = {"schema_version": 1, "engines": {**current["engines"],
           engine: {"binary": str(binary), "version": version, "binary_sha256": digest}}}
    _write(store, new)
    return new


def uninstall_engine(store, engine):
    """Remove only the selected engine's versions; preserve every other engine."""
    root = _engine_root(store, engine)
    if not root.is_dir():
        raise ValueError("Engine is not installed.")
    # Scan and refuse unsafe children before mutating the active selection.
    children = list(root.iterdir())
    if not children or any(child.is_symlink() or not child.is_dir()
                           or not VERSION_RE.fullmatch(child.name)
                           for child in children):
        raise ValueError("Engine installation contains unsafe files.")
    current = _manifest(store)
    if engine not in current["engines"] and not _approved_versions(store, engine):
        raise ValueError("Engine is not installed.")
    new = {"schema_version": 1, "engines": {k: v for k, v in current["engines"].items() if k != engine}}
    _write(store, new)
    # A snapshot referring to a removed version must never be restorable.
    previous = Path(store) / "previous.json"
    if previous.exists():
        if previous.is_symlink():
            raise ValueError("Unsafe engine rollback history.")
        previous.unlink()
    shutil.rmtree(root)
    return new
