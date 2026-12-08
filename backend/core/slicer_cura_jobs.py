"""Opt-in signed Cura slices in the normal private job and Library lifecycle.

These artifacts are not printer-qualified. No engine activation or firmware
access is granted by the staging flag or by a completed job.
"""
from decimal import Decimal
import hashlib
import json
import os
import uuid

from .models import FileAsset, Printer, SliceJob
from .slicer_cura_preview_contract import (
    CURA_TOWER_FOOTPRINT_MM, PREVIEW_OPT_IN, SHA256, dual_model_tools, preview_selection, preview_tower_position,
)

CURA_JOBS_OPT_IN = "MAKERVAULT_CURA_OFFLINE_JOBS"
# These are Workbench+Library qualification pairs, not the installer catalogue.
_SINGLE = {("5.14.0", machine) for machine in ("creality_ender3", "creality_ender3v2neo")}
_DUAL = {("5.14.0", "ultimaker_s5")}
_SCOPE = "cura-offline-job-v1"


def cura_jobs_enabled():
    return os.environ.get(PREVIEW_OPT_IN) == "1" and os.environ.get(CURA_JOBS_OPT_IN) == "1"


def cura_queue_available(user, identity):
    return (cura_jobs_enabled() and user.is_superuser
            and (identity["version"], identity["machine"]) in (_SINGLE | _DUAL))


def _model_digests(models):
    return [hashlib.sha256(model).hexdigest() for model in models]


def _load_selection(value):
    fields = {"version", "machine", "quality", "material"}
    if not isinstance(value, dict) or set(value) not in (fields, fields | {"material_2"}):
        raise ValueError("Choose an exact signed Cura printer, process and material.")
    selection = preview_selection(*(value[key] for key in ("version", "machine", "quality", "material")),
                                  material_2=value.get("material_2"))
    dual = "material_2" in selection
    scope = _DUAL if dual else _SINGLE
    if ("material_2" in value) != dual or (selection["version"], selection["machine"]) not in scope:
        raise ValueError("This Cura printer/version is not yet qualified for private Library slices.")
    return selection


def create_cura_draft(user, data):
    from .slicer_cura_preview_api import _approved_plate, _ordered_tool_assignments, _prepared_models

    if not user.is_superuser or not cura_jobs_enabled():
        raise ValueError("Private Cura SliceJobs are not enabled for this account.")
    fields = {"engine", "printer_id", "cura_selection", "plate_objects"}
    if (not isinstance(data, dict)
            or set(data) not in (fields, fields | {"tool_assignments"}, fields | {"tool_assignments", "prime_tower"})
            or data["engine"] != "cura"
            or len(json.dumps(data, ensure_ascii=True)) > 16 * 1024):
        raise ValueError("Invalid Cura SliceJob configuration.")
    selection = _load_selection(data["cura_selection"])
    try:
        printer_id = uuid.UUID(str(data["printer_id"]))
    except (TypeError, ValueError, AttributeError):
        raise ValueError("Select one of your own active printers for the Library record.") from None
    printer = Printer.objects.filter(pk=printer_id, owner=user, is_active=True).first()
    if not printer:
        raise ValueError("Select one of your own active printers for the Library record.")

    rows = data["plate_objects"]
    receipt, bed = _approved_plate({key: selection[key] for key in ("version", "machine")})
    dual = "material_2" in selection
    if bed.get("tools", 1) != (2 if dual else 1) or dual != ("tool_assignments" in data):
        raise ValueError("Give each model an explicit tool for a qualified dual-tool Cura Library slice.")
    tower = None
    if "prime_tower" in data:
        if not dual or bed.get("tower_width_mm") != CURA_TOWER_FOOTPRINT_MM:
            raise ValueError("The signed Cura profile does not qualify for a Library prime tower.")
        tower = preview_tower_position(data["prime_tower"])
    tools = _ordered_tool_assignments(rows, data["tool_assignments"], require_both=tower is not None) if dual else None
    # The same owner-scoped preparation used by the signed Workbench preview
    # rejects unsupported edits. Bind the exact prepared bytes so a changed
    # source between enqueue and execution cannot silently change the result.
    models = _prepared_models(user, rows, bed, dual=dual)
    asset = FileAsset.objects.filter(
        pk=rows[0]["asset_id"], owner=user, category="mesh", superseded_by__isnull=True,
    ).first()
    if not asset:
        raise ValueError("Select your own current saved STL.")
    return SliceJob.objects.create(
        owner=user, printer=printer, input_asset=asset, engine="cura",
        engine_version=selection["version"], printer_preset=selection["machine"],
        process_preset=selection["quality"][:200], filament_preset=selection["material"][:200],
        nozzle_mm=Decimal("0.40"), settings={
            "workflow": "interactive", "plate_objects": rows, "save_gcode_to_library": True,
            "cura_offline": {"scope": _SCOPE, "selection": selection, "receipt": receipt,
                             "prepared_sha256": _model_digests(models),
                             **({"tools": tools} if dual else {}),
                             **({"prime_tower": tower} if tower is not None else {})},
        },
    )


