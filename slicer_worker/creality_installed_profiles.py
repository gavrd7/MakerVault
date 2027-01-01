"""Exact installed Creality 8 profile catalogue; never falls back to remote source."""
import base64
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
from .engine_store_lifecycle import _approved_versions
from .engine_registry import _hash_binary

ENGINE = "crealityprint"
VERSION = "8.0.0"
BUILD_REF = "installed-8.0.0.7764"
ARCHIVE = "d947e33e993612fef1957eb62c30df22ebff8a9bc48808b9c6901a203fb987a4"
LAUNCHER = "b5038d0cdf458dfb847f210cae8c8d957999c4454c50991da62bd4aad1ee29d4"
NATIVE = "3676f37102798ccce0e3799909691dea8961f91b7db95e41271a2fdbe1810b1d"
INDEX = "26e7378888a4b294cb6c72da84f8b91ed56ef9d28d400fb7b0e74b7525f631b4"
RECEIPT = "creality-8-profile-receipt.json"
VENDOR = re.compile(r"[A-Za-z0-9][A-Za-z0-9_ -]{0,79}")
KEYS = {"printer": ("machine_list", "machine"), "process": ("process_list", "process"), "filament": ("filament_list", "filament")}


def _file(root, relative, limit):
    p = PurePosixPath(relative)
    if p.is_absolute() or str(p) != relative or any(x in {".", ".."} for x in p.parts) or "\\" in relative:
        raise ValueError("Invalid bundled profile path.")
    target = root.joinpath(*p.parts)
    if (root.is_symlink() or any(x.is_symlink() for x in [target, *target.parents] if x == root or x.is_relative_to(root))
            or not target.is_file() or not target.resolve().is_relative_to(root.resolve())):
        raise ValueError("Unsafe bundled profile resource.")
    with target.open("rb") as f:
        raw = f.read(limit + 1)
    if not 0 < len(raw) <= limit:
        raise ValueError("Bundled profile resource exceeded its limit.")
    return raw


def _hash(raw):
    return hashlib.sha256(raw).hexdigest()


def _runtime(version_root):
    runtime = version_root / "squashfs-root"
    # Check both exact reviewed executable identities before exposing resources.
    def digest(relative, maximum):
        candidate = runtime / relative
        if (candidate.is_symlink() or not candidate.is_file()
                or not candidate.resolve().is_relative_to(runtime.resolve())
                or runtime.is_symlink() or candidate.parent.is_symlink()):
            raise ValueError("Unsafe Creality executable.")
        st = candidate.stat()
        if not 0 < st.st_size <= maximum:
            raise ValueError("Unexpected executable size.")
        return _hash_binary(str(candidate), st.st_size, st.st_mtime_ns, st.st_ino)
    if (digest("AppRun", 1024 * 1024) != LAUNCHER
            or digest("bin/CrealityPrint", 512 * 1024 * 1024) != NATIVE):
        raise ValueError("Creality 8 executable does not match the reviewed release.")
    root = runtime / "resources/profiles"
    if root.is_symlink() or not root.is_dir() or not root.resolve().is_relative_to(runtime.resolve()):
        raise ValueError("Unsafe Creality profile root.")
    return root


def _catalogue_paths(vendor, manifest):
    if not VENDOR.fullmatch(vendor) or not isinstance(manifest, dict):
        raise ValueError("Invalid vendor manifest.")
    result = set()
    for key, folder in KEYS.values():
        rows = manifest.get(key)
        if not isinstance(rows, list) or len(rows) > 10000:
            raise ValueError("Invalid vendor manifest.")
        for row in rows:
            if not isinstance(row, dict):
                continue
            name, path = row.get("name"), row.get("sub_path")
            if not isinstance(name, str) or not 0 < len(name) <= 200 or not isinstance(path, str):
                continue
            parts = PurePosixPath(path)
            if (len(parts.parts) != 2 or parts.parts[0] != folder or parts.suffix != ".json"
                    or str(parts) != path or any(c in path for c in "\\?%#") or ".." in parts.parts):
                continue
            result.add(vendor + "/" + path)
    return result


