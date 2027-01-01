"""Pinned official Snapmaker Orca native-profile search and candidate import."""
from functools import lru_cache
from pathlib import PurePosixPath
import re

from .slicer_official_filter import narrow_catalogue, models_from_machines, fuzzy_name_match
from .slicer_official_filter import is_internal_official_preset
from .slicer_official_profiles import OfficialProfileError, _get_json
from .slicer_official_release_resolver import resolve_official_release

ENGINE = "snapmakerorca"
ENGINE_VERSION = "2.4.1"
SOURCE = "Snapmaker/OrcaSlicer"
REF = "v2.4.1"
BASE = f"https://raw.githubusercontent.com/{SOURCE}/{REF}/resources/profiles"
# 2.4.3 ships the vendor JSON in its AppImage, not its OrcaSlicer tree.
# This immutable publisher profile revision matches the manifest and all
# 582 indexed bundled Snapmaker JSON records byte-for-byte. The moving
# 02.03.09.00 tag does NOT match and must never be used as a substitute.
BUNDLED_243_PROFILE_SOURCE = "Snapmaker/snapmaker-profiles"
BUNDLED_243_PROFILE_REF = "bcc264bdac86110bfe9a87b2bb5c65a1b5186177"


BUNDLED_PROFILE_REFS = {
    "2.4.2": BUNDLED_243_PROFILE_REF,
    "2.4.3": BUNDLED_243_PROFILE_REF,
    "2.5.0-beta": "1d1a3745a901408c9e816f9618bb1b169e247de6",
}


def snapmaker_profile_source(vendor, version):
    release = resolve_official_release(ENGINE, version)
    if vendor == "Snapmaker" and version in BUNDLED_PROFILE_REFS:
        source, ref = BUNDLED_243_PROFILE_SOURCE, BUNDLED_PROFILE_REFS[version]
        return source, ref, f"https://raw.githubusercontent.com/{source}/{ref}"
    return (release.source, release.ref,
            f"https://raw.githubusercontent.com/{release.source}/{release.ref}/resources/profiles")
# Verified in the pinned official Snapmaker/OrcaSlicer v2.4.1 source tree.
# These are source catalogues, not approved printer or firmware combinations.
VENDORS = (
    "Snapmaker", "Afinia", "Anker", "Anycubic", "Artillery",
    "BBL", "BIQU", "Blocks", "CONSTRUCT3D", "Chuanying",
    "Co Print", "CoLiDo", "Comgrow", "Creality", "Cubicon",
    "Custom", "DeltaMaker", "Dremel", "Elegoo", "Eryone",
    "FLSun", "Flashforge", "FlyingBear", "Folgertech", "Geeetech",
    "Ginger Additive", "InfiMech", "Kingroon", "Lulzbot", "MagicMaker",
    "Mellow", "OrcaArena", "OrcaFilamentLibrary", "Peopoly", "Phrozen",
    "Positron3D", "Prusa", "Qidi", "Raise3D", "Ratrig",
    "RolohaunDesign", "SecKit", "Sovol", "Tiertime", "Tronxy",
    "TwoTrees", "UltiMaker", "Vivedino", "Volumic", "Voron",
    "Voxelab", "Vzbot", "Wanhao", "Wanhao France", "WonderMaker",
    "Z-Bolt", "iQ",
)
KINDS = {"printer": "machine_list", "filament": "filament_list", "process": "process_list"}
MAX_INDEX = 256 * 1024
MAX_PRESET = 1024 * 1024


@lru_cache(maxsize=128)
def _manifest(vendor="Snapmaker", version=ENGINE_VERSION):
    if vendor not in VENDORS:
        raise OfficialProfileError("Select a manufacturer from the pinned Snapmaker Orca catalogue.")
    _source, _ref, base = snapmaker_profile_source(vendor, version)
    manifest, _ = _get_json(base + "/" + vendor + ".json", MAX_INDEX)
    if manifest.get("name") != vendor:
        raise OfficialProfileError("Pinned Snapmaker catalogue identity changed.")
    for key in KINDS.values():
        if not isinstance(manifest.get(key), list) or len(manifest[key]) > 6000:
            raise OfficialProfileError("Snapmaker native preset catalogue is invalid.")
    return manifest


def available_snapmaker_vendors(version=ENGINE_VERSION):
    resolve_official_release(ENGINE, version)
    return [{"id": vendor, "label": vendor} for vendor in VENDORS]


def _entries(kind, vendor="Snapmaker", version=ENGINE_VERSION):
    if kind not in KINDS:
        raise OfficialProfileError("Unsupported Snapmaker preset type.")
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


def official_catalogue_models(vendor="Snapmaker", version=ENGINE_VERSION):
    available_snapmaker_vendors(version)
    return models_from_machines(_entries("printer", vendor, version))


def known_incompatible_filament(vendor, version, printer_model, name, path):
    """Pinned v2.4.1 catalogue exception; don't infer compatibility from @K1-all."""
    if (vendor, version, name, path) != (
        "Creality", "2.4.1", "Creality Generic PLA @K1-all",
        "filament/Creality Generic PLA @K1-all.json",
    ):
        return False
    # This exact upstream child lists only K1C and K1 SE. Leave those
    # variants and unfiltered discovery untouched; do not edit its JSON.
    machine = re.sub(r"\s*\(?\s*\d+(?:\.\d+)?\s*(?:mm\s*)?nozzle\)?\s*$",
                     "", str(printer_model or ""), flags=re.I)
    return " ".join(machine.casefold().split()).removeprefix("creality ") in {"k1", "k1 max"}


def search_snapmaker_profiles(query, kind, vendor="Snapmaker", printer_model=None, *, offset=0, version=ENGINE_VERSION):
    available_snapmaker_vendors(version)
    if not isinstance(query, str) or len(query.strip()) > 80:
        raise OfficialProfileError("Search terms must be 80 characters or fewer.")
    candidates = [(name, path) for name, path in _entries(kind, vendor, version)
                  if not is_internal_official_preset(name, path) and (not query.strip() or fuzzy_name_match(name, query.strip().casefold()))]
    if printer_model:
        candidates = narrow_catalogue(candidates, kind, printer_model)
        if kind == "filament":
            candidates = [(name, path) for name, path in candidates
                          if not known_incompatible_filament(vendor, version, printer_model, name, path)]
    source, ref, _base = snapmaker_profile_source(vendor, version)
    return {
        "engine": ENGINE, "engine_version": version, "vendor": vendor,
        "kind": kind, "source": source, "ref": ref,
        "profiles": [{"name": n, "sub_path": p} for n, p in candidates[offset:offset + 40]],
        "total_matches": len(candidates), "import_status": "candidate_only",
    }


def fetch_snapmaker_profile(kind, name, subpath, vendor="Snapmaker", *, version=ENGINE_VERSION):
    available_snapmaker_vendors(version)
    if (name, subpath) not in _entries(kind, vendor, version):
        raise OfficialProfileError("Native preset is not in the pinned Snapmaker catalogue.")
    _source, _ref, base = snapmaker_profile_source(vendor, version)
    data, raw = _get_json(f"{base}/{vendor}/{subpath}", MAX_PRESET)
    expected = "machine" if kind == "printer" else kind
    if data.get("type") != expected:
        raise OfficialProfileError("Upstream Snapmaker preset type differs from the index.")
    if data.get("name") and data["name"] != name:
        raise OfficialProfileError("Upstream Snapmaker preset name differs from the index.")
    return raw
