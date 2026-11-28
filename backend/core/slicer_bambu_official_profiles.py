"""Read-only official Bambu Studio printer-model catalogue at a reviewed tag.

These are model/artwork metadata records, NOT executable machine profiles.
Slicer installation, device compatibility and actual slice execution remain
separate. Never accept a user-supplied upstream URL or version.
"""
from functools import lru_cache
from pathlib import PurePosixPath

from .slicer_official_profiles import OfficialProfileError, _get_json
from .slicer_official_filter import fuzzy_name_match

ENGINE = "bambustudio"
ENGINE_VERSION = "02.09.01.70"
SOURCE = "bambulab/BambuStudio"
REF = "v02.09.01.70"
BASE = f"https://raw.githubusercontent.com/{SOURCE}/{REF}/resources/profiles"
# Exact native manufacturer indexes published at the pinned official Bambu tag.
# Exclude blacklist.json: it is not a profile catalogue.
VENDORS = ("BBL", "Anker", "Anycubic", "Creality", "Elegoo", "Geeetech",
           "Prusa", "Qidi", "Tronxy", "Vivedino", "Voron", "Voxelab")
def _release(version):
    from .slicer_official_release_resolver import resolve_official_release
    return resolve_official_release(ENGINE, version)


def _base(version):
    release = _release(version)
    return f"https://raw.githubusercontent.com/{release.source}/{release.ref}/resources/profiles"


MAX_INDEX = 512 * 1024
MAX_MODEL = 256 * 1024


@lru_cache(maxsize=128)
def _entries(vendor="BBL", version=ENGINE_VERSION):
    if vendor not in VENDORS:
        raise OfficialProfileError("Unknown Bambu official profile vendor.")
    index, _ = _get_json(f"{_base(version)}/{vendor}.json", MAX_INDEX)
    models = index.get("machine_model_list")
    if not isinstance(models, list) or len(models) > 1000:
        raise OfficialProfileError("Bambu vendor model catalogue is unavailable.")
    result = {}
    for row in models:
        if not isinstance(row, dict):
            continue
        name, path = row.get("name"), row.get("sub_path")
        if not isinstance(name, str) or not 1 <= len(name) <= 200 or not isinstance(path, str):
            continue
        route = PurePosixPath(path)
        if (len(route.parts) != 2 or route.parts[0] != "machine"
                or route.suffix.lower() != ".json"
                or any(char in path for char in "\\\\?%#")
                or any(part in (".", "..") for part in route.parts)):
            continue
        if name in result and result[name] != path:
            raise OfficialProfileError("Ambiguous Bambu machine model.")
        result[name] = path
    return result


def available_bambu_vendors(version=ENGINE_VERSION):
    _release(version)
    return [{"id": vendor, "label": "Bambu Lab" if vendor == "BBL" else vendor}
            for vendor in VENDORS]


def official_catalogue_models(vendor="BBL", version=ENGINE_VERSION):
    return sorted(_entries(vendor) if version == ENGINE_VERSION else _entries(vendor, version), key=str.casefold)


def search_bambu_profiles(query, kind, vendor="BBL", printer_model=None):
    if kind != "printer":
        raise OfficialProfileError("Bambu model-artwork discovery currently supports printer models only.")
    if not isinstance(query, str) or len(query.strip()) > 80:
        raise OfficialProfileError("Search terms must be 80 characters or fewer.")
    entries = _entries(vendor)
    candidates = [(name, path) for name, path in entries.items()
                  if not query.strip() or fuzzy_name_match(name, query.strip().casefold())]
    if printer_model:
        candidates = [(name, path) for name, path in candidates if name == printer_model]
    return {
        "engine": ENGINE, "engine_version": ENGINE_VERSION, "vendor": vendor,
        "kind": kind, "source": SOURCE, "ref": REF,
        "profiles": [{"name": n, "sub_path": p} for n, p in candidates[:40]],
        "total_matches": len(candidates), "import_status": "candidate_only",
        "model_artwork_only": True,
    }


def fetch_bambu_model(kind, name, subpath, vendor="BBL"):
    if kind != "printer" or _entries(vendor).get(name) != subpath:
        raise OfficialProfileError("Bambu model is not in the reviewed vendor index.")
    data, raw = _get_json(f"{BASE}/{vendor}/{subpath}", MAX_MODEL)
    if data.get("type") != "machine_model" or data.get("name") != name:
        raise OfficialProfileError("Bambu model identity does not match its index.")
    return raw
