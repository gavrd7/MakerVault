"""Shared cross-engine native filament catalogue discovery.

Read-only candidate search. Each result retains its actual engine-native source
vendor and is imported through the existing provenance-checked import path.
"""
from concurrent.futures import ThreadPoolExecutor
import re

from .slicer_official_profiles import OfficialProfileError
from .slicer_official_filter import fuzzy_name_match, is_internal_official_preset, profile_matches_printer
from .slicer_filament_brand_filter import GENERIC_FILAMENT_BRAND, is_generic_filament_preset
from .slicer_official_release_resolver import resolve_official_release

_ENGINE_VENDORS = {
    "crealityprint": "slicer_creality_official_profiles",
    "bambustudio": "slicer_bambu_official_profiles",
    "prusaslicer": "slicer_prusa_official_profiles",
    "snapmakerorca": "slicer_snapmaker_official_profiles",
    "elegooslicer": "slicer_elegoo_official_profiles",
}


def native_filament_manufacturers(engine, version):
    """Available upstream source catalogues for a pinned installed engine."""
    resolve_official_release(engine, version)
    if engine == "orcaslicer":
        from .slicer_official_profiles import all_official_filament_manufacturers
        return all_official_filament_manufacturers(version)
    if engine not in _ENGINE_VENDORS:
        raise OfficialProfileError("Native filament catalogue is not available for this engine.")
    from .slicer_creality_official_profiles import VENDORS as CREALITY
    from .slicer_bambu_official_profiles import VENDORS as BAMBU
    from .slicer_prusa_official_profiles import VENDORS as PRUSA
    from .slicer_snapmaker_official_profiles import VENDORS as SNAPMAKER
    from .slicer_elegoo_official_profiles import VENDORS as ELEGOO
    vendors = set({
        "crealityprint": CREALITY,
        "bambustudio": BAMBU,
        "prusaslicer": PRUSA,
        "snapmakerorca": SNAPMAKER,
        "elegooslicer": ELEGOO,
    }[engine])
    if engine == "crealityprint" and version == "8.0.0":
        from .slicer_creality_installed_profiles import installed_vendors
        vendors.intersection_update(installed_vendors())
    if engine in {"elegooslicer", "snapmakerorca"}:
        from .slicer_elegoo_official_profiles import _entries as elegoo_entries
        from .slicer_snapmaker_official_profiles import _entries as snapmaker_entries
        entries = elegoo_entries if engine == "elegooslicer" else snapmaker_entries
        if "OrcaFilamentLibrary" in vendors:
            try:
                native = entries("filament", "OrcaFilamentLibrary", version)
            except OfficialProfileError:
                native = []
            vendors.update(
                parts[1]
                for _name, path in native
                if len(parts := path.split("/")) >= 3 and parts[1] != "base"
            )
    # Generic is a cross-catalogue search option, not a native vendor folder.
    vendors.add(GENERIC_FILAMENT_BRAND)
    return sorted(vendors, key=str.casefold)


def rank_native_slot_filaments(rows, *, printer_model, product, material, manufacturer, engine=None):
    """Rank candidates before truncation; never present other machines' explicit presets."""
    if engine == "bambustudio":
        # Upstream qualifies filament presets with short model IDs (for
        # example BBL X1C), while the machine record says Bambu Lab X1 Carbon.
        printer_model = re.sub(r"^bambu(?:lab| lab)?\s+", "", str(printer_model or ""), flags=re.I)
        if printer_model.casefold() == "x1 carbon":
            printer_model = "X1C"
    ranked = []
    for row in rows:
        name, path = row["name"], row["sub_path"]
        if is_internal_official_preset(name, path):
            continue
        title, separator, suffix = name.rpartition("@")
        if not separator:
            title = name
        system = suffix.strip().casefold() == "system"
        if not profile_matches_printer(title if system else name, "filament", printer_model):
            continue
        exact = fuzzy_name_match(title, product)
        if not exact and (not material or not fuzzy_name_match(title, material)):
            continue
        manufacturer_match = fuzzy_name_match(title, manufacturer)
        generic = is_generic_filament_preset(title)
        priority = (not exact, not manufacturer_match, not generic,
                    not bool(separator and not system), name.casefold(),
                    row["vendor"].casefold(), path.casefold())
        ranked.append((priority, row))
    return [row for _, row in sorted(ranked, key=lambda entry: entry[0])]