def validate_cura_job(job):
    if (not cura_jobs_enabled() or not job.owner.is_superuser
            or not job.owner.is_active or not job.printer.is_active
            or job.printer.owner_id != job.owner_id or job.input_asset.owner_id != job.owner_id
            or job.input_asset.category != "mesh"
            or not FileAsset.objects.filter(pk=job.input_asset_id, superseded_by__isnull=True).exists()
            or job.output_asset_id):
        raise ValueError("Private Cura SliceJob approval or ownership has changed.")
    settings = job.settings or {}
    private = settings.get("cura_offline")
    rows = settings.get("plate_objects")
    if (set(settings) != {"workflow", "plate_objects", "save_gcode_to_library", "cura_offline"}
            or settings["workflow"] != "interactive" or settings["save_gcode_to_library"] is not True
            or not isinstance(private, dict)
            or set(private) not in ({"scope", "selection", "receipt", "prepared_sha256"},
                                    {"scope", "selection", "receipt", "prepared_sha256", "tools"},
                                    {"scope", "selection", "receipt", "prepared_sha256", "tools", "prime_tower"})
            or private["scope"] != _SCOPE or not isinstance(private["receipt"], str)
            or not SHA256.fullmatch(private["receipt"])
            or not isinstance(rows, list) or not 1 <= len(rows) <= 12
            or any(not isinstance(row, dict) for row in rows)
            or rows[0].get("asset_id") != str(job.input_asset_id)
            or not isinstance(private["prepared_sha256"], list) or len(private["prepared_sha256"]) != len(rows)
            or any(not isinstance(value, str) or not SHA256.fullmatch(value) for value in private["prepared_sha256"])):
        raise ValueError("Invalid saved Cura SliceJob.")
    selection = _load_selection(private["selection"])
    if ("material_2" in selection) != ("tools" in private):
        raise ValueError("Saved Cura tool assignments are missing or invalid.")
    if "tools" in private:
        selection["tools"] = dual_model_tools(private["tools"], model_count=len(rows),
                                              require_both="prime_tower" in private)
    if "prime_tower" in private:
        selection["prime_tower"] = preview_tower_position(private["prime_tower"])
    if (selection["version"] != job.engine_version or selection["machine"] != job.printer_preset
            or job.nozzle_mm != Decimal("0.40")):
        raise ValueError("Saved Cura job no longer matches its signed configuration.")
    return selection, private


def execute_cura_job(job):
    from .slicer_cura_preview_api import _approved_plate, _prepared_models, _preview_on_worker
    from .slicer_output import store_generated_gcode

    selection, private = validate_cura_job(job)
    receipt, bed = _approved_plate({key: selection[key] for key in ("version", "machine")})
    dual = "tools" in selection
    if (receipt != private["receipt"] or bed.get("tools", 1) != (2 if dual else 1)
            or ("prime_tower" in selection and bed.get("tower_width_mm") != CURA_TOWER_FOOTPRINT_MM)):
        raise ValueError("The installed Cura qualification changed; create a new slice.")
    models = _prepared_models(job.owner, job.settings["plate_objects"], bed, dual=dual)
    if _model_digests(models) != private["prepared_sha256"]:
        raise ValueError("A Cura source model changed; create a new slice.")
    output = _preview_on_worker(selection, receipt, models, _return_gcode=True)
    if dual:
        raw, offsets = output
        return store_generated_gcode(job.pk, raw, cura_visualisation={
            "bed_size_mm": bed["size_mm"], "tool_offsets": offsets,
        })
    return store_generated_gcode(job.pk, output)
