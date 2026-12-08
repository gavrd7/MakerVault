"""Staging-only Cura toolpath preview for an administrator's existing STL."""
import base64
import hashlib
import json
import os
import math
import uuid

import requests
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from .models import FileAsset
from .slicer_cura_preview_contract import (
    MAX_GCODE_BYTES, MAX_MODEL_BYTES, MAX_PLATE_MODELS, MAX_RESPONSE_BYTES,
    PLACED_SCOPE, PREVIEW_OPT_IN, PREVIEW_PATH, PREVIEW_SCOPE, SHA256,
    preview_machine, preview_selection,
)
from .slicer_engine_installer_client import installer_request
from .slicer_execution import _read_owned_file, approved_worker_image
from .slicer_preview import generated_preview
from .slicer_worker_client import _session, worker_settings


def _approved_receipt(version):
    report = installer_request("POST", "/cura-profiles", {"action": "versions", "engine": "cura"})
    if (report.get("engine") != "cura" or report.get("status") != "preview_only"
            or not isinstance(report.get("versions"), list) or len(report["versions"]) > 100):
        raise ValueError("Invalid Cura preview version inventory.")
    matches = [row for row in report["versions"]
               if isinstance(row, dict) and row.get("version") == version]
    if (len(matches) != 1 or matches[0].get("candidate_only") is not True
            or matches[0].get("status") != "baseline_qualified"
            or not isinstance(matches[0].get("source_receipt_sha256"), str)
            or not SHA256.fullmatch(matches[0]["source_receipt_sha256"])):
        raise ValueError("Cura preview version is not qualified.")
    return matches[0]["source_receipt_sha256"]


def _approved_plate(identity):
    report = installer_request("POST", "/cura-profiles", {"action": "placement", "engine": "cura", **identity})
    receipt = report.get("source_receipt_sha256")
    bed = report.get("bed")
    if (report.get("engine") != "cura" or report.get("status") != "preview_only"
            or any(report.get(key) != value for key, value in identity.items())
            or not isinstance(receipt, str) or not SHA256.fullmatch(receipt)
            or not isinstance(bed, dict) or set(bed) != {"size_mm", "height_mm", "center_origin"}
            or not isinstance(bed["size_mm"], list) or len(bed["size_mm"]) != 2
            or type(bed["center_origin"]) is not bool
            or any(type(dim) not in (int, float) or not math.isfinite(dim) or not 1 <= dim <= 1000
                   for dim in (*bed["size_mm"], bed["height_mm"]))):
        raise ValueError("Invalid signed Cura build plate.")
    return receipt, bed


