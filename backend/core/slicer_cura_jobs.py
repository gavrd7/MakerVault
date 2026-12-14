"""Signed Cura slices in the normal private job and Library lifecycle.

These artifacts are not printer-qualified. No engine activation or firmware
access is granted by the staging flag or by a completed job.
"""
from decimal import Decimal
import hashlib
import json
import os
import uuid

from django.db import transaction

from .models import FileAsset, Printer, SliceJob
from .slicer_cura_preview_contract import (
    COLOUR_INFILL_UNQUALIFIED, CURA_BASE_CUTTER_SHAPES, CURA_TOWER_FOOTPRINT_MM, MAX_CURA_CUTTERS, MAX_PLATE_MODELS, cura_workbench_enabled, SHA256,
    dual_model_tools, infill_brush_qualified, preview_selection, preview_tower_position, preview_tool_standby,
    MAX_CURA_NOZZLE_MODELS, NOZZLE_RECIPE_FIELDS, preview_nozzle_provenance, preview_nozzle_recipe, validate_nozzle_brush_intent,
    NOZZLE_MANUAL_TREE_SCOPE, NOZZLE_MANUAL_RAFT_SCOPE, nozzle_manual_support_scope, validate_nozzle_plate_controls, validate_nozzle_brush_adhesion, object_process_settings, validate_object_shells, validate_object_walls, validate_object_infill, validate_object_support, validate_object_fuzzy,
)

CURA_JOBS_OPT_IN = "MAKERVAULT_CURA_OFFLINE_JOBS"
_SCOPE = "cura-offline-job-v1"
_NOZZLE_SCOPE = "cura-offline-nozzle-job-v1"
_NOZZLE_MANUAL_SUPPORT_JOB_SCOPES = {
    NOZZLE_MANUAL_TREE_SCOPE: "cura-offline-nozzle-manual-tree-job-v1",
    NOZZLE_MANUAL_RAFT_SCOPE: "cura-offline-nozzle-manual-support-raft-job-v1",
}
_NOZZLE_CONTROLS_JOB_SCOPE = "cura-offline-nozzle-plate-controls-job-v1"
_NOZZLE_BRUSH_ADHESION_JOB_SCOPES = {
    "seam": "cura-offline-nozzle-seam-adhesion-job-v1",
    "support": "cura-offline-nozzle-support-adhesion-job-v1",
    "seam+support": "cura-offline-nozzle-seam-support-adhesion-job-v1",
}
_NOZZLE_BRUSH_JOB_SCOPES = {
    "seam": "cura-offline-nozzle-seam-job-v1",
    "support": "cura-offline-nozzle-support-job-v1",
    "seam+support": "cura-offline-nozzle-seam-support-job-v1",
}
_VOLUME_SCOPE = "cura-offline-volume-job-v1"
_BRUSH_SCOPE = "cura-offline-brush-job-v1"
_TWO_MODEL_BRUSH_JOB_SCOPE = "cura-offline-two-model-brush-job-v1"
_MULTI_MODEL_BRUSH_JOB_SCOPE = "cura-offline-multi-model-brush-job-v1"
# Retain the original private scope and digest for previously saved colour pairs.
_COLOUR_PAIR_JOB_SCOPE = "cura-offline-colour-pair-job-v1"
_MODEL_BRUSH_SCOPES = (_TWO_MODEL_BRUSH_JOB_SCOPE, _MULTI_MODEL_BRUSH_JOB_SCOPE, _COLOUR_PAIR_JOB_SCOPE)
_SEAM_INFILL_SCOPE = "cura-offline-seam-infill-job-v1"
_SUPPORT_INFILL_SCOPE = "cura-offline-support-infill-job-v1"
_SEAM_SUPPORT_INFILL_SCOPE = "cura-offline-seam-support-infill-job-v1"
_BRUSH_INFILL_SCOPES = {
    "seam": _SEAM_INFILL_SCOPE, "support": _SUPPORT_INFILL_SCOPE,
    "seam+support": _SEAM_SUPPORT_INFILL_SCOPE,
}
_SEAM_CUTTER_SCOPE = "cura-offline-seam-negative-job-v1"
_SEAM_MIXED_SCOPE = "cura-offline-seam-negative-infill-job-v1"
_SEAM_CUTTER_SCOPES = (_SEAM_CUTTER_SCOPE, _SEAM_MIXED_SCOPE)
_SUPPORT_CUTTER_SCOPE = "cura-offline-manual-support-negative-job-v1"
_NOZZLE_SUPPORT_CUTTER_SCOPE = "cura-offline-nozzle-manual-support-negative-job-v1"
_AUTO_BLOCKER_CUTTER_SCOPE = "cura-offline-auto-support-blocker-negative-job-v1"
_NOZZLE_AUTO_BLOCKER_CUTTER_SCOPE = "cura-offline-nozzle-auto-support-blocker-negative-job-v1"
_SUPPORT_CUTTER_JOB_SCOPES = {
    "support": (_SUPPORT_CUTTER_SCOPE, _NOZZLE_SUPPORT_CUTTER_SCOPE),
    "auto_blocker": (_AUTO_BLOCKER_CUTTER_SCOPE, _NOZZLE_AUTO_BLOCKER_CUTTER_SCOPE),
    "auto_enforcer": ("cura-offline-auto-support-enforcer-negative-job-v1",
                      "cura-offline-nozzle-auto-support-enforcer-negative-job-v1"),
}
_SUPPORT_CUTTER_MODES = {scope: mode for mode, scopes in _SUPPORT_CUTTER_JOB_SCOPES.items() for scope in scopes}
_SUPPORT_CUTTER_SCOPES = tuple(_SUPPORT_CUTTER_MODES)
_NOZZLE_SUPPORT_CUTTER_SCOPES = {exact for _, exact in _SUPPORT_CUTTER_JOB_SCOPES.values()}
_BRUSH_VOLUME_SCOPES = (*_SUPPORT_CUTTER_SCOPES, *_SEAM_CUTTER_SCOPES, *_BRUSH_INFILL_SCOPES.values())
_SINGLE_BRUSH_MODES = ("seam", "support", "seam+support")
_COLOUR_BRUSH_MODES = ("colour", "colour+support")