def publish_profile_receipt(stage, release):
    """Only the installer, after verified extraction, creates the receipt."""
    if release.get("bundle_sha256") != ARCHIVE:
        return  # other builds remain installable, but no exact provider is claimed
    root = _runtime(stage)
    if _hash(_file(root, "Creality.json", 512 * 1024)) != INDEX:
        raise ValueError("Bundled Creality profile index differs from reviewed build.")
    digests = {}
    vendors = sorted(root.glob("*.json"))
    if len(vendors) > 256:
        raise ValueError("Oversized vendor catalogue.")
    for index in vendors:
        if not VENDOR.fullmatch(index.stem):
            continue
        raw = _file(root, index.name, 512 * 1024)
        try:
            paths = _catalogue_paths(index.stem, json.loads(raw.decode("utf-8-sig")))
        except (ValueError, TypeError):
            continue
        if not paths:
            continue
        digests[index.name] = _hash(raw)
        for p in sorted(paths):
            digests[p] = _hash(_file(root, p, 1024 * 1024))
        if len(digests) > 50000:
            raise ValueError("Oversized profile catalogue.")
    if digests.get("Creality.json") != INDEX:
        raise ValueError("Reviewed vendor catalogue unavailable.")
    raw = json.dumps({"archive": ARCHIVE, "files": digests}, separators=(",", ":")).encode()
    if len(raw) > 12 * 1024 * 1024:
        raise ValueError("Oversized profile receipt.")
    (stage / RECEIPT).write_bytes(raw)


def read_installed_creality_catalogue(store, request):
    if not isinstance(request, dict) or request.get("engine") != ENGINE or request.get("version") != VERSION:
        raise ValueError("Exact reviewed Creality version required.")
    action, vendor = request.get("action"), request.get("vendor")
    if action not in {"vendors", "manifest", "preset"}:
        raise ValueError("Unsupported Creality catalogue operation.")
    store = Path(store)
    if any(p.is_symlink() for p in (store, store/"versions", store/"versions"/ENGINE)):
        raise ValueError("Unsafe engine store.")
    if not any(r.get("version") == VERSION and r.get("binary_sha256") == LAUNCHER for r in _approved_versions(store, ENGINE)):
        raise ValueError("Reviewed Creality runtime is not installed.")
    version_root = store/"versions"/ENGINE/VERSION
    if version_root.is_symlink():
        raise ValueError("Unsafe installed version.")
    root = _runtime(version_root)
    receipt = json.loads(_file(version_root, RECEIPT, 12 * 1024 * 1024))
    if receipt.get("archive") != ARCHIVE or not isinstance(receipt.get("files"), dict):
        raise ValueError("Verified profile receipt unavailable.")
    files = receipt["files"]
    if files.get("Creality.json") != INDEX:
        raise ValueError("Verified profile index unavailable.")
    header = {"engine": ENGINE, "engine_version": VERSION, "ref": BUILD_REF}
    expected = {"engine", "version", "action"}
    if action == "vendors":
        if set(request) != expected:
            raise ValueError("Invalid vendor request.")
        return {**header, "vendors": sorted(p[:-5] for p in files if "/" not in p and p.endswith(".json") and VENDOR.fullmatch(p[:-5]))}
    if not isinstance(vendor, str) or not VENDOR.fullmatch(vendor):
        raise ValueError("Invalid vendor.")
    def checked(path, limit):
        raw = _file(root, path, limit)
        if files.get(path) != _hash(raw):
            raise ValueError("Bundled profile changed after installation.")
        return raw
    raw = checked(vendor + ".json", 512 * 1024)
    if action == "manifest":
        if set(request) != expected | {"vendor"}:
            raise ValueError("Invalid manifest request.")
        return {**header, "vendor": vendor, "base64": base64.b64encode(raw).decode()}
    if set(request) != expected | {"vendor", "kind", "name", "sub_path"}:
        raise ValueError("Invalid preset request.")
    kind, name, path = (request[k] for k in ("kind", "name", "sub_path"))
    if kind not in KEYS or not isinstance(name, str) or not isinstance(path, str):
        raise ValueError("Invalid preset identity.")
    manifest = json.loads(raw.decode("utf-8-sig"))
    if vendor + "/" + path not in _catalogue_paths(vendor, manifest):
        raise ValueError("Preset not listed.")
    matches = [r for r in manifest[KEYS[kind][0]] if isinstance(r, dict) and r.get("name") == name and r.get("sub_path") == path]
    if len(matches) != 1:
        raise ValueError("Preset identity absent or ambiguous.")
    raw = checked(vendor + "/" + path, 1024 * 1024)
    return {**header, "vendor": vendor, "base64": base64.b64encode(raw).decode()}