def _prepared_models(user, items, bed):
    from .slicer_api import _draft_plate_settings, _uuid
    from .slicer_mesh import inspect_stl
    from .slicer_placed_stl import build_placed_stl
    from .slicer_plate_validation import validate_plate_collisions

    # Reject external brush references before draft normalisation opens them.
    # A plain plate must not silently discard anything that affects slicing.
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_PLATE_MODELS:
        raise ValueError("Cura preview supports 1–12 STL models on the active plate.")
    slots = set()
    for row in items:
        if (not isinstance(row, dict) or any(row.get(key) for key in (
            "paint_asset_id", "modifier_volumes", "process_overrides", "z_mm",
        ))):
            raise ValueError("Cura preview cannot slice painting, modifiers, object settings, or elevated models.")
        for key in ("colour_paint", "support_paint", "seam_paint",
                    "fuzzy_skin_paint", "variable_layer_profile"):
            annotation = row.get(key)
            if annotation and (not isinstance(annotation, dict) or any(
                    annotation.get(name) for name in ("regions", "faces", "bands"))):
                raise ValueError("Cura preview cannot slice painted or variable-layer models.")
        slot = row.get("material_slot")
        if slot is not None:
            if not isinstance(slot, dict) or not isinstance(slot.get("slot_id"), str):
                raise ValueError("Invalid Cura preview material assignment.")
            slots.add(slot["slot_id"])
    if len(slots) > 1:
        raise ValueError("Cura preview supports only one material across the plate.")

    ids = [_uuid(row.get("asset_id")) for row in items]
    assets = {asset.pk: asset for asset in FileAsset.objects.filter(
        pk__in=ids, owner=user, category="mesh", name__iendswith=".stl")}
    if len(assets) != len(set(ids)):
        raise ValueError("All models must be your own saved STL files.")
    checked = _draft_plate_settings(user, assets[ids[0]], {"plate_objects": items})["plate_objects"]
    originals, sources, source_remaining, triangles = {}, [], MAX_MODEL_BYTES, 0
    for row, asset_id in zip(checked, ids):
        if asset_id not in originals:
            asset = assets[asset_id]
            if not asset.file or not 0 < asset.file.size <= source_remaining:
                raise ValueError("The Cura preview plate exceeds its 8 MiB source limit.")
            raw = _read_owned_file(asset, user.id, source_remaining, "Cura preview STL")
            source_remaining -= len(raw)
            originals[asset_id] = (raw, inspect_stl(raw)["triangles"])
        raw, count = originals[asset_id]
        triangles += count
        if triangles > 100_000:
            raise ValueError("The Cura preview plate exceeds 100,000 triangles.")
        sources.append((row, raw))
    validate_plate_collisions(sources)
    width, depth = bed["size_mm"]
    return tuple(build_placed_stl([source], bed_width=width, bed_depth=depth) for source in sources)


class CuraPlateRejected(ValueError):
    pass