def cura_jobs_enabled():
    return cura_workbench_enabled() and os.environ.get(CURA_JOBS_OPT_IN, "1") == "1"


def cura_queue_available(user, identity):
    # Called only after the installer has approved the signed placement.
    # Draft creation and execution independently recheck that capability.
    return cura_jobs_enabled() and user.has_perm("core.add_fileasset")


def _model_digests(models):
    return [hashlib.sha256(model).hexdigest() for model in models]


def _volume_digest(wire):
    """Bind geometry, ordering and infill density, not just input model bytes."""
    signature = {"cutters": _model_digests(wire.get("cutters", ()))}
    if "infill" in wire:
        raw, density = wire["infill"]
        signature["infill"] = [hashlib.sha256(raw).hexdigest(), density]
    return hashlib.sha256(json.dumps(signature, sort_keys=True).encode("ascii")).hexdigest()


def _prepare_job_volumes(volumes, rows, bed, *, brush_mode=None, automatic=False):
    from .slicer_cura_negative import prepare_cura_volumes

    return prepare_cura_volumes(volumes, [str(uuid.UUID(row["instance_id"])) for row in rows], bed, brush_mode=brush_mode, automatic=automatic)


def _brush_intent(value, rows, *, colour=False, seam_auto_supports=False):
    fields = {"mode", "auto_supports", "swatches"} if colour else {"mode", "auto_supports"}
    modes = _COLOUR_BRUSH_MODES if colour else _SINGLE_BRUSH_MODES
    if (not isinstance(value, dict) or set(value) != fields
            or value["mode"] not in modes or type(value["auto_supports"]) is not bool
            or (value["auto_supports"] and (value["mode"] == "colour" or
                (value["mode"] == "seam" and not seam_auto_supports)))
            or not isinstance(rows, list)
            or not 1 <= len(rows) <= MAX_PLATE_MODELS
            or any(not isinstance(row, dict) or ("paint_asset_id" in row and (
                not isinstance(row["paint_asset_id"], str) or not row["paint_asset_id"])) for row in rows)
            or not any(row.get("paint_asset_id") for row in rows)
            or (colour and any((row.get("colour_paint") or row.get("support_paint"))
                               and not row.get("paint_asset_id") for row in rows))):
        raise ValueError("Cura painted SliceJobs need owned STLs with qualified saved brushes.")
    return value


def _brush_digest(prepared, tower=None):
    # Per-model tool expectations are derived from the atlas being hashed.
    # Keep the original digest for already saved colour plate recipes.
    uv, png, mode, automatic = prepared[:4]
    hashes = ([None if pair == (None, None) else list(_model_digests(pair))
               for pair in zip(uv, png, strict=True)]
              if isinstance(uv, tuple) else _model_digests((uv, png)))
    signature = [*hashes, mode, automatic]
    if tower is not None:
        signature.append(tower)
    return hashlib.sha256(json.dumps(signature, ensure_ascii=True, sort_keys=True).encode("ascii")).hexdigest()


def _load_selection(value):
    fields = {"version", "machine", "quality", "material"}
    if isinstance(value, dict) and set(value) == NOZZLE_RECIPE_FIELDS:
        return preview_nozzle_recipe(value)
    if not isinstance(value, dict) or set(value) not in (fields, fields | {"material_2"}):
        raise ValueError("Choose an exact signed Cura printer, process and material.")
    selection = preview_selection(*(value[key] for key in ("version", "machine", "quality", "material")),
                                  material_2=value.get("material_2"))
    dual = "material_2" in selection
    if ("material_2" in value) != dual:
        raise ValueError("Choose a signed Cura material for each configured tool.")
    return selection


def _plate_label(value):
    if (not isinstance(value, str) or not 1 <= len(value.strip()) <= 64
            or any(ord(character) < 32 or ord(character) == 127 for character in value)):
        raise ValueError("Build plate label must be 1–64 printable characters.")
    return value.strip()


