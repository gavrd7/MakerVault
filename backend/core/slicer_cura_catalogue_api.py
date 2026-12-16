"""Owner-authenticated, read-only official Cura profile discovery.

Cura remains excluded from the live engine registry and slice admission.
Only approved, signed installer receipts may supply candidate metadata.
No profile files or arbitrary URLs are accepted from browser requests.
"""
import re

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_GET

from .slicer_engine_installer_client import installer_request, EngineInstallerUnavailable

_VERSION = re.compile(r"^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$")
_QUERY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _./()+-]{0,99}$")
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$")
_SHA = re.compile(r"^[a-f0-9]{64}$")
_KINDS = frozenset(("printers", "materials", "instances"))
_PAGE_SIZE = 40


def _unavailable():
    return JsonResponse({"error": "Verified Cura profile candidates are unavailable."},
                        status=503)


def _checked_versions(data):
    if (not isinstance(data, dict) or data.get("engine") != "cura"
            or data.get("status") != "preview_only"
            or not isinstance(data.get("versions"), list)
            or len(data["versions"]) > 100):
        raise ValueError("Untrusted Cura version inventory.")
    found = set()
    result = []
    for row in data["versions"]:
        if (not isinstance(row, dict)
                or set(row) not in (
                    {"version", "status", "candidate_only"},
                    {"version", "status", "candidate_only", "source_receipt_sha256"},
                )
                or not isinstance(row.get("version"), str)
                or not _VERSION.fullmatch(row["version"])
                or row["version"] in found
                or row.get("candidate_only") is not True
                or row.get("status") not in ("baseline_qualified", "invalid")
                or (row["status"] == "baseline_qualified"
                    and (not isinstance(row.get("source_receipt_sha256"), str)
                         or not _SHA.fullmatch(row["source_receipt_sha256"])))):
            raise ValueError("Invalid Cura version qualification row.")
        found.add(row["version"])
        result.append({
            "version": row["version"], "status": row["status"],
            "candidate_only": True,
        })
    return result


def cura_runtime_inventory(request_installer=None):
    """Return signed installer inventory and its receipt-bound default."""
    request_installer = request_installer or installer_request
    inventory = request_installer("POST", "/cura-profiles", {
        "engine": "cura", "action": "versions",
    })
    versions = _checked_versions(inventory)
    receipts = {row["version"]: row["source_receipt_sha256"]
                for row in inventory["versions"] if row["status"] == "baseline_qualified"}
    if not receipts:
        return versions, None
    try:
        if "selection" in inventory:
            candidate = inventory["selection"]
        else:
            # Older workers do not include a selection in the inventory.
            selected = request_installer("POST", "/cura-profiles", {
                "engine": "cura", "action": "preview-selection",
            })
            if selected.get("engine") != "cura" or selected.get("status") != "preview_only":
                return versions, None
            candidate = selected.get("selection")
        if (isinstance(candidate, dict) and candidate.get("candidate_only") is True
                and isinstance(candidate.get("version"), str)
                and candidate["version"] in receipts
                and candidate.get("source_receipt_sha256") == receipts[candidate["version"]]):
            return versions, candidate["version"]
    except (EngineInstallerUnavailable, ValueError, TypeError, KeyError, AttributeError):
        pass
    return versions, None


