"""Shared cross-engine native filament catalogue discovery.

Read-only candidate search. Each result retains its actual engine-native source
vendor and is imported through the existing provenance-checked import path.
"""
from concurrent.futures import ThreadPoolExecutor

from .slicer_official_profiles import OfficialProfileError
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
    return sorted({
        "crealityprint": CREALITY,
        "bambustudio": BAMBU,
        "prusaslicer": PRUSA,
        "snapmakerorca": SNAPMAKER,
        "elegooslicer": ELEGOO,
    }[engine], key=str.casefold)


def search_native_filaments(engine, query="", *, brand="", version, offset=0,
                            printer_model=None):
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

    def collect(vendor):
        try:
            # Fetch the full upstream index by using the engine-native provider.
            # Individual providers paginate results at 40; walk bounded pages.
            first = search(query, "filament", vendor, printer_model=printer_model,
                           version=version, offset=0)
            total = first["total_matches"]
            if type(total) is not int or not 0 <= total <= 10000:
                raise OfficialProfileError("Native filament catalogue exceeds its bounds.")
            rows = list(first["profiles"])
            for position in range(40, total, 40):
                next_page = search(query, "filament", vendor,
                                   printer_model=printer_model,
                                   version=version, offset=position)
                rows.extend(next_page["profiles"])
            return vendor, rows, None
        except OfficialProfileError as exc:
            return vendor, [], str(exc)

    chosen = [brand] if brand else vendors
    with ThreadPoolExecutor(max_workers=8) as pool:
        collected = list(pool.map(collect, chosen))
    if collected and all(error for _, _, error in collected):
        raise OfficialProfileError("Official filament catalogue sources are unavailable.")
    matches = [
        {**row, "vendor": vendor}
        for vendor, rows, _ in collected for row in rows
    ]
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