def create_cura_draft(user, data):
    from .slicer_cura_preview_api import (
        _approved_nozzle, _approved_plate, _check_cura_colour_brush_options, _ordered_tool_assignments,
        _prepared_brush, _prepared_models,
    )

    if not cura_queue_available(user, None):
        raise ValueError("Private Cura SliceJobs are not enabled for this account.")
    fields = {"engine", "printer_id", "cura_selection", "plate_objects"}
    optional = {"plate_label", "source_receipt", "tool_standby"}
    if (not isinstance(data, dict)
            or set(data) - optional not in (fields, fields | {"plate_volumes"}, fields | {"brush"},
                                 fields | {"brush", "plate_volumes"}, fields | {"plate_controls"},
                                 fields | {"brush", "plate_controls"},
                                 fields | {"brush", "model_adhesion"},
                                 fields | {"brush", "plate_volumes", "prime_tower"},
                                 fields | {"brush", "prime_tower"}, fields | {"tool_assignments"},
                                 fields | {"tool_assignments", "prime_tower"})
            or data["engine"] != "cura"
            or len(json.dumps(data, ensure_ascii=True)) > 16 * 1024):
        raise ValueError("Invalid Cura SliceJob configuration.")
    label = _plate_label(data.get("plate_label", "Plate 1"))
    expected_receipt = data.get("source_receipt")
    if "source_receipt" in data and (
            not isinstance(expected_receipt, str) or not SHA256.fullmatch(expected_receipt)):
        raise ValueError("Choose the exact signed Cura source again.")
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
    if expected_receipt is not None and expected_receipt != receipt:
        raise ValueError("The signed Cura source changed. Choose the version and profiles again.")
    dual = "material_2" in selection
    edited = "plate_volumes" in data
    painted = "brush" in data
    nozzle = None
    controls = model_adhesion = None
    if "model_adhesion" in data and "variant_path" not in selection:
        raise ValueError("Choose the original signed Cura nozzle before using model adhesion with paint.")
    if "plate_controls" in data:
        if "variant_path" not in selection or not isinstance(rows, list):
            raise ValueError("The Cura plate controls require the signed nozzle selection.")
        controls = validate_nozzle_plate_controls(data["plate_controls"], len(rows))
    if "variant_path" in selection:
        requested_brush = data.get("brush")
        requested_volumes = data.get("plate_volumes")
        nozzle_support_cutter = (isinstance(requested_brush, dict) and requested_brush.get("mode") == "support"
                                  and isinstance(requested_volumes, list) and len(requested_volumes) == 1
                                  and isinstance(requested_volumes[0], dict)
                                  and requested_volumes[0].get("kind") == "negative"
                                  and requested_volumes[0].get("shape") in CURA_BASE_CUTTER_SHAPES
                                  and "model_adhesion" not in data and controls is None)
        if (expected_receipt is None or not isinstance(rows, list) or not 1 <= len(rows) <= MAX_CURA_NOZZLE_MODELS
                or (edited and not nozzle_support_cutter) or "tool_assignments" in data or "prime_tower" in data
                or bed.get("tools", 1) != 1):
            raise ValueError("Choose up to two plain models or one with seam or support paint, and its exact signed Cura nozzle source.")
        if painted:
            validate_nozzle_brush_intent(data["brush"], len(rows))
            if "model_adhesion" in data:
                model_adhesion = validate_nozzle_brush_adhesion(data["model_adhesion"])
        nozzle = _approved_nozzle(selection, receipt)
        if nozzle.get("plain_only") and (painted or controls is not None):
            raise ValueError("This signed Cura nozzle qualifies for plain slicing with default native adhesion.")
    colour = painted and dual
    assign_tools = dual and not colour
    if edited and dual:
        volumes = data["plate_volumes"]
        if colour and isinstance(volumes, list) and any(
                isinstance(volume, dict) and volume.get("kind") == "modifier" for volume in volumes):
            raise ValueError(COLOUR_INFILL_UNQUALIFIED)
        raise ValueError("Cura modifier SliceJobs require a qualified single-tool profile.")
    if bed.get("tools", 1) != (2 if dual else 1) or assign_tools != ("tool_assignments" in data):
        raise ValueError("Give each model an explicit tool for a qualified dual-tool Cura Library slice.")
    standby = None
    if "tool_standby" in data:
        if not dual or expected_receipt is None or bed.get("tool_standby") is not True:
            raise ValueError("This selection does not qualify for signed Cura standby.")
        standby = preview_tool_standby(data["tool_standby"])
    tower = None
    if "prime_tower" in data:
        if not dual or bed.get("tower_width_mm") != CURA_TOWER_FOOTPRINT_MM:
            raise ValueError("The signed Cura profile does not qualify for a Library prime tower.")
        tower = preview_tower_position(data["prime_tower"])
    tools = _ordered_tool_assignments(rows, data["tool_assignments"], require_both=tower is not None, standby=standby is not None) if assign_tools else None
    # The same owner-scoped preparation used by the signed Workbench preview
    # rejects unsupported edits. Bind the exact prepared bytes so a changed
    # source between enqueue and execution cannot silently change the result.
    intent = _brush_intent(data["brush"], rows, colour=colour, seam_auto_supports=nozzle is not None) if painted else None
    manual_support_scope = (nozzle_manual_support_scope(
        controls, len(rows), mode=intent["mode"], automatic=intent["auto_supports"],
    ) if controls is not None and painted else None)
    if manual_support_scope == NOZZLE_MANUAL_RAFT_SCOPE and bed.get("object_walls") is not True:
        raise ValueError("This signed Cura plate has not qualified for native raft adhesion.")
    if colour:
        options = dict(selection, **({"prime_tower": tower} if tower is not None else {}))
        _check_cura_colour_brush_options(options, bed, intent["mode"], model_count=len(rows))
    object_controls = (bed.get("object_walls") is True and not dual and not painted and not edited
                       and not (nozzle or {}).get("plain_only"))
    process_settings = object_process_settings(rows, walls=object_controls, infill=object_controls and nozzle is not None,
                                               support=object_controls and nozzle is not None,
                                               fuzzy=object_controls and nozzle is not None,
                                               shells=object_controls and nozzle is not None)
    if (controls or {}).get("spiral_vase") and process_settings:
        raise ValueError("Cura Spiral vase cannot override explicit whole-object process choices.")
    if painted:
        models, brush = _prepared_brush(user, rows, bed, intent, colour=colour, _seam_auto_supports=nozzle is not None)
        if manual_support_scope is not None:
            from .slicer_cura_brush_sidecars import validate_manual_support_atlas
            validate_manual_support_atlas(models[0], *brush[:2])
    else:
        models = _prepared_models(user, rows, bed, queued=True, dual=dual, **process_settings)
    volumes, modifiers = _prepare_job_volumes(
        data["plate_volumes"], rows, bed, brush_mode=intent["mode"] if intent is not None else None,
        automatic=intent["auto_supports"] if intent is not None else False,
    ) if edited else (None, {})
    if painted and len(rows) > 1:
        if edited or (tower is not None and not colour):
            raise ValueError("Multi-model Cura painting does not qualify with other edits.")
        scope = _COLOUR_PAIR_JOB_SCOPE if colour else _MULTI_MODEL_BRUSH_JOB_SCOPE
    elif edited and painted:
        mode = intent["mode"]
        if set(modifiers) == {"cutters"} and mode == "seam" and bed.get("seam_cutters") is True:
            scope = _SEAM_CUTTER_SCOPE
        elif set(modifiers) == {"cutters"} and mode == "support":
            from .slicer_cura_negative import qualify_support_cutter
            support_mode = qualify_support_cutter(bed, models, brush, modifiers["cutters"])
            scope = _SUPPORT_CUTTER_JOB_SCOPES[support_mode][nozzle is not None]
        elif (set(modifiers) == {"cutters", "infill"} and mode == "seam"
              and bed.get("seam_cutters_infill") is True):
            scope = _SEAM_MIXED_SCOPE
        elif set(modifiers) == {"infill"} and infill_brush_qualified(bed, mode):
            scope = _BRUSH_INFILL_SCOPES[mode]
        else:
            raise ValueError("This Cura profile does not qualify the selected painting and modifier combination.")
    elif nozzle is not None:
        scope = (_NOZZLE_MANUAL_SUPPORT_JOB_SCOPES[manual_support_scope] if manual_support_scope is not None else
                 _NOZZLE_BRUSH_ADHESION_JOB_SCOPES[intent["mode"]] if model_adhesion is not None else
                 _NOZZLE_BRUSH_JOB_SCOPES[intent["mode"]] if painted else
                 _NOZZLE_CONTROLS_JOB_SCOPE if controls is not None else _NOZZLE_SCOPE)
    else:
        scope = _BRUSH_SCOPE if painted else _VOLUME_SCOPE if edited else _SCOPE
    asset = FileAsset.objects.filter(
        pk=rows[0]["asset_id"], owner=user, category="mesh", superseded_by__isnull=True,
    ).first()
    if not asset:
        raise ValueError("Select your own current saved STL.")
    return SliceJob.objects.create(
        owner=user, printer=printer, input_asset=asset, engine="cura",
        engine_version=selection["version"], printer_preset=selection["machine"],
        process_preset=selection["quality"][:200], filament_preset=selection["material"][:200],
        nozzle_mm=Decimal(str(nozzle["diameter_mm"])) if nozzle is not None else Decimal("0.40"), settings={
            "workflow": "interactive", "plate_objects": rows, "save_gcode_to_library": True,
            "plate_label": label,
            **({"plate_volumes": volumes} if edited else {}),
            "cura_offline": {"scope": scope,
                             "selection": selection, "receipt": receipt,
                             "prepared_sha256": _model_digests(models),
                             **process_settings,
                             **({"nozzle": nozzle} if nozzle is not None else {}),
                             **({"plate_controls": controls} if controls is not None else {}),
                             **({"model_adhesion": model_adhesion} if model_adhesion is not None else {}),
                             **({"volume_sha256": _volume_digest(modifiers)} if edited else {}),
                             **({"brush": intent, "brush_sha256": _brush_digest(brush, tower)} if painted else {}),
                             **({"tools": tools} if assign_tools else {}),
                             **({"tool_standby": standby} if standby is not None else {}),
                             **({"prime_tower": tower} if tower is not None else {})},
        },
    )


