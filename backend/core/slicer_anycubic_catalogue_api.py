"""Owner-scoped installed Anycubic native profile browser and candidate importer.

The isolated authenticated installer owns the exact versioned publisher
resources; browser requests never select a network host or filesystem root.
"""
import hashlib
import json
import re
from uuid import UUID

from django.core.files.base import ContentFile
from django.db import transaction, IntegrityError
from django.http import JsonResponse

from .models import FileAsset, Printer, SlicerProfile
from .slicer_engine_installer_client import installer_request, EngineInstallerUnavailable
from .slicer_anycubic_installed_profiles import (
    search_installed_anycubic, fetch_installed_anycubic_chain,
    AnycubicInstalledProfileError, SOURCE, installed_anycubic_vendors, VENDOR)
from .slicer_profiles import inspect_native_profile, SlicerProfileError
from .slicer_native_filament_catalogues import rank_native_slot_filaments


def _error(message, status=400):
    return JsonResponse({"error": str(message)[:240]}, status=status)


def _search_slot_filaments(version, printer, product, material, manufacturer, offset):
    # Only consult the publisher's catalogue and relevant verified vendor indexes.
    # Bound installer requests independently of the size of the native store.
    vendors = installed_anycubic_vendors(version, "filament")
    identities = {"anycubic", str(printer.manufacturer or "").strip().casefold(),
                  manufacturer.strip().casefold()}
    chosen = [v for v in dict.fromkeys(vendors) if v.casefold() in identities]
    if not chosen and len(vendors) == 1:
        chosen = vendors
    terms = list(dict.fromkeys(term.strip() for term in (product, material) if term.strip()))
    candidates = {}
    valid_sources = 0
    for vendor in chosen:
        try:
            for term in terms:
                result = search_installed_anycubic(version, "filament", query=term, vendor=vendor)
                for row in result["profiles"]:
                    candidates[(vendor, row["sub_path"], row["name"])] = {**row, "vendor": vendor}
            valid_sources += 1
        except (AnycubicInstalledProfileError, EngineInstallerUnavailable):
            continue
    if chosen and not valid_sources:
        raise AnycubicInstalledProfileError("Selected installed filament sources are unavailable.")
    model = (printer.model or printer.name or "").strip()
    ranked = rank_native_slot_filaments(candidates.values(), printer_model=model,
                                        product=product, material=material, manufacturer=manufacturer)
    return {"profiles": ranked[offset:offset + 40], "total_matches": len(ranked),
            "engine": "anycubicslicernext", "engine_version": version, "kind": "filament",
            "source": "installed-official-vendor-runtime", "import_status": "candidate_only",
            "printer_model_filter": model}


