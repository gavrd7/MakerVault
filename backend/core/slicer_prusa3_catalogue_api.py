"""Owner-scoped stock Prusa 3 catalogue using the exact active native worker."""
import hashlib
import json

from django.core.files.base import ContentFile
from django.db import transaction, IntegrityError
from django.http import JsonResponse

from .models import FileAsset, SlicerProfile
from .slicer_worker_client import read_prusa3_stock_profiles, SlicerWorkerError
from .slicer_prusa3_stock import (
    VERSION, ENGINE, VENDOR, SOURCE, stock_choices, reference_token,
    parse_reference, source_scope, encode_descriptor, decode_descriptor,
)


def _error(message, status=400):
    return JsonResponse({"error": str(message)[:240]}, status=status)


def installed_prusa3_profiles(request):
    """Use the existing profile browser envelope; no arbitrary paths or imports."""
    if request.method == "GET":
        if request.GET.get("version") != VERSION:
            return _error("Select the exact installed Prusa 3 beta.")
        try:
            if request.GET.get("catalogues") == "1":
                catalogue = read_prusa3_stock_profiles()
                return JsonResponse({"engine": ENGINE, "vendors": [{"id": VENDOR, "label": "Installed stock profiles"}],
                    "versions": [VERSION], "selected_version": VERSION, "source_engine_version": VERSION,
                    "ref": SOURCE, "native_profile_format": "prusa3-stock", "manual_import_available": False,
                    "official_search_available": bool(catalogue["printers"]), "verified_for_execution": False})
            if request.GET.get("brands") == "1":
                # The native stock catalogue does not identify filament brands.
                return JsonResponse({"brands": [], "engine_version": VERSION})
            if request.GET.get("models") == "1":
                catalogue = read_prusa3_stock_profiles()
                return JsonResponse({"engine": ENGINE, "models": catalogue["printers"]})
            kind, model = request.GET.get("kind", "printer"), request.GET.get("model") or None
            q, page = request.GET.get("q", ""), request.GET.get("page", "1")
            if len(q) > 80 or not page.isascii() or not page.isdecimal() or len(page) > 4 or not 1 <= int(page) <= 10000:
                return _error("Invalid stock profile search.")
            if kind not in {"printer", "process", "filament"}:
                return _error("Invalid stock profile kind.")
            if kind != "printer" and not model:
                return _error("Choose the stock printer model to see compatible profiles.")
            catalogue = read_prusa3_stock_profiles(model if kind != "printer" else None)
            choices = stock_choices(catalogue, kind, model)
            terms = q.casefold().split()
            matches = [row for row in choices if all(term in row["name"].casefold() for term in terms)]
            start = (int(page)-1)*40
            return JsonResponse({"engine": ENGINE, "engine_version": VERSION, "kind": kind,
                "vendor": VENDOR, "ref": SOURCE, "printer_model_filter": model,
                "profiles": [{"name": row["name"], "vendor": VENDOR, "sub_path": reference_token(row)}
                             for row in matches[start:start+40]],
                "total_matches": len(matches), "page": int(page), "page_size": 40,
                "total_pages": max(1, (len(matches)+39)//40), "import_status": "candidate_only"})
        except SlicerWorkerError:
            return _error("Installed Prusa 3 stock profiles are unavailable.", 503)
        except (ValueError, TypeError, KeyError):
            return _error("Invalid stock profile selection.")
    if not request.user.has_perm("core.add_fileasset"):
        return _error("You do not have permission to import native profiles.", 403)
    if len(request.body) > 4096:
        return _error("Native profile selection exceeds its limit.", 413)
    try:
        selection = json.loads(request.body.decode("utf-8"))
        if (not isinstance(selection, dict)
                or set(selection) != {"engine", "engine_version", "vendor", "kind", "name", "sub_path"}
                or selection["engine"] != ENGINE or selection["engine_version"] != VERSION
                or selection["vendor"] != VENDOR):
            raise ValueError
        chosen = parse_reference(selection["sub_path"])
        if (chosen["kind"], chosen["name"]) != (selection["kind"], selection["name"]):
            raise ValueError
        catalogue = read_prusa3_stock_profiles(chosen["printer"] if chosen["kind"] != "printer" else None)
        if chosen not in stock_choices(catalogue, chosen["kind"], chosen["printer"]):
            raise ValueError
        raw = encode_descriptor(chosen)
        digest = hashlib.sha256(raw).hexdigest()
        scope = source_scope(chosen)
        with transaction.atomic():
            profile = SlicerProfile.objects.filter(owner=request.user, engine=ENGINE,
                engine_version=VERSION, kind=chosen["kind"], name=chosen["name"], source_scope=scope).first()
            created = not bool(profile)
            if profile:
                if profile.content_sha256 != digest:
                    return _error("Stock preset identity changed; existing profile preserved.", 409)
            else:
                asset = FileAsset(owner=request.user, name=chosen["name"]+".json", category="source",
                    metadata={"original_name": chosen["name"]+".json", "extension":".json",
                              "slicer_profile_internal":True, "prusa3_stock_reference":True})
                asset.file = ContentFile(raw, name="prusa3-stock-reference.json")
                asset.save()
                profile = SlicerProfile.objects.create(owner=request.user, file_asset=asset,
                    engine=ENGINE, engine_version=VERSION, kind=chosen["kind"], name=chosen["name"],
                    source_scope=scope, provenance=SOURCE, content_sha256=digest, status="candidate")
        from .slicer_api import _profile_summary
        return JsonResponse({"profile":_profile_summary(profile), "engine_version":VERSION,
            "imported_profiles":[chosen["name"]] if created else [], "parent_chain_length":1,
            "execution_available":False, "warning":"Native stock reference imported as an unverified candidate."},
            status=201 if created else 200)
    except SlicerWorkerError:
        return _error("Installed Prusa 3 stock profiles are unavailable.", 503)
    except (ValueError, TypeError, KeyError, UnicodeError, OSError):
        return _error("Invalid or unavailable Prusa 3 stock profile selection.")
    except IntegrityError:
        return _error("Stock profile already registered.", 409)


def stock_plate_geometry(profile):
    """Display the exact owned printer stock reference's native rectangular bed."""
    asset = profile.file_asset
    if (profile.engine != ENGINE or profile.engine_version != VERSION or profile.kind != "printer"
            or asset.owner_id != profile.owner_id or profile.provenance != SOURCE):
        raise ValueError("Invalid Prusa 3 stock printer reference.")
    with asset.file.storage.open(asset.file.name, "rb") as stream:
        raw = stream.read(4097)
    chosen = decode_descriptor(raw)
    if (chosen["kind"] != "printer" or chosen["name"] != profile.name
            or source_scope(chosen) != profile.source_scope
            or hashlib.sha256(raw).hexdigest() != profile.content_sha256):
        raise ValueError("Prusa 3 stock printer reference changed.")
    catalogue = read_prusa3_stock_profiles(chosen["printer"])
    if chosen not in stock_choices(catalogue, "printer", chosen["printer"]):
        raise ValueError("Prusa 3 stock printer is unavailable.")
    x, y, z = catalogue["bed_size_mm"]
    return {"status":"available", "size_mm":[x,y,z],
            "polygon_mm":[[0,0],[x,0],[x,y],[0,y]],
            "bounds_mm":{"min":[0,0,0],"max":[x,y,z]},
            "fit_check":"not_performed"}

def stock_process_schema(profile, printer, filament):
    """Inspect exact selected stock trio using the native worker, not guessed INI values."""
    from .slicer_prusa3_job import read_stock_reference
    from .slicer_process_settings import PROCESS_FIELDS, BASIC_FIELDS, SECTION_FOR
    process=read_stock_reference(profile,profile.owner_id,"process",profile.name)
    machine=read_stock_reference(printer,profile.owner_id,"printer",printer.name)
    material=read_stock_reference(filament,profile.owner_id,"filament",filament.name)
    if not machine["printer"]==process["printer"]==material["printer"]:
        raise ValueError("Choose matching stock printer, process and filament profiles.")
    result=read_prusa3_stock_profiles(machine["name"],
        {"process":process["name"],"tool":process["tool"],"material":material["name"]})
    fields={}
    for key,current in result["process_values"].items():
        category,label,unit,lo,hi,integer=PROCESS_FIELDS[key]
        fields[key]={"category":category,"label":label,"unit":unit,"minimum":lo,"maximum":hi,
                     "integer":integer,"current":current,"level":"basic" if key in BASIC_FIELDS else "advanced",
                     "section":SECTION_FOR.get(key,"Advanced")}
    return fields