def save_cura_plate_batch(user, data):
    """Check every nonempty plate before writing any dispatchable work."""
    from .slicer_cura_runtime import admit_cura_job
    from .slicer_execution import (
        publish_queued_slice, restore_unpublished_slice_drafts, validate_queue_plate_geometry,
        validate_scheduling,
    )

    common_fields = {"engine", "printer_id", "cura_selection", "source_receipt"}
    plate_fields = {"plate_label", "plate_objects", "plate_volumes", "brush", "tool_assignments", "prime_tower",
                    "plate_controls", "model_adhesion", "tool_standby"}
    if (not isinstance(data, dict) or set(data) != common_fields | {"plates", "start"}
            or data["engine"] != "cura" or type(data["start"]) is not bool
            or not isinstance(data["plates"], list) or not 1 <= len(data["plates"]) <= 8
            or len(json.dumps(data, ensure_ascii=True)) > 128 * 1024):
        raise ValueError("Choose up to eight nonempty Cura plates with one signed recipe.")
    if not all(isinstance(plate, dict) and not set(plate) - plate_fields
               and {"plate_label", "plate_objects"} <= set(plate) for plate in data["plates"]):
        raise ValueError("Invalid Cura plate batch.")
    common = {key: data[key] for key in common_fields}
    jobs = []
    with transaction.atomic():
        for index, plate in enumerate(data["plates"], 1):
            try:
                job = create_cura_draft(user, {**common, **plate})
                validate_scheduling(job)
                validate_queue_plate_geometry(job)
            except ValueError as exc:
                raise ValueError(f"Cura plate {index}: {exc}") from None
            jobs.append(job)
        if data["start"]:
            # The common recipe/receipt lets one fence guard all queued rows.
            admit_cura_job(jobs[0])
            SliceJob.objects.filter(pk__in=[job.pk for job in jobs]).update(
                status="queued", progress=0, message="Queued for the isolated slicing worker.",
            )
    if not data["start"]:
        return jobs, 0

    for index, job in enumerate(jobs):
        try:
            publish_queued_slice(job, model_count=len(job.settings["plate_objects"]))
        except Exception:
            restore_unpublished_slice_drafts(jobs[index:])
            break
    else:
        index = len(jobs)
    # Includes completions from a fast worker and drafts retained after a
    # partial broker outage. Never report redispatch as safe on an uncertain response.
    for job in jobs:
        job.refresh_from_db()
    return jobs, index


