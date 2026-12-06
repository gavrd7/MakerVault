"""Authenticated, read-only Anycubic native preset access through installer store.

The backend never chooses a filename or filesystem path. The service resolves
only a checksum-verified installed Anycubic runtime, with exact native app
version and catalogue membership. Never expose arbitrary package resources.
"""
import base64
import hashlib
import json
from pathlib import Path
import re

from .anycubic_profile_bundle import (
    search_installed_anycubic_profiles, _entries, _file, _vendor_root, installed_vendors, AnycubicBundleError,
)
from .engine_store_lifecycle import _approved_versions, IDENTITY
from .engine_store_admin import _manifest, _sha256


def _verified_root(store, version):
    if not isinstance(version, str) or not re.fullmatch(r"[0-9]+(?:\.[0-9]+){3}", version):
        raise AnycubicBundleError("Select an installed exact native Anycubic version.")
    store = Path(store)
    if any(p.is_symlink() for p in (store, store / "versions",
                                    store / "versions/anycubicslicernext")):
        raise AnycubicBundleError("Unsafe engine-store path.")
    matched = [v for v in _approved_versions(store, "anycubicslicernext")
               if v["version"] == version]
    if len(matched) != 1:
        raise AnycubicBundleError("Official Anycubic runtime is not verified and installed.")
    root = store / "versions" / "anycubicslicernext" / version
    if root.is_symlink() or not root.is_dir():
        raise AnycubicBundleError("Installed Anycubic directory is unsafe.")
    identity_file = root / IDENTITY
    if identity_file.is_file() and not identity_file.is_symlink() and identity_file.stat().st_size <= 4096:
        record = json.loads(identity_file.read_text(encoding="utf-8"))
    else:
        record = _manifest(store)["engines"].get("anycubicslicernext")
    if (not isinstance(record, dict) or record.get("version") != version or
            not re.fullmatch(r"[a-f0-9]{64}", str(record.get("binary_sha256", "")))):
        raise AnycubicBundleError("Anycubic installed version has no approved executable identity.")
    binary = Path(str(record.get("binary", "")))
    if (not binary.is_absolute() or binary.is_symlink() or
            not binary.is_file() or
            not binary.resolve(strict=True).is_relative_to(root.resolve(strict=True)) or
            _sha256(binary) != record["binary_sha256"]):
        raise AnycubicBundleError("Anycubic executable identity differs from installed manifest.")
    # Catalogue and artwork are independent of running a slice, but must
    # still be sourced from an intact installed native payload.
    from .anycubic_native_identity import verify_anycubic_native_elf
    def digest_file(path, size, mtime_ns, inode):
        return _sha256(Path(path))
    # Legacy unit fixtures do not provision the complete native runtime.
    if (root / "anycubic-origin.json").exists() and not verify_anycubic_native_elf(
            store, version, root / "runtime/AppRun", digest_file=digest_file):
        raise AnycubicBundleError("Native Anycubic source identity or resources changed.")
    return root