def _checked_page(data, *, version, kind, offset):
    if (not isinstance(data, dict) or data.get("engine") != "cura"
            or data.get("version") != version or data.get("kind") != kind
            or data.get("status") != "preview_only"
            or data.get("candidate_only") is not True
            or not isinstance(data.get("source_receipt_sha256"), str)
            or not _SHA.fullmatch(data["source_receipt_sha256"])
            or type(data.get("total")) is not int
            or not 0 <= data["total"] <= 20000
            or type(data.get("offset")) is not int or data["offset"] != offset
            or not isinstance(data.get("items"), list)
            or len(data["items"]) > _PAGE_SIZE):
        raise ValueError("Invalid Cura candidate profile page.")
    checked = []
    for item in data["items"]:
        if (not isinstance(item, dict)
                or item.get("version") != version
                or item.get("status") != "preview_only"):
            raise ValueError("Untrusted Cura candidate item.")
        if kind == "printers":
            if (set(item) != {
                    "definition_id", "name", "manufacturer", "version",
                    "status", "native_extruder_trains",
                }
                    or not isinstance(item.get("definition_id"), str)
                    or not _ID.fullmatch(item["definition_id"])
                    or not isinstance(item.get("name"), str)
                    or not 0 < len(item["name"]) <= 200
                    or not isinstance(item.get("manufacturer"), str)
                    or len(item["manufacturer"]) > 200
                    or type(item.get("native_extruder_trains")) is not int
                    or not 0 <= item["native_extruder_trains"] <= 32):
                raise ValueError("Invalid Cura printer candidate.")
            checked.append({key: item[key] for key in (
                "definition_id", "name", "manufacturer", "version", "status",
                "native_extruder_trains",
            )})
        else:
            if (set(item) != {"resource_path", "version", "status"}
                    or not isinstance(item.get("resource_path"), str)
                    or not 0 < len(item["resource_path"]) <= 240
                    or not item["resource_path"].startswith(
                        "materials/" if kind == "materials" else (
                            "quality/", "variants/", "intent/",
                            "quality_changes/", "variant_buildplates/"
                        ))):
                raise ValueError("Invalid Cura resource candidate.")
            checked.append({
                "resource_path": item["resource_path"],
                "version": version, "status": "preview_only",
            })
    next_offset = data.get("next_offset")
    if (next_offset is not None and (
            type(next_offset) is not int or
            next_offset != offset + len(checked) or
            next_offset >= data["total"])):
        raise ValueError("Invalid Cura catalogue pagination.")
    expected_count = min(_PAGE_SIZE, max(0, data["total"] - offset))
    if len(checked) != expected_count or (next_offset is None) != (offset + len(checked) >= data["total"]):
        raise ValueError("Cura catalogue count mismatch.")
    return checked, data["total"], next_offset


@login_required
@require_GET
def installed_cura_profiles(request):
    """List authenticated Cura release candidates; never import or slice."""
    if any(len(request.GET.getlist(key)) != 1 for key in request.GET):
        return JsonResponse({"error": "Duplicate Cura search selector."}, status=400)
    action = request.GET.get("action", "search")
    if action == "versions":
        if set(request.GET) != {"action"}:
            return JsonResponse({"error": "Invalid Cura version selector."}, status=400)
        try:
            versions = _checked_versions(installer_request("POST", "/cura-profiles", {
                "engine": "cura", "action": "versions",
            }))
        except (EngineInstallerUnavailable, ValueError, TypeError, KeyError):
            return _unavailable()
        return JsonResponse({
            "engine": "cura", "versions": versions, "status": "preview_only",
            "execution_available": False, "manual_import_available": False,
        })
    if action != "search" or set(request.GET) - {"action", "version", "kind", "q", "page"}:
        return JsonResponse({"error": "Invalid Cura search selector."}, status=400)
    version = request.GET.get("version", "")
    kind = request.GET.get("kind", "printers")
    query = request.GET.get("q", "")
    page_text = request.GET.get("page", "1")
    if (not _VERSION.fullmatch(version) or kind not in _KINDS
            or not isinstance(query, str) or len(query) > 100
            or (query and not _QUERY.fullmatch(query))
            or not page_text.isascii() or not page_text.isdecimal()
            or not 1 <= len(page_text) <= 3
            or not 1 <= int(page_text) <= 200):
        return JsonResponse({"error": "Invalid Cura profile search."}, status=400)
    page = int(page_text)
    offset = (page - 1) * _PAGE_SIZE
    try:
        result = installer_request("POST", "/cura-profiles", {
            "engine": "cura", "action": "search", "version": version,
            "kind": kind, "query": query, "offset": offset, "limit": _PAGE_SIZE,
        })
        rows, total, next_offset = _checked_page(
            result, version=version, kind=kind, offset=offset,
        )
    except (EngineInstallerUnavailable, ValueError, TypeError, KeyError):
        return _unavailable()
    return JsonResponse({
        "engine": "cura", "engine_version": version,
        "kind": kind, "items": rows, "total": total,
        "page": page, "page_size": _PAGE_SIZE,
        "next_page": page + 1 if next_offset is not None else None,
        "status": "preview_only", "execution_available": False,
        "manual_import_available": False,
    })
