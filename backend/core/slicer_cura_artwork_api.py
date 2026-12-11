"""Authenticated, source-bound native Cura artwork for the shared plate UI.

The installer provides only digest-verified official release bytes. The backend
re-decodes and re-encodes them as a safe PNG; missing native textures return
a procedural-fallback signal rather than a broken image. No arbitrary URL.
"""
import base64
import hashlib
import re

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.views.decorators.http import require_GET

from .slicer_cura_artwork import normalize_official_cura_texture
from .slicer_cura_preview_contract import MAX_ARTWORK_SOURCE_BASE64
from .slicer_cura_definitions import CuraDefinitionError
from .slicer_engine_installer_client import installer_request, EngineInstallerUnavailable

_VERSION = re.compile(r"^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$")
_MACHINE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$")
_SHA = re.compile(r"^[a-f0-9]{64}$")
_ART = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_. +()\-]{0,119}$")


@login_required
@require_GET
def installed_cura_artwork(request):
    if (set(request.GET) != {"version", "machine"}
            or any(len(request.GET.getlist(key)) != 1 for key in ("version", "machine"))):
        return JsonResponse({"error": "Invalid Cura artwork selection."}, status=400)
    version = request.GET.get("version", "")
    machine = request.GET.get("machine", "")
    if not _VERSION.fullmatch(version) or not _MACHINE.fullmatch(machine):
        return JsonResponse({"error": "Invalid Cura artwork selection."}, status=400)
    try:
        result = installer_request("POST", "/cura-profiles", {
            "engine": "cura", "action": "artwork",
            "version": version, "machine_id": machine,
        })
        if (not isinstance(result, dict) or result.get("engine") != "cura"
                or result.get("version") != version
                or result.get("definition_id") != machine
                or result.get("status") != "preview_only"
                or result.get("candidate_only") is not True
                or not isinstance(result.get("source_receipt_sha256"), str)
                or not _SHA.fullmatch(result["source_receipt_sha256"])):
            raise CuraDefinitionError("Untrusted native Cura artwork response.")
        if result.get("fallback") is True:
            response = JsonResponse({
                "engine": "cura", "version": version,
                "definition_id": machine, "fallback": "procedural",
            }, status=404)
            # A fresh install may extend the set of indexed assets. Do not
            # retain an old fallback behind the immutable version URL.
            response["Cache-Control"] = "private, no-store"
            return response
        name = result.get("native_texture")
        digest = result.get("source_image_sha256")
        encoded = result.get("base64")
        if (result.get("fallback") is not False or not isinstance(name, str)
                or not _ART.fullmatch(name) or ".." in name
                or not name.lower().endswith((".png", ".jpg", ".jpeg"))
                or not isinstance(digest, str) or not _SHA.fullmatch(digest)
                or not isinstance(encoded, str) or not 0 < len(encoded) <= MAX_ARTWORK_SOURCE_BASE64):
            raise CuraDefinitionError("Invalid native Cura texture source.")
        raw = base64.b64decode(encoded, validate=True)
        if hashlib.sha256(raw).hexdigest() != digest:
            raise CuraDefinitionError("Native Cura artwork changed in transit.")
        normalized = normalize_official_cura_texture(
            {"platform_texture": name}, raw, digest,
        )
        if normalized is None:
            raise CuraDefinitionError("Cura artwork could not be normalized.")
        response = HttpResponse(normalized["png"], content_type="image/png")
        # A version can be removed or reinstalled with a different receipt.
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response
    except (EngineInstallerUnavailable, CuraDefinitionError, ValueError,
            TypeError, KeyError, OSError):
        return JsonResponse({
            "error": "Verified native Cura build-plate artwork is unavailable."
        }, status=503)