def search_native_filaments(engine, query="", *, brand="", version, offset=0,
                            printer_model=None, slot_material=None, slot_manufacturer=""):
    """Search every compatible upstream manifest without mixing native formats."""
    resolve_official_release(engine, version)
    if engine == "orcaslicer":
        from .slicer_official_profiles import search_all_official_filaments
        return search_all_official_filaments(
            query, brand=brand, version=version, offset=offset,
            printer_model=printer_model)
    if not isinstance(query, str) or len(query.strip()) > 80:
        raise OfficialProfileError("Search terms must be 80 characters or fewer.")
    if type(offset) is not int or not 0 <= offset <= 400000:
        raise OfficialProfileError("Invalid native filament search offset.")
    vendors = native_filament_manufacturers(engine, version)
    if brand and brand not in vendors:
        raise OfficialProfileError("Select a listed filament manufacturer.")
    generic_only = brand == GENERIC_FILAMENT_BRAND
    if engine == "crealityprint":
        from .slicer_creality_official_profiles import search_creality_profiles as search
    elif engine == "bambustudio":
        from .slicer_bambu_native_profiles import search_bambu_native_profiles as search
    elif engine == "prusaslicer":
        from .slicer_prusa_official_profiles import search_prusa_profiles as search
    elif engine == "snapmakerorca":
        from .slicer_snapmaker_official_profiles import search_snapmaker_profiles as search
    elif engine == "elegooslicer":
        from .slicer_elegoo_official_profiles import search_elegoo_profiles as search
    else:
        raise OfficialProfileError("Unsupported native filament engine.")

    slot_search = slot_material is not None
    # Use the product and material together, still rank before pagination.
    terms = tuple(dict.fromkeys(term.strip() for term in (query, slot_material or "") if term.strip())) if slot_search else (query,)
    provider_printer = None if slot_search else printer_model

    def collect(vendor):
        try:
            # Fetch the full upstream index by using the engine-native provider.
            # Individual providers paginate results at 40; walk bounded pages.
            rows = {}
            for term in terms:
                first = search(term, "filament", vendor, printer_model=provider_printer,
                               version=version, offset=0)
                total = first["total_matches"]
                if type(total) is not int or not 0 <= total <= 10000:
                    raise OfficialProfileError("Native filament catalogue exceeds its bounds.")
                candidates = list(first["profiles"])
                for position in range(40, total, 40):
                    next_page = search(term, "filament", vendor,
                                       printer_model=provider_printer,
                                       version=version, offset=position)
                    candidates.extend(next_page["profiles"])
                rows.update(((row["name"], row["sub_path"]), row) for row in candidates)
            return vendor, list(rows.values()), None
        except OfficialProfileError as exc:
            return vendor, [], str(exc)

    from .slicer_elegoo_official_profiles import VENDORS as ELEGOO
    from .slicer_snapmaker_official_profiles import VENDORS as SNAPMAKER
    native_sources = {"elegooslicer": ELEGOO, "snapmakerorca": SNAPMAKER}
    source_vendors = ([item for item in vendors if item in native_sources[engine]]
                      if engine in native_sources else [
                          item for item in vendors if item != GENERIC_FILAMENT_BRAND
                      ])
    has_library = "OrcaFilamentLibrary" in source_vendors
    library_brand = bool(brand and not generic_only and brand not in source_vendors)
    chosen = (list(source_vendors) if generic_only else
              [("OrcaFilamentLibrary" if library_brand else brand)]
              if brand and (not has_library or library_brand) else
              [brand, "OrcaFilamentLibrary"] if brand and has_library
              and brand != "OrcaFilamentLibrary" else
              list(source_vendors) if not brand else [brand])
    with ThreadPoolExecutor(max_workers=8) as pool:
        collected = list(pool.map(collect, chosen))
    if collected and all(error for _, _, error in collected):
        raise OfficialProfileError("Official filament catalogue sources are unavailable.")
    matches = [
        {**row, "vendor": vendor}
        for vendor, rows, _ in collected for row in rows
        if not is_internal_official_preset(row["name"], row["sub_path"])
        if not generic_only or is_generic_filament_preset(row["name"])
        if not library_brand or (
            vendor == "OrcaFilamentLibrary" and
            row["sub_path"].startswith("filament/" + brand + "/"))
        if generic_only or not brand or vendor != "OrcaFilamentLibrary"
        or library_brand or brand == "OrcaFilamentLibrary"
        or row["sub_path"].startswith("filament/" + brand + "/")
    ]
    if slot_search:
        if engine == "snapmakerorca":
            from .slicer_snapmaker_official_profiles import known_incompatible_filament
            matches = [row for row in matches if not known_incompatible_filament(
                row["vendor"], version, printer_model, row["name"], row["sub_path"])]
        matches = rank_native_slot_filaments(
            matches, printer_model=printer_model, product=query,
            material=slot_material, manufacturer=slot_manufacturer, engine=engine)
    else:
        matches.sort(key=lambda row: (
            row["name"].casefold(), row["vendor"].casefold(),
            row["sub_path"].casefold()))
    release = resolve_official_release(engine, version)
    return {
        "engine": engine, "engine_version": version, "kind": "filament",
        "vendor": brand or "All filament manufacturers",
        "source": release.source, "ref": release.ref, "brand": brand,
        "profiles": matches[offset:offset + 40],
        "total_matches": len(matches),
        "import_status": "candidate_only",
        "partial_catalogues": sum(bool(problem) for _, _, problem in collected),
    }