def read_installed_anycubic_catalogue(store, request):
    if not isinstance(request, dict) or set(request) - {
            "engine", "version", "kind", "action", "query", "offset",
            "name", "sub_path", "asset_kind", "sha256", "resolved_sha256", "vendor"}:
        raise AnycubicBundleError("Invalid native catalogue request.")
    if request.get("engine") != "anycubicslicernext":
        raise AnycubicBundleError("Unsupported native catalogue engine.")
    version = request.get("version")
    kind = request.get("kind")
    action = request.get("action")
    vendor = request.get("vendor", "Anycubic")
    selectors = set(request) - {"vendor"}
    if action not in {"search", "chain", "models", "artwork", "vendors"}:
        raise AnycubicBundleError("Unsupported native catalogue operation.")
    root = _verified_root(store, version)
    # Installed engines keep approval metadata at the version root, but
    # native build-version and printer resources live inside runtime/.
    # The previous code passed the version root into _package_root and
    # could not browse any real installed official/community profiles.
    runtime = root / "runtime"
    origin_file = root / "anycubic-origin.json"
    origin_source = "installed-native-slicer-runtime"
    if origin_file.is_file() and not origin_file.is_symlink() and origin_file.stat().st_size <= 4096:
        try:
            meta = json.loads(origin_file.read_text(encoding="utf-8"))
            if meta.get("source") in {"official-anycubic-apt", "community-anycubic-appimage"}:
                origin_source = meta["source"]
        except (OSError, ValueError, TypeError):
            pass
    if action == "vendors":
        if set(request) != {"engine", "version", "kind", "action"}:
            raise AnycubicBundleError("Invalid vendor discovery.")
        return {"engine": "anycubicslicernext", "engine_version": version,
                "kind": kind, "source": origin_source,
                "vendors": installed_vendors(runtime, version, kind), "import_status": "candidate_only"}
    if action == "models":
        if selectors != {"engine", "version", "kind", "action"} or kind != "printer":
            raise AnycubicBundleError("Invalid native printer-model discovery.")
        _base, entries = _entries(runtime, version, "printer", vendor)
        return {
            "engine": "anycubicslicernext", "engine_version": version,
            "kind": "printer", "vendor": vendor, "source": origin_source,
            "models": sorted({row["name"] for row in entries}, key=str.casefold),
            "import_status": "candidate_only",
        }
    if action == "search":
        if selectors - {"engine", "version", "kind", "action", "query", "offset"}:
            raise AnycubicBundleError("Search options are invalid.")
        result = search_installed_anycubic_profiles(
            runtime, version=version, kind=kind,
            query=request.get("query", ""), offset=request.get("offset", 0), vendor=vendor)
        return {**result, "source": origin_source}
    if action == "artwork":
        if (kind != "printer" or selectors != {"engine", "version", "kind", "action", "name", "sub_path", "asset_kind", "sha256", "resolved_sha256"}
                or request["asset_kind"] not in {"texture", "model"}):
            raise AnycubicBundleError("Invalid native artwork selector.")
        selection = {k: v for k, v in request.items() if k not in {"asset_kind", "sha256", "resolved_sha256"}}
        selection["action"] = "chain"
        chain = read_installed_anycubic_catalogue(store, selection)["profiles"]
        if chain[-1]["sha256"] != request["sha256"]:
            raise AnycubicBundleError("Artwork profile identity changed.")
        data = {}
        for entry in chain:
            data.update(json.loads(base64.b64decode(entry["base64"])))
        # Match the backend's resolved_native_profile serialization exactly:
        # parent first, child overrides, and no unresolved inheritance key.
        data.pop("inherits", None)
        resolved = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        resolved_sha256 = hashlib.sha256(resolved).hexdigest()
        if resolved_sha256 != request["resolved_sha256"]:
            raise AnycubicBundleError("Artwork inherited profile identity changed.")
        catalog_root, _ = _entries(runtime, version, "printer", vendor)
        vendor_root = _vendor_root(catalog_root, vendor)
        key = "bed_texture" if request["asset_kind"] == "texture" else "bed_model"
        filename = data.get(key)
        if not filename:
            index = json.loads(_file(catalog_root, vendor + ".json", 512 * 1024))
            records = index.get("machine_model_list", [])
            if not isinstance(records, list) or len(records) > 5000:
                raise AnycubicBundleError("Invalid model index.")
            model = data.get("printer_model")
            matches = [r.get("sub_path") for r in records if isinstance(r, dict) and r.get("name") == model]
            if len(matches) != 1 or not isinstance(matches[0], str) or not re.fullmatch(r"machine/(?:[A-Za-z0-9_ +()-]+/){0,3}[A-Za-z0-9_. +()-]+\.json", matches[0]):
                raise AnycubicBundleError("Native model artwork is unavailable.")
            model_data = json.loads(_file(vendor_root, matches[0], 1024 * 1024))
            if model_data.get("type") != "machine_model" or model_data.get("name") != model:
                raise AnycubicBundleError("Native model identity changed.")
            filename = model_data.get(key)
        extensions = (".svg", ".png") if key == "bed_texture" else (".stl",)
        if not isinstance(filename, str) or not re.fullmatch(r"(?:[A-Za-z0-9_ -]+/){0,2}[A-Za-z0-9][A-Za-z0-9_. -]{0,119}", filename) or not filename.lower().endswith(extensions):
            raise AnycubicBundleError("Unsafe or unavailable native artwork.")
        raw = _file(vendor_root, filename, 256 * 1024 if key == "bed_texture" else 4 * 1024 * 1024)
        return {"engine": "anycubicslicernext", "engine_version": version, "vendor": vendor, "sha256": request["sha256"],
                "asset_kind": request["asset_kind"], "resolved_sha256": resolved_sha256, "base64": base64.b64encode(raw).decode("ascii")}
    if selectors != {"engine", "version", "kind", "action", "name", "sub_path"}:
        raise AnycubicBundleError("Exact native preset selection is required.")
    requested_name, requested_path = request["name"], request["sub_path"]
    catalog_root, entries = _entries(runtime, version, kind, vendor)
    by_name = {}
    for row in entries:
        by_name.setdefault(row["name"], []).append(row)
    matches = [r for r in by_name.get(requested_name, []) if r["sub_path"] == requested_path]
    if len(matches) != 1:
        raise AnycubicBundleError("Native preset is absent from installed vendor catalogue.")
    chain = []
    seen = set()
    current = matches[0]
    for _ in range(12):
        if current["name"] in seen:
            raise AnycubicBundleError("Native parent profile inheritance is circular.")
        seen.add(current["name"])
        data = _file(_vendor_root(catalog_root, vendor), current["sub_path"], 1024 * 1024)
        parsed = json.loads(data.decode("utf-8-sig"))
        if not isinstance(parsed, dict) or parsed.get("name") != current["name"]:
            raise AnycubicBundleError("Bundled native profile identity is invalid.")
        from .orca_runner import SCRIPT_KEYS
        def check(node):
            if isinstance(node, dict):
                for k, v in node.items():
                    if k.lower().strip() in SCRIPT_KEYS and v not in (None, "", []):
                        raise AnycubicBundleError("Native preset contains an executable script.")
                    check(v)
            elif isinstance(node, list):
                for v in node:
                    check(v)
        check(parsed)
        chain.append({
            "name": current["name"],
            "sub_path": current["sub_path"],
            "sha256": hashlib.sha256(data).hexdigest(),
            "base64": base64.b64encode(data).decode("ascii"),
        })
        parent = parsed.get("inherits")
        if not parent:
            break
        if not isinstance(parent, str) or len(parent) > 200 or len(by_name.get(parent, [])) != 1:
            raise AnycubicBundleError("Native parent is unavailable or ambiguous.")
        current = by_name[parent][0]
    else:
        raise AnycubicBundleError("Native parent depth exceeds safety limit.")
    return {"engine": "anycubicslicernext", "engine_version": version,
            "kind": kind, "vendor": vendor, "source": origin_source,
            "profiles": list(reversed(chain)), "import_status": "candidate_only"}
