"""Shared official-profile API adapter for the signed Cura installer catalogue."""
import base64
import hashlib
import json
import math
from pathlib import PurePosixPath

from django.core.files.base import ContentFile
from django.db import transaction, IntegrityError
from django.http import JsonResponse

from .models import FileAsset, SlicerProfile
from .slicer_cura_preview_contract import SHA256
from .slicer_cura_catalogue_api import _VERSION
from .slicer_engine_installer_client import installer_request, EngineInstallerUnavailable

_SUFFIX = {"printer": ("definitions/", ".def.json", 1024 * 1024),
           "filament": ("materials/", ".xml.fdm_material", 512 * 1024),
           "process": ("quality/", ".inst.cfg", 256 * 1024)}


def _error(message, status=400):
    return JsonResponse({"error": message}, status=status)


def _row(item, kind):
    prefix, suffix, _ = _SUFFIX[kind]
    keys = {"name", "vendor", "sub_path", "sha256"}
    if kind in {"printer", "process"}:
        keys.add("family")
    if kind == "printer":
        keys |= {"definition_id", "native_tools"}
    if (not isinstance(item, dict) or set(item) != keys
            or any(not isinstance(item[k], str) for k in keys - {"native_tools"})
            or not 0 < len(item["name"]) <= 200 or len(item["vendor"]) > 200
            or not SHA256.fullmatch(item["sha256"])):
        raise ValueError("Invalid signed Cura profile metadata.")
    path = item["sub_path"]
    if (not path.startswith(prefix) or not path.endswith(suffix) or len(path) > 240
            or "\\" in path or any(part in {"", ".", ".."} for part in path.split("/"))):
        raise ValueError("Invalid signed Cura profile path.")
    if kind == "printer" and (path != prefix + item["definition_id"] + suffix
                             or type(item["native_tools"]) is not int or not 0 <= item["native_tools"] <= 32):
        raise ValueError("Invalid signed Cura machine.")
    return item


def _call(version, kind, operation, *, vendor="", model="", q="", offset=0, sub_path=""):
    if (not isinstance(version, str) or not _VERSION.fullmatch(version)
            or not isinstance(kind, str) or kind not in _SUFFIX
            or any(not isinstance(x, str) or len(x) > n for x, n in
                   [(vendor, 200), (model, 200), (q, 80), (sub_path, 240)])):
        raise ValueError("Invalid Cura profile selection.")
    reply = installer_request("POST", "/cura-profiles", {
        "engine": "cura", "action": "official-profiles", "operation": operation,
        "version": version, "kind": kind, "vendor": vendor, "model": model,
        "q": q, "offset": offset, "sub_path": sub_path,
    })
    receipt = reply.get("source_receipt_sha256")
    if (reply.get("engine") != "cura" or reply.get("version") != version or reply.get("kind") != kind
            or not isinstance(receipt, str) or not SHA256.fullmatch(receipt)):
        raise ValueError("Mismatched signed Cura catalogue identity.")
    return reply, receipt


