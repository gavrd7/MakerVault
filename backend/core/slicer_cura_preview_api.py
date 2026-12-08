"""Staging-only Cura toolpath preview for an administrator's existing STL."""
import base64
import hashlib
import json
import os
import uuid

import requests
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from .models import FileAsset
from .slicer_cura_preview_contract import (
    MAX_GCODE_BYTES, MAX_MODEL_BYTES, MAX_RESPONSE_BYTES,
    PREVIEW_OPT_IN, PREVIEW_PATH, PREVIEW_SCOPE, SHA256, preview_selection,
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


def _preview_on_worker(selection, receipt, raw):
    # Require the exact paired worker image, the same configuration boundary
    # as native production jobs. The preview is not an active engine approval.
    image, digest = approved_worker_image()
    if (not isinstance(digest, str) or not digest.startswith("sha256:")
            or not SHA256.fullmatch(digest[7:])
            or not (image == digest or (image.endswith("@" + digest) and image.count("@") == 1))):
        raise ValueError("The Cura preview worker lacks an image approval.")
    url, token = worker_settings()
    payload = dict(selection, scope=PREVIEW_SCOPE, receipt=receipt,
                   model=base64.b64encode(raw).decode("ascii"))
    with _session() as session, session.post(
            url + PREVIEW_PATH, json=payload, headers={"Authorization": "Bearer " + token},
            timeout=(3, 85), allow_redirects=False, stream=True) as response:
        if response.status_code != 200:
            raise ValueError("The worker could not build this Cura preview.")
        result = bytearray()
        for chunk in response.iter_content(65536):
            if len(result) + len(chunk) > MAX_RESPONSE_BYTES:
                raise ValueError("Oversized Cura preview response.")
            result.extend(chunk)
    data = json.loads(result)
    if (not isinstance(data, dict) or data.get("scope") != PREVIEW_SCOPE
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
def cura_slice_preview(request):
    if not request.user.is_superuser:
        return JsonResponse({"error": "Administrator access required."}, status=403)
    if os.environ.get(PREVIEW_OPT_IN) != "1":
        return JsonResponse({"error": "Cura preview slicing is not enabled."}, status=404)
    try:
        if request.content_type != "application/json" or len(request.body) > 2048:
            raise ValueError("Invalid Cura preview input.")
        values = json.loads(request.body)
        if not isinstance(values, dict) or set(values) != {"asset_id", "version", "machine", "quality", "material"}:
            raise ValueError("Invalid Cura preview input.")
        asset_id = uuid.UUID(values["asset_id"])
        selection = preview_selection(*(values[key] for key in ("version", "machine", "quality", "material")))
    except (ValueError, TypeError, AttributeError, RecursionError):
        return JsonResponse({"error": "Select a saved STL and exact official Cura profiles."}, status=400)
    asset = FileAsset.objects.filter(
        pk=asset_id, owner=request.user, category="mesh", name__iendswith=".stl",
    ).first()
    if asset is None:
        return JsonResponse({"error": "The source STL is unavailable."}, status=404)
    try:
        receipt = _approved_receipt(selection["version"])
        raw = _read_owned_file(asset, request.user.id, MAX_MODEL_BYTES, "Cura preview STL")
        preview = _preview_on_worker(selection, receipt, raw)
    except (ValueError, OSError, requests.RequestException, KeyError, TypeError, RecursionError):
        return JsonResponse({"error": "Could not make the Cura preview. Check that this version is staged "
                                      "for preview slicing and the profiles match the printer."}, status=422)
    if not preview["segment_count"]:
        return JsonResponse({"error": "No printable paths were found in the Cura preview."}, status=422)
    # Only a read-only visualisation leaves the app. Do not create FileAsset,
    # SliceJob or Library records and do not return a printable G-code file.
    response = JsonResponse({"preview_only": True, "engine": "cura", "preview": preview})
    response["Cache-Control"] = "no-store"
    return response