def validate_cura_job(job):
    if (not cura_queue_available(job.owner, None)
            or not job.owner.is_active or not job.printer.is_active
            or job.printer.owner_id != job.owner_id or job.input_asset.owner_id != job.owner_id
            or job.input_asset.category != "mesh"
            or not FileAsset.objects.filter(pk=job.input_asset_id, superseded_by__isnull=True).exists()
            or job.output_asset_id):
        raise ValueError("Private Cura SliceJob approval or ownership has changed.")
    settings = job.settings or {}
    private = settings.get("cura_offline")
    rows = settings.get("plate_objects")
    base = {"workflow", "plate_objects", "save_gcode_to_library", "cura_offline"}
    identity = {"scope", "selection", "receipt", "prepared_sha256"}
    edited = "plate_volumes" in settings
    scope = private.get("scope") if isinstance(private, dict) else None
    manual_support = scope in _NOZZLE_MANUAL_SUPPORT_JOB_SCOPES.values()
    nozzle_controls = scope == _NOZZLE_CONTROLS_JOB_SCOPE
    nozzle_brush_adhesion = scope in _NOZZLE_BRUSH_ADHESION_JOB_SCOPES.values()
    nozzle_support_cutter = scope in _NOZZLE_SUPPORT_CUTTER_SCOPES
    nozzle_painted = manual_support or nozzle_support_cutter or nozzle_brush_adhesion or scope in _NOZZLE_BRUSH_JOB_SCOPES.values()
    nozzle_scope = scope == _NOZZLE_SCOPE or nozzle_controls or nozzle_painted
    painted = nozzle_painted or scope in (_BRUSH_SCOPE, *_MODEL_BRUSH_SCOPES, *_BRUSH_VOLUME_SCOPES)
    mixed = edited and painted
    model_brushes = painted and private["scope"] in _MODEL_BRUSH_SCOPES
    brush_fields = identity | {"brush", "brush_sha256"}
    valid_private = (((brush_fields if nozzle_painted else identity) | {"nozzle"}
                      | ({"plate_controls"} if nozzle_controls or manual_support else set())
                      | ({"model_adhesion"} if nozzle_brush_adhesion else set()),) if nozzle_scope and not edited else
                     (brush_fields | {"volume_sha256"} | ({"nozzle"} if nozzle_support_cutter else set()),) if mixed else
                     (brush_fields, brush_fields | {"prime_tower"}) if painted else
                     (identity | {"volume_sha256"},) if edited else
                     (identity, identity | {"tools"}, identity | {"tools", "prime_tower"}))
    object_keys = (private.keys() & {"object_walls", "object_infill", "object_support", "object_fuzzy", "object_shells"}) if isinstance(private, dict) else set()
    if object_keys and ((scope == _SCOPE and object_keys == {"object_walls"}) or scope == _NOZZLE_SCOPE):
        valid_private = (identity | object_keys | ({"nozzle"} if nozzle_scope else set()),)
    elif nozzle_controls and object_keys:
        valid_private = (identity | object_keys | {"nozzle", "plate_controls"},)
    has_standby = isinstance(private, dict) and "tool_standby" in private
    if has_standby and not edited and not nozzle_scope:
        valid_private = tuple(fields | {"tool_standby"} for fields in valid_private)
    _plate_label(settings.get("plate_label", "Plate 1"))
    if (set(settings) - {"plate_label"} != (base | {"plate_volumes"} if edited else base)
            or settings["workflow"] != "interactive" or settings["save_gcode_to_library"] is not True
            or not isinstance(private, dict) or set(private) not in valid_private
            or (private["scope"] not in _BRUSH_VOLUME_SCOPES if mixed
                else not model_brushes and private["scope"] != (
                    private["scope"] if nozzle_painted or nozzle_controls else _NOZZLE_SCOPE if nozzle_scope else
                    _BRUSH_SCOPE if painted else _VOLUME_SCOPE if edited else _SCOPE))
            or not isinstance(private["receipt"], str)
            or not SHA256.fullmatch(private["receipt"])
            or not isinstance(rows, list) or not 1 <= len(rows) <= 12
            or any(not isinstance(row, dict) for row in rows)
            or rows[0].get("asset_id") != str(job.input_asset_id)
            or not isinstance(private["prepared_sha256"], list) or len(private["prepared_sha256"]) != len(rows)
            or any(not isinstance(value, str) or not SHA256.fullmatch(value) for value in private["prepared_sha256"])):
        raise ValueError("Invalid saved Cura SliceJob.")
    selection = _load_selection(private["selection"])
    row_settings = object_process_settings(rows, walls="object_walls" in object_keys,
                                           infill="object_infill" in object_keys, support="object_support" in object_keys,
                                           fuzzy="object_fuzzy" in object_keys, shells="object_shells" in object_keys)
    bound_settings = {}
    for key, validate in (("object_walls", validate_object_walls), ("object_infill", validate_object_infill),
                          ("object_support", validate_object_support), ("object_fuzzy", validate_object_fuzzy), ("object_shells", validate_object_shells)):
        if key in object_keys:
            bound_settings[key] = validate(private[key], len(rows))
    if row_settings != bound_settings or (object_keys and ("material_2" in selection or edited)):
        raise ValueError("The saved Cura whole-object settings changed; create a new slice.")
    if ("variant_path" in selection) != nozzle_scope or (nozzle_scope and (len(rows) > MAX_CURA_NOZZLE_MODELS or edited != nozzle_support_cutter)):
        raise ValueError("Invalid saved Cura nozzle plate.")
    diameter = Decimal("0.40")
    if nozzle_scope:
        if nozzle_controls:
            validate_nozzle_plate_controls(private["plate_controls"], len(rows))
        if nozzle_painted:
            validate_nozzle_brush_intent(private["brush"], len(rows))
            if manual_support:
                wire_scope = nozzle_manual_support_scope(private["plate_controls"], len(rows),
                    mode=private["brush"]["mode"], automatic=private["brush"]["auto_supports"])
                if _NOZZLE_MANUAL_SUPPORT_JOB_SCOPES[wire_scope] != scope:
                    raise ValueError("The saved Cura manual support controls changed; create a new slice.")
            elif nozzle_brush_adhesion:
                validate_nozzle_brush_adhesion(private["model_adhesion"])
                if _NOZZLE_BRUSH_ADHESION_JOB_SCOPES[private["brush"]["mode"]] != scope:
                    raise ValueError("The signed Cura model adhesion scope does not match the brush.")
            elif not nozzle_support_cutter and _NOZZLE_BRUSH_JOB_SCOPES[private["brush"]["mode"]] != scope:
                raise ValueError("The saved Cura nozzle brush mode changed; create a new slice.")
        nozzle = preview_nozzle_provenance(selection, private["nozzle"])
        if nozzle.get("plain_only") and (nozzle_painted or nozzle_controls or object_keys):
            raise ValueError("The saved Cura nozzle does not qualify for advanced plate edits.")
        diameter = Decimal(str(nozzle["diameter_mm"]))
        if (job.process_preset != selection["quality"][:200]
                or job.filament_preset != selection["material"][:200]):
            raise ValueError("The saved Cura nozzle process or material changed; create a new slice.")
    if edited and (len(rows) != 1 or "material_2" in selection
                   or not isinstance(settings["plate_volumes"], list)
                   or not 1 <= len(settings["plate_volumes"]) <= MAX_CURA_CUTTERS + 1
                   or not isinstance(private["volume_sha256"], str)
                   or not SHA256.fullmatch(private["volume_sha256"])):
        raise ValueError("Invalid saved Cura modifier plate.")
    if painted:
        _brush_intent(private["brush"], rows, colour="material_2" in selection, seam_auto_supports=nozzle_painted)
        colour_pair = private["scope"] == _COLOUR_PAIR_JOB_SCOPE
        if ((len(rows) > 1) != model_brushes or (model_brushes and (
                edited or ("material_2" in selection) != colour_pair
                or ("prime_tower" in private and not colour_pair)))
                or (colour_pair and (len(rows) < 2 or private["brush"]["mode"] not in _COLOUR_BRUSH_MODES
                                     or selection["material"] != selection["material_2"]))
                or (private["scope"] == _TWO_MODEL_BRUSH_JOB_SCOPE and (
                    len(rows) != 2 or not all(row.get("paint_asset_id") for row in rows)))):
            raise ValueError("Invalid saved Cura multi-model painted plate.")
        if mixed:
            volumes = settings["plate_volumes"]
            mode = private["brush"]["mode"]
            if scope in _SUPPORT_CUTTER_SCOPES:
                valid = (mode == "support" and private["brush"]["auto_supports"] == (_SUPPORT_CUTTER_MODES[scope] != "support")
                         and len(volumes) == 1 and isinstance(volumes[0], dict)
                         and volumes[0].get("kind") == "negative" and volumes[0].get("shape") in CURA_BASE_CUTTER_SHAPES)
            elif private["scope"] in _SEAM_CUTTER_SCOPES:
                negative_count = sum(isinstance(v, dict) and v.get("kind") == "negative" for v in volumes)
                modifier_count = sum(isinstance(v, dict) and v.get("kind") == "modifier" for v in volumes)
                valid = (mode == "seam" and 1 <= negative_count <= MAX_CURA_CUTTERS
                         and modifier_count == int(private["scope"] == _SEAM_MIXED_SCOPE)
                         and len(volumes) == negative_count + modifier_count)
            else:
                valid = (_BRUSH_INFILL_SCOPES.get(mode) == private["scope"] and len(volumes) == 1
                         and isinstance(volumes[0], dict) and volumes[0].get("kind") == "modifier")
            if not valid:
                raise ValueError("Invalid saved Cura painting and modifier plate.")
        if (not isinstance(private["brush_sha256"], str) or not SHA256.fullmatch(private["brush_sha256"])
                or ("prime_tower" in private and "material_2" not in selection)):
            raise ValueError("Invalid saved Cura painted plate.")
    if ("material_2" in selection and not painted) != ("tools" in private):
        raise ValueError("Saved Cura tool assignments are missing or invalid.")
    if has_standby:
        if "material_2" not in selection:
            raise ValueError("Saved Cura standby requires two signed tools.")
        selection["tool_standby"] = preview_tool_standby(private["tool_standby"])
    if "tools" in private:
        selection["tools"] = dual_model_tools(private["tools"], model_count=len(rows),
                                              require_both="prime_tower" in private, standby=has_standby)
    if "prime_tower" in private:
        selection["prime_tower"] = preview_tower_position(private["prime_tower"])
    if (selection["version"] != job.engine_version or selection["machine"] != job.printer_preset
            or job.nozzle_mm != diameter):
        raise ValueError("Saved Cura job no longer matches its signed configuration.")
    return selection, private


