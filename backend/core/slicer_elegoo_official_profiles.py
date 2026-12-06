"""Pinned official Elegoo Slicer native-profile search and candidate import."""
from functools import lru_cache
from pathlib import PurePosixPath

from .slicer_official_filter import narrow_catalogue, models_from_machines, fuzzy_name_match
from .slicer_official_filter import is_internal_official_preset
from .slicer_official_profiles import OfficialProfileError, _get_json
from .slicer_official_release_resolver import resolve_official_release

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
    "Afinia",
    "Anker",
    "Anycubic",
    "Artillery",
    "BBL",
    "BIQU",
    "Blocks",
    "CONSTRUCT3D",
    "Chuanying",
    "Co Print",
    "CoLiDo",
    "Comgrow",
    "Creality",
    "Cubicon",
    "Custom",
    "DeltaMaker",
    "Dremel",
    "Eryone",
    "FLSun",
    "Flashforge",
    "FlyingBear",
    "Folgertech",
    "Geeetech",
    "Ginger Additive",
    "InfiMech",
    "Kingroon",
    "LH",
    "LONGER",
    "Lulzbot",
    "M3D",
    "MagicMaker",
    "Mellow",
    "OpenEYE",
    "OrcaArena",
    "OrcaFilamentLibrary",
    "Peopoly",
    "Phrozen",
    "Positron3D",
    "Prusa",
    "Qidi",
    "Raise3D",
    "RH3D",
    "re3D",
    "Ratrig",
    "RolohaunDesign",
    "SecKit",
    "SeeMeCNC",
    "Snapmaker",
    "Sovol",
    "Tiertime",
    "Tronxy",
    "TwoTrees",
    "UltiMaker",
    "Vivedino",
    "Volumic",
    "Voron",
    "Voxelab",
    "Vzbot",
    "Wanhao",
    "Wanhao France",
    "WonderMaker",
    "WEMAKE3D",
    "Z-Bolt",
    "iQ",
)
KINDS = {"printer": "machine_list", "filament": "filament_list", "process": "process_list"}
MAX_INDEX = 256 * 1024
MAX_PRESET = 1024 * 1024


@lru_cache(maxsize=64)
def _manifest(vendor="Elegoo", version=ENGINE_VERSION):
    if vendor not in VENDORS:
        raise OfficialProfileError("Select a manufacturer from the pinned Elegoo Slicer catalogue.")
    release = resolve_official_release(ENGINE, version)
    base = f"https://raw.githubusercontent.com/{SOURCE}/{release.ref}/resources/profiles"
    manifest, _ = _get_json(base + "/" + vendor + ".json", MAX_INDEX)
    if manifest.get("name") != vendor:
        raise OfficialProfileError("Pinned Elegoo catalogue identity changed.")
    for key in KINDS.values():
        if not isinstance(manifest.get(key), list) or len(manifest[key]) > 6000:
            raise OfficialProfileError("Elegoo native preset catalogue is invalid.")
    return manifest


def available_elegoo_vendors(version=ENGINE_VERSION):
    resolve_official_release(ENGINE, version)
    return [{"id": vendor, "label": vendor} for vendor in VENDORS]


def _entries(kind, vendor="Elegoo", version=ENGINE_VERSION):
    if kind not in KINDS:
        raise OfficialProfileError("Unsupported Elegoo preset type.")
    prefix = "machine" if kind == "printer" else kind
    result = []
    for row in _manifest(vendor, version)[KINDS[kind]]:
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


def official_catalogue_models(vendor="Elegoo", version=ENGINE_VERSION):
    available_elegoo_vendors(version)
    return models_from_machines(_entries("printer", vendor, version))


def unavailable_elegoo_machine_reason(name, version):
    """Exact released preset known to be rejected by the official CLI."""
    if version == "1.5.3.5" and name == "Creality K2 0.4 nozzle":
        return ("Unavailable in Elegoo Slicer 1.5.3.5: upstream K2 preset "
                "requires 30 mm cut retraction but the native engine allows "
                "10–18 mm. Use Creality Print or the reviewed OrcaSlicer runtime.")
    return None


def search_elegoo_profiles(query, kind, vendor="Elegoo", printer_model=None, *, offset=0, version=ENGINE_VERSION):
    available_elegoo_vendors(version)
    if not isinstance(query, str) or len(query.strip()) > 80:
        raise OfficialProfileError("Search terms must be 80 characters or fewer.")
    candidates = [(name, path) for name, path in _entries(kind, vendor, version)
                  if not is_internal_official_preset(name, path) and (not query.strip() or fuzzy_name_match(name, query.strip().casefold()))]
    if printer_model:
        candidates = narrow_catalogue(candidates, kind, printer_model)
    return {
        "engine": ENGINE, "engine_version": version, "vendor": vendor,
        "kind": kind, "source": SOURCE, "ref": resolve_official_release(ENGINE, version).ref,
        "profiles": [{"name": n, "sub_path": p, **(
            {"unavailable_reason": unavailable_elegoo_machine_reason(n, version)}
            if kind == "printer" and vendor == "Creality" and
            unavailable_elegoo_machine_reason(n, version) else {})}
            for n, p in candidates[offset:offset + 40]],
        "total_matches": len(candidates), "import_status": "candidate_only",
    }


def fetch_elegoo_profile(kind, name, subpath, vendor="Elegoo", *, version=ENGINE_VERSION):
    available_elegoo_vendors(version)
    if kind == "printer" and vendor == "Creality":
        reason = unavailable_elegoo_machine_reason(name, version)
        if reason:
            raise OfficialProfileError(reason)
    if (name, subpath) not in _entries(kind, vendor, version):
        raise OfficialProfileError("Native preset is not in the pinned Elegoo catalogue.")
    release = resolve_official_release(ENGINE, version)
    base = f"https://raw.githubusercontent.com/{SOURCE}/{release.ref}/resources/profiles"
    data, raw = _get_json(f"{base}/{vendor}/{subpath}", MAX_PRESET)
    expected = "machine" if kind == "printer" else kind
    if data.get("type") != expected:
        raise OfficialProfileError("Upstream Elegoo preset type differs from the index.")
    if data.get("name") and data["name"] != name:
        raise OfficialProfileError("Upstream Elegoo preset name differs from the index.")
    return raw
