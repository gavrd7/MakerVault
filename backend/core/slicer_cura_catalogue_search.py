"""Bounded, inert Cura profile search for a future authenticated endpoint.

This module does not expose an HTTP route, run CuraEngine, or activate Cura.
Inputs originate from a verified, version-bound installed catalogue.
The same release must be selected again when a candidate is imported.
"""
from dataclasses import dataclass
import re

from .slicer_cura_definitions import CuraDefinitionError
from .slicer_cura_installed_catalogue import CuraInstalledProfileCatalogue

_MAX_QUERY = 100
_MAX_OFFSET = 20000
_MAX_PAGE = 100
_ALLOWED_KINDS = frozenset(("printers", "materials", "instances"))
_TOKEN = re.compile(r"^[a-z0-9][a-z0-9 _./()+-]*$", re.IGNORECASE)


@dataclass(frozen=True)
class CuraCataloguePage:
    version: str
    kind: str
    items: tuple
    total: int
    offset: int
    next_offset: int | None
    status: str = "preview_only"


def search_cura_catalogue(catalogue, *, kind="printers", query="", offset=0, limit=50):
    """Return a stable, bounded search page without cross-version lookup.

    A search result is not a profile-admission receipt. Printer metadata is
    deliberately projected rather than returning mutable backend internals.
    """
    if not isinstance(catalogue, CuraInstalledProfileCatalogue) or catalogue.status != "preview_only":
        raise CuraDefinitionError("Untrusted Cura catalogue.")
    if kind not in _ALLOWED_KINDS:
        raise CuraDefinitionError("Invalid Cura catalogue category.")
    if (not isinstance(query, str) or len(query) > _MAX_QUERY
            or (query and not _TOKEN.fullmatch(query))):
        raise CuraDefinitionError("Invalid Cura search text.")
    if (type(offset) is not int or not 0 <= offset <= _MAX_OFFSET
            or type(limit) is not int or not 1 <= limit <= _MAX_PAGE):
        raise CuraDefinitionError("Invalid Cura catalogue page bounds.")
    terms = query.casefold().split()
    if kind == "printers":
        source = catalogue.printers
        def label(item):
            if not isinstance(item, dict):
                raise CuraDefinitionError("Invalid Cura printer entry.")
            return " ".join(str(item.get(k, "")) for k in ("definition_id", "name", "manufacturer")).casefold()
        def project(item):
            if (item.get("version") != catalogue.version
                    or item.get("status") != "preview_only"
                    or not isinstance(item.get("definition_id"), str)
                    or not isinstance(item.get("name"), str)
                    or not isinstance(item.get("manufacturer"), str)):
                raise CuraDefinitionError("Cura printer version mismatch.")
            return {
                "definition_id": item["definition_id"],
                "name": item["name"],
                "manufacturer": item["manufacturer"],
                "version": catalogue.version,
                "status": "preview_only",
            }
    else:
        source = catalogue.material_candidates if kind == "materials" else catalogue.instance_candidates
        def label(item):
            if not isinstance(item, str):
                raise CuraDefinitionError("Invalid Cura candidate entry.")
            return item.casefold()
        def project(item):
            return {"resource_path": item, "version": catalogue.version, "status": "preview_only"}
    if not isinstance(source, (tuple, list)) or len(source) > 20000:
        raise CuraDefinitionError("Invalid Cura catalogue size.")
    matched = []
    for item in source:
        text = label(item)
        # Validate even entries outside the selected page so malformed trusted
        # metadata cannot silently disappear through a search filter.
        projected = project(item)
        if all(term in text for term in terms):
            matched.append(projected)
    # Upstream installed catalogue is sorted; ensure stable pagination even if
    # an alternate caller supplies a different order.
    field = "definition_id" if kind == "printers" else "resource_path"
    matched.sort(key=lambda item: (item[field].casefold(), item[field]))
    total = len(matched)
    page = tuple(matched[offset:offset + limit])
    end = offset + len(page)
    return CuraCataloguePage(
        version=catalogue.version, kind=kind, items=page, total=total,
        offset=offset, next_offset=end if end < total else None,
    )
