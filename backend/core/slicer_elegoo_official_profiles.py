"""Pinned official Elegoo Slicer native-profile search and candidate import."""
from functools import lru_cache
from pathlib import PurePosixPath

from .slicer_official_filter import narrow_catalogue, models_from_machines, fuzzy_name_match
from .slicer_official_profiles import OfficialProfileError, _get_json

ENGINE = "elegooslicer"
ENGINE_VERSION = "1.5.3.5"
SOURCE = "elegooofficial/ElegooSlicer"
REF = "v1.5.3.5"
BASE = f"https://raw.githubusercontent.com/{SOURCE}/{REF}/resources/profiles"
# Verified in the pinned official elegooofficial/ElegooSlicer v1.5.3.5 source tree.
# These are source catalogues, not approved printer or firmware combinations.
# Manifests verified in the pinned Elegoo Slicer v1.5.3.5 source tree.
VENDORS = (
    "Elegoo",
    "Anker",
    "Anycubic",
    "Artillery",
    "BBL",
    "BIQU",
    "Comgrow",
    "Creality",
    "FLSun",
    "Flashforge",
    "Geeetech",
    "Kingroon",
    "OrcaFilamentLibrary",
    "Prusa",
    "Qidi",
    "Raise3D",
    "Snapmaker",
    "Sovol",
    "Voron",
    "Voxelab",
)
KINDS = {"printer": "machine_list", "filament": "filament_list", "process": "process_list"}
MAX_INDEX = 256 * 1024
MAX_PRESET = 1024 * 1024


@lru_cache(maxsize=4)
def _manifest(vendor="Elegoo"):
    if vendor not in VENDORS:
        raise OfficialProfileError("Select a manufacturer from the pinned Elegoo Slicer catalogue.")
    manifest, _ = _get_json(BASE + "/" + vendor + ".json", MAX_INDEX)
    if manifest.get("name") != vendor:
        raise OfficialProfileError("Pinned Elegoo catalogue identity changed.")
    for key in KINDS.values():
        if not isinstance(manifest.get(key), list) or len(manifest[key]) > 6000:
            raise OfficialProfileError("Elegoo native preset catalogue is invalid.")
    return manifest


def available_elegoo_vendors(version=ENGINE_VERSION):
    if version != ENGINE_VERSION:
        raise OfficialProfileError("Unreviewed Elegoo Slicer catalogue version.")
    return [{"id": vendor, "label": vendor} for vendor in VENDORS]


def _entries(kind, vendor="Snapmaker"):
    if kind not in KINDS:
        raise OfficialProfileError("Unsupported Elegoo preset type.")
    prefix = "machine" if kind == "printer" else kind
    result = []
    for row in _manifest(vendor)[KINDS[kind]]:
        if not isinstance(row, dict):
            continue
        name, path = row.get("name"), row.get("sub_path")
        if not isinstance(name, str) or not 1 <= len(name) <= 200 or not isinstance(path, str):
            continue
        parts = PurePosixPath(path)
        if (not 2 <= len(parts.parts) <= 4 or parts.parts[0] != prefix or
                parts.suffix.lower() != ".json" or
                any(char in path for char in "\\\\?%#") or
                any(item in {".", ".."} for item in parts.parts)):
            continue
        result.append((name, path))
    return result


def official_catalogue_models(vendor="Snapmaker", version=ENGINE_VERSION):
    available_elegoo_vendors(version)
    return models_from_machines(_entries("printer", vendor))


def search_elegoo_profiles(query, kind, vendor="Snapmaker", printer_model=None, *, offset=0, version=ENGINE_VERSION):
    available_elegoo_vendors(version)
    if not isinstance(query, str) or len(query.strip()) > 80:
        raise OfficialProfileError("Search terms must be 80 characters or fewer.")
    candidates = [(name, path) for name, path in _entries(kind, vendor)
                  if not query.strip() or fuzzy_name_match(name, query.strip().casefold())]
    if printer_model:
        candidates = narrow_catalogue(candidates, kind, printer_model)
    return {
        "engine": ENGINE, "engine_version": ENGINE_VERSION, "vendor": vendor,
        "kind": kind, "source": SOURCE, "ref": REF,
        "profiles": [{"name": n, "sub_path": p} for n, p in candidates[offset:offset + 40]],
        "total_matches": len(candidates), "import_status": "candidate_only",
    }


def fetch_elegoo_profile(kind, name, subpath, vendor="Snapmaker", *, version=ENGINE_VERSION):
    available_elegoo_vendors(version)
    if (name, subpath) not in _entries(kind, vendor):
        raise OfficialProfileError("Native preset is not in the pinned Elegoo catalogue.")
    data, raw = _get_json(f"{BASE}/{vendor}/{subpath}", MAX_PRESET)
    expected = "machine" if kind == "printer" else kind
    if data.get("type") != expected:
        raise OfficialProfileError("Upstream Elegoo preset type differs from the index.")
    if data.get("name") and data["name"] != name:
        raise OfficialProfileError("Upstream Elegoo preset name differs from the index.")
    return raw