def execute_cura_job(job):
    from .slicer_cura_preview_api import (
        CuraPlateRejected, _approved_nozzle, _approved_plate, _check_cura_colour_brush_options,
        _prepared_brush, _prepared_models, _preview_on_worker,
    )
    from .slicer_output import store_generated_gcode
    from .slicer_progress import IN_WORKER, VALIDATING, report_phase
    from .slicer_worker_client import SlicerWorkerError

    selection, private = validate_cura_job(job)
    receipt, bed = _approved_plate({key: selection[key] for key in ("version", "machine")})
    dual = "material_2" in selection
    if (receipt != private["receipt"] or bed.get("tools", 1) != (2 if dual else 1)
            or ("prime_tower" in selection and bed.get("tower_width_mm") != CURA_TOWER_FOOTPRINT_MM)
            or ("tool_standby" in selection and bed.get("tool_standby") is not True)):
        raise ValueError("The installed Cura qualification changed; create a new slice.")
    expected_nozzle = private.get("nozzle")
    if expected_nozzle is not None and _approved_nozzle(selection, receipt) != expected_nozzle:
        raise ValueError("The signed Cura nozzle recipe changed; create a new slice.")
    rows = job.settings["plate_objects"]
    modifiers = {"expected_nozzle": expected_nozzle} if expected_nozzle is not None else {}
    if "plate_controls" in private:
        modifiers["plate_controls"] = private["plate_controls"]
    if "model_adhesion" in private:
        modifiers["model_adhesion"] = private["model_adhesion"]
    mixed = private["scope"] in _BRUSH_VOLUME_SCOPES
    if mixed or private["scope"] in (*_NOZZLE_MANUAL_SUPPORT_JOB_SCOPES.values(), *_NOZZLE_BRUSH_ADHESION_JOB_SCOPES.values(), *_NOZZLE_BRUSH_JOB_SCOPES.values(),
                                    _BRUSH_SCOPE, *_MODEL_BRUSH_SCOPES):
        if private["scope"] in _SEAM_CUTTER_SCOPES:
            capability = "seam_cutters_infill" if private["scope"] == _SEAM_MIXED_SCOPE else "seam_cutters"
            if bed.get(capability) is not True:
                raise ValueError("This signed Cura runtime no longer qualifies for these seam painting modifiers.")
        elif mixed and private["scope"] not in _SUPPORT_CUTTER_SCOPES and not infill_brush_qualified(bed, private["brush"]["mode"]):
            raise ValueError("This signed Cura runtime no longer qualifies for painting with infill.")
        if dual:
            _check_cura_colour_brush_options(selection, bed, private["brush"]["mode"], model_count=len(rows))
        models, brush = _prepared_brush(job.owner, rows, bed, private["brush"], colour=dual,
                                        _seam_auto_supports="variant_path" in selection)
        if _brush_digest(brush, selection.get("prime_tower")) != private["brush_sha256"]:
            raise ValueError("Cura painting changed; create a new slice.")
        modifiers["brush"] = brush
    else:
        process_settings = {key: private[key] for key in ("object_walls", "object_infill", "object_support", "object_fuzzy", "object_shells") if key in private}
        models = _prepared_models(job.owner, rows, bed, queued=True, dual=dual, **process_settings)
        modifiers.update(process_settings)
    if _model_digests(models) != private["prepared_sha256"]:
        raise ValueError("A Cura source model changed; create a new slice.")
    if mixed or private["scope"] == _VOLUME_SCOPE:
        _, volumes = _prepare_job_volumes(
            job.settings["plate_volumes"], rows, bed, brush_mode=private["brush"]["mode"] if mixed else None,
            automatic=private["brush"]["auto_supports"] if mixed else False,
        )
        if _volume_digest(volumes) != private["volume_sha256"]:
            raise ValueError("A Cura modifier changed; create a new slice.")
        expected_roles = ({"cutters", "infill"} if private["scope"] == _SEAM_MIXED_SCOPE
                          else {"cutters"} if private["scope"] in (_SEAM_CUTTER_SCOPE, *_SUPPORT_CUTTER_SCOPES) else {"infill"})
        if mixed and set(volumes) != expected_roles:
            raise ValueError("The saved Cura painting and modifier roles no longer match.")
        if private["scope"] in _SUPPORT_CUTTER_SCOPES:
            from .slicer_cura_negative import qualify_support_cutter
            modifiers["support_cutter_mode"] = qualify_support_cutter(
                bed, models, modifiers["brush"], volumes["cutters"], expected_mode=_SUPPORT_CUTTER_MODES[private["scope"]],
            )
        modifiers.update(volumes)
    try:
        report_phase(job.pk, IN_WORKER)
        output = _preview_on_worker(selection, receipt, models, _return_gcode=True, **modifiers)
    except CuraPlateRejected as exc:
        # The preview bridge maps bounded worker reasons to fixed user-facing text.
        raise SlicerWorkerError(str(exc)) from exc
    report_phase(job.pk, VALIDATING)
    if dual:
        return store_generated_gcode(job.pk, output.raw, cura_material_estimates=output.material_estimates,
                                     cura_tool_standby=selection.get("tool_standby"), cura_visualisation={
            "bed_size_mm": bed["size_mm"], "tool_offsets": output.offsets,
        })
    return store_generated_gcode(job.pk, output.raw, cura_material_estimates=output.material_estimates,
                                 cura_machine_name=bed.get("machine_name"),
                                 cura_machine_manufacturer=bed.get("machine_manufacturer"),
                                 **({"cura_nozzle": expected_nozzle} if expected_nozzle is not None else {}),
                                 **({"cura_plate_controls": private["plate_controls"]} if "plate_controls" in private else {}),
                                 **({"cura_object_shells": private["object_shells"]} if "object_shells" in private else {}),
                                 **({"cura_object_fuzzy": private["object_fuzzy"]} if "object_fuzzy" in private else {}),
                                 **({"cura_object_support": private["object_support"]} if "object_support" in private else {}),
                                 **({"cura_object_infill": private["object_infill"]} if "object_infill" in private else {}),
                                 **({"cura_object_walls": private["object_walls"]} if "object_walls" in private else {}),
                                 **({"cura_model_adhesion": private["model_adhesion"]} if "model_adhesion" in private else {}))