def _preview_on_worker(selection, receipt, raw):
    # Require the exact paired worker image, the same configuration boundary
    # as native production jobs. The preview is not an active engine approval.
    image, digest = approved_worker_image()
    if (not isinstance(digest, str) or not digest.startswith("sha256:")
            or not SHA256.fullmatch(digest[7:])
            or not (image == digest or (image.endswith("@" + digest) and image.count("@") == 1))):
        raise ValueError("The Cura preview worker lacks an image approval.")
    url, token = worker_settings()
    placed = isinstance(raw, tuple)
    scope = PLACED_SCOPE if placed else PREVIEW_SCOPE
    if placed and (not 1 <= len(raw) <= MAX_PLATE_MODELS or sum(map(len, raw)) > MAX_MODEL_BYTES):
        raise ValueError("The prepared Cura preview exceeds its geometry budget.")
    files = ({"models": [base64.b64encode(item).decode("ascii") for item in raw]}
             if placed else {"model": base64.b64encode(raw).decode("ascii")})
    payload = dict(selection, scope=scope, receipt=receipt, **files)
    with _session() as session, session.post(
            url + PREVIEW_PATH, json=payload, headers={"Authorization": "Bearer " + token},
            timeout=(3, 85), allow_redirects=False, stream=True) as response:
        if response.status_code not in (200, 422):
            raise ValueError("The worker could not build this Cura preview.")
        response_limit = MAX_RESPONSE_BYTES if response.status_code == 200 else 4096
        result = bytearray()
        for chunk in response.iter_content(65536):
            if len(result) + len(chunk) > response_limit:
                raise ValueError("Oversized Cura preview response.")
            result.extend(chunk)
    data = json.loads(result)
    if response.status_code == 422:
        if placed and isinstance(data, dict) and data.get("reason") == "cura-plate-placement":
            raise CuraPlateRejected("Move the models within Cura’s signed build volume and away from excluded bed edges.")
        raise ValueError("The worker could not build this Cura preview.")
    if (not isinstance(data, dict) or data.get("scope") != scope
            or data.get("preview_only") is not True or data.get("engine") != "cura"
            or data.get("receipt") != receipt
            or any(data.get(key) != value for key, value in selection.items())
            or not isinstance(data.get("gcode"), str)
            or len(data["gcode"]) > 4 * ((MAX_GCODE_BYTES + 2) // 3)):
        raise ValueError("Invalid Cura preview result.")
    gcode = base64.b64decode(data["gcode"], validate=True)
    if (not 0 < len(gcode) <= MAX_GCODE_BYTES or b"\0" in gcode
            or hashlib.sha256(gcode).hexdigest() != data.get("gcode_sha256")):
        raise ValueError("Cura preview output integrity check failed.")
    return generated_preview(gcode.decode("utf-8", errors="strict"))


@login_required
@require_POST
def cura_preview_placement(request):
    if not request.user.is_superuser:
        return JsonResponse({"error": "Administrator access required."}, status=403)
    if os.environ.get(PREVIEW_OPT_IN) != "1":
        return JsonResponse({"error": "Cura preview slicing is not enabled."}, status=404)
    try:
        if request.content_type != "application/json" or len(request.body) > 2048:
            raise ValueError("Invalid Cura preview printer selection.")
        values = json.loads(request.body)
        if not isinstance(values, dict) or set(values) != {"version", "machine"}:
            raise ValueError("Invalid Cura preview printer selection.")
        identity = preview_machine(values["version"], values["machine"])
        _, bed = _approved_plate(identity)
    except (ValueError, OSError, TypeError, RecursionError):
        return JsonResponse({"error": "This signed Cura printer is not ready for rectangular, single-extruder plate preview."}, status=422)
    response = JsonResponse({"preview_only": True, "engine": "cura", **identity, "bed": bed})
    response["Cache-Control"] = "no-store"
    return response


@login_required
@require_POST
def cura_slice_preview(request):
    if not request.user.is_superuser:
        return JsonResponse({"error": "Administrator access required."}, status=403)
    if os.environ.get(PREVIEW_OPT_IN) != "1":
        return JsonResponse({"error": "Cura preview slicing is not enabled."}, status=404)
    try:
        if request.content_type != "application/json" or len(request.body) > 16 * 1024:
            raise ValueError("Invalid Cura preview input.")
        values = json.loads(request.body)
        fields = {"version", "machine", "quality", "material"}
        if not isinstance(values, dict) or set(values) not in (fields | {"asset_id"}, fields | {"plate_objects"}):
            raise ValueError("Invalid Cura preview input.")
        asset_id = uuid.UUID(values["asset_id"]) if "asset_id" in values else None
        selection = preview_selection(*(values[key] for key in ("version", "machine", "quality", "material")))
    except (ValueError, TypeError, AttributeError, RecursionError):
        return JsonResponse({"error": "Select a saved STL and exact official Cura profiles."}, status=400)
    bed = None
    try:
        if asset_id is None:
            receipt, bed = _approved_plate({key: selection[key] for key in ("version", "machine")})
            try:
                raw = _prepared_models(request.user, values["plate_objects"], bed)
            except ValueError as exc:
                return JsonResponse({"error": str(exc)}, status=422)
        else:
            asset = FileAsset.objects.filter(
                pk=asset_id, owner=request.user, category="mesh", name__iendswith=".stl",
            ).first()
            if asset is None:
                return JsonResponse({"error": "The source STL is unavailable."}, status=404)
            receipt = _approved_receipt(selection["version"])
            raw = _read_owned_file(asset, request.user.id, MAX_MODEL_BYTES, "Cura preview STL")
        preview = _preview_on_worker(selection, receipt, raw)
    except CuraPlateRejected as exc:
        return JsonResponse({"error": str(exc)}, status=422)
    except (ValueError, OSError, requests.RequestException, KeyError, TypeError, RecursionError):
        return JsonResponse({"error": "Could not make the Cura preview. Check that this version is staged "
                                      "for preview slicing and the profiles match the printer."}, status=422)
    if not preview["segment_count"]:
        return JsonResponse({"error": "No printable paths were found in the Cura preview."}, status=422)
    # Only a read-only visualisation leaves the app. Do not create FileAsset,
    # SliceJob or Library records and do not return a printable G-code file.
    response = JsonResponse({"preview_only": True, "engine": "cura", "preview": preview,
                             **({"bed": bed} if bed is not None else {})})
    response["Cache-Control"] = "no-store"
    return response