def official_cura_profiles(request):
    try:
        if request.method == "GET":
            p = request.GET
            if any(len(p.getlist(k)) != 1 for k in p):
                raise ValueError("Duplicate Cura catalogue selector.")
            version, kind = p.get("version", ""), p.get("kind", "printer")
            vendor = p.get("brand", "") if kind == "filament" else p.get("vendor", "")
            if any(p.get(k) == "1" for k in ("catalogues", "models", "brands")):
                if p.get("brands") == "1":
                    kind = "filament"
                reply, _ = _call(version, kind, "facets", vendor="" if vendor == "all" else vendor)
                for field in ("vendors", "models", "brands"):
                    if not isinstance(reply.get(field), list) or len(reply[field]) > 5000 or any(
                        not isinstance(x, str) or not 0 < len(x) <= 200 for x in reply[field]
                    ):
                        raise ValueError("Invalid Cura catalogue filters.")
                return JsonResponse({
                    "engine": "cura", "source_engine_version": version, "selected_version": version,
                    "versions": [version], "native_profile_format": "Cura",
                    "official_search_available": True, "manual_import_available": False,
                    "vendors": [{"id": "all", "label": "All manufacturers"}] +
                               [{"id": x, "label": x} for x in reply["vendors"]],
                    "models": reply["models"], "brands": reply["brands"],
                })
            page = p.get("page", "1")
            if not page.isascii() or not page.isdecimal() or not 1 <= len(page) <= 3 or not 1 <= int(page) <= 501:
                raise ValueError("Invalid Cura profile page.")
            page = int(page)
            reply, receipt = _call(version, kind, "search", vendor="" if vendor == "all" else vendor,
                                   model=p.get("model", ""), q=p.get("q", ""), offset=(page - 1) * 40)
            total, rows = reply.get("total_matches"), reply.get("profiles")
            if type(total) is not int or not 0 <= total <= 20000 or not isinstance(rows, list) or len(rows) > 40:
                raise ValueError("Invalid Cura profile page.")
            return JsonResponse({
                "engine": "cura", "engine_version": version, "kind": kind,
                "profiles": [{**_row(row, kind), "source_receipt": receipt} for row in rows],
                "vendor": vendor or "all manufacturers", "ref": version, "printer_model_filter": p.get("model", ""),
                "page": page, "page_size": 40, "total_matches": total, "total_pages": max(1, math.ceil(total / 40)),
            })
        if not request.user.has_perm("core.add_fileasset"):
            return _error("You do not have permission to import slicing profiles.", 403)
        s = json.loads(request.body)
        if not isinstance(s, dict) or set(s) != {"engine", "engine_version", "kind", "vendor", "name", "sub_path", "source_receipt"}:
            raise ValueError("Invalid Cura profile selection.")
        version, kind = s["engine_version"], s["kind"]
        reply, receipt = _call(version, kind, "import", sub_path=s["sub_path"])
        row = _row(reply.get("profile"), kind)
        if receipt != s["source_receipt"] or row["name"] != s["name"] or row["sub_path"] != s["sub_path"]:
            return _error("The signed Cura profile changed. Search again before importing.", 409)
        raw = base64.b64decode(reply["content"], validate=True)
        if not 0 < len(raw) <= _SUFFIX[kind][2] or hashlib.sha256(raw).hexdigest() != row["sha256"]:
            raise ValueError("Cura profile bytes do not match the signed source.")
        # Separate actual resource paths even when a release repeats a display name.
        scope = "cura:" + receipt + ":" + hashlib.sha256(row["sub_path"].encode()).hexdigest()
        with transaction.atomic():
            query = dict(owner=request.user, engine="cura", engine_version=version,
                         kind=kind, name=row["name"], source_scope=scope)
            profile = SlicerProfile.objects.filter(**query).first()
            created = profile is None
            if created:
                filename = PurePosixPath(row["sub_path"]).name
                asset = FileAsset(owner=request.user, name=filename, category="source", metadata={
                    "original_name": filename, "slicer_profile_internal": True,
                    "cura_official_profile": {"receipt": receipt, "path": row["sub_path"],
                         "vendor": row["vendor"], "family": row.get("family"),
                         "machine": row.get("definition_id"), "native_tools": row.get("native_tools")},
                })
                asset.file = ContentFile(raw, name="official-cura" + _SUFFIX[kind][1])
                asset.save()
                profile = SlicerProfile.objects.create(**query, file_asset=asset, status="candidate",
                    provenance=("Signed Cura " + version + " · " + row["vendor"])[:200],
                    content_sha256=row["sha256"])
            elif profile.content_sha256 != row["sha256"]:
                return _error("The saved Cura profile differs from the signed source.", 409)
        from .slicer_api import _profile_summary
        return JsonResponse({"profile": _profile_summary(profile), "engine_version": version,
                             "parent_chain_length": 1, "execution_available": False}, status=201 if created else 200)
    except EngineInstallerUnavailable:
        return _error("Installed official Cura profiles are unavailable.", 503)
    except (ValueError, TypeError, KeyError, UnicodeError):
        return _error("Invalid or unverified Cura profile selection.")
    except IntegrityError:
        return _error("This Cura profile was just imported. Reload Saved profiles.", 409)