def installed_anycubic_profiles(request):
    if request.method == "GET":
        version = request.GET.get("version", "")
        kind = request.GET.get("kind", "printer")
        vendor = request.GET.get("vendor", "Anycubic")
        try:
            if not isinstance(version, str) or not re.fullmatch(r"[0-9]+(?:\.[0-9]+){3}", version):
                raise AnycubicInstalledProfileError("Select the exact installed Anycubic version.")
            if request.GET.get("catalogues") == "1":
                result = installer_request("GET", "/status")
                installed = result.get("installed_versions", {}).get("anycubicslicernext", [])
                available = any(row.get("version") == version for row in installed)
                vendors = installed_anycubic_vendors(version, kind) if available else []
                return JsonResponse({
                    "engine": "anycubicslicernext",
                    "vendors": [{"id": v, "label": v} for v in vendors],
                    "versions": [version], "selected_version": version,
                    "source_engine_version": version, "ref": "installed-" + version,
                    "native_profile_format": "anycubic-json",
                    "manual_import_available": True,
                    "official_search_available": bool(vendors),
                    "verified_for_execution": False,
                })
            if request.GET.get("brands") == "1":
                return JsonResponse({"brands": installed_anycubic_vendors(version, kind), "engine_version": version})
            if request.GET.get("models") == "1":
                result = installer_request("POST", "/native-profiles", {
                    "engine": "anycubicslicernext", "version": version,
                    "kind": "printer", "action": "models", "vendor": vendor})
                if (result.get("engine") != "anycubicslicernext"
                        or result.get("engine_version") != version
                        or result.get("vendor", "Anycubic") != vendor
                        or not isinstance(result.get("models"), list)
                        or len(result["models"]) > 5000):
                    raise AnycubicInstalledProfileError("Installed model catalogue is invalid.")
                return JsonResponse({"engine": "anycubicslicernext", "models": result["models"]})
            page_value = request.GET.get("page", "1")
            if not page_value.isascii() or not page_value.isdecimal() or len(page_value) > 4:
                raise AnycubicInstalledProfileError("Invalid native preset page.")
            page = int(page_value)
            if not 1 <= page <= 126:
                raise AnycubicInstalledProfileError("Native preset page is outside the bounded index.")
            query = request.GET.get("q", "")
            if request.GET.get("slot_discovery") == "1":
                try:
                    printer_id = UUID(request.GET.get("printer_id", ""))
                except ValueError:
                    return _error("Slot profile discovery requires a selected printer.")
                if kind != "filament" or request.GET.get("model") or len(query) > 80:
                    return _error("Invalid slot filament search.")
                printer = Printer.objects.filter(pk=printer_id, owner=request.user, is_active=True).first()
                if not printer:
                    return _error("Selected printer is not available to this account.", 404)
                result = _search_slot_filaments(
                    version, printer, query, request.GET.get("material", "")[:32],
                    request.GET.get("manufacturer", "")[:80], (page - 1) * 40)
            else:
                result = search_installed_anycubic(version, kind, query=query,
                                                   offset=(page - 1) * 40, vendor=vendor)
            result.update({
                "vendor": vendor,
                "page": page, "page_size": 40,
                "total_pages": max(1, (result["total_matches"] + 39) // 40),
                "printer_model_filter": result.get("printer_model_filter", request.GET.get("model", "")[:200]),
            })
            return JsonResponse(result)
        except (EngineInstallerUnavailable, AnycubicInstalledProfileError,
                ValueError, TypeError, UnicodeError, OSError):
            return _error("Installed official Anycubic native profiles are unavailable.", 503)
    if not request.user.has_perm("core.add_fileasset"):
        return _error("You do not have permission to import native profiles.", 403)
    if len(request.body) > 4096:
        return _error("Native profile selection exceeds its limit.", 413)
    try:
        selection = json.loads(request.body.decode("utf-8"))
        if (not isinstance(selection, dict)
                or set(selection) - {"engine", "engine_version", "vendor",
                                     "kind", "name", "sub_path"}
                or selection.get("engine") != "anycubicslicernext"
                or not isinstance(selection.get("vendor", "Anycubic"), str)
                or not VENDOR.fullmatch(selection.get("vendor", "Anycubic"))):
            raise AnycubicInstalledProfileError("Invalid native profile selection.")
        version, kind = selection.get("engine_version"), selection.get("kind")
        name, path = selection.get("name"), selection.get("sub_path")
        vendor = selection.get("vendor", "Anycubic")
        chain = fetch_installed_anycubic_chain(version, kind, name=name, sub_path=path, vendor=vendor)
        scope = SOURCE + "@" + version + "/" + vendor
        prepared = []
        for preset_name, relative_path, raw in chain:
            digest = hashlib.sha256(raw).hexdigest()
            existing = SlicerProfile.objects.filter(
                owner=request.user, engine="anycubicslicernext",
                engine_version=version, kind=kind, name=preset_name,
                source_scope=scope).first()
            if existing:
                if existing.content_sha256 != digest:
                    raise AnycubicInstalledProfileError("Native preset hash changed within installed release.")
                continue
            provenance = scope + "/" + relative_path
            if len(provenance) > 200:
                raise AnycubicInstalledProfileError("Installed native profile path is too long.")
            asset = FileAsset(
                owner=request.user, name=preset_name + ".json", category="source",
                metadata={"original_name": preset_name + ".json",
                          "extension": ".json", "slicer_profile_internal": True})
            asset.file = ContentFile(raw, name="official-anycubicslicernext-profile.json")
            details = inspect_native_profile(asset, "anycubicslicernext")
            if details["sha256"] != digest:
                raise AnycubicInstalledProfileError("Native preset digest differs from source.")
            prepared.append((preset_name, asset, provenance, digest))
        with transaction.atomic():
            created = []
            for preset_name, asset, provenance, digest in prepared:
                asset.save()
                SlicerProfile.objects.create(
                    owner=request.user, file_asset=asset,
                    engine="anycubicslicernext", engine_version=version,
                    kind=kind, name=preset_name, source_scope=scope,
                    provenance=provenance, content_sha256=digest, status="candidate")
                created.append(preset_name)
            profile = SlicerProfile.objects.get(
                owner=request.user, engine="anycubicslicernext",
                engine_version=version, kind=kind, name=name, source_scope=scope)
        from .slicer_api import _profile_summary
        return JsonResponse({
            "profile": _profile_summary(profile), "engine_version": version,
            "imported_profiles": created, "parent_chain_length": len(chain),
            "execution_available": False,
            "warning": "Version-scoped official Anycubic preset imported as an unverified candidate.",
        }, status=201 if created else 200)
    except (AnycubicInstalledProfileError, ValueError, TypeError, UnicodeError,
            SlicerProfileError, OSError) as exc:
        return _error(str(exc))
    except IntegrityError:
        return _error("Installed native profile is already registered.", 409)
