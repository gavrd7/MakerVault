"""Browser engine installation controller; never runs downloaded executables."""
import json
import os
import re
import uuid
from django.contrib.auth.decorators import login_required
from django.db import connection, transaction
from django.core.cache import cache
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from .models import SliceJob, SlicerEngineOperation, SlicerEngineAccessSettings, CuraRuntimeGate
from .slicer_engine_installer_client import installer_request, EngineInstallerUnavailable
from .slicer_engines import get_engine
from .slicer_official_release_resolver import resolve_official_release
from .slicer_official_profiles import OfficialProfileError


def _catalogue_available(engine, version):
    # Polling the modal must not repeatedly resolve failed upstream tags.
    if len(engine) > 48 or len(version) > 80:
        return False
    key = f"slicer-profile-admission-v1:{engine}:{version}"
    result = cache.get(key)
    if isinstance(result, bool):
        return result
    try:
        resolve_official_release(engine, version)
        result = True
    except OfficialProfileError:
        result = False
    cache.set(key, result, timeout=21600 if result else 900)
    return result

def _unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate engine request field.")
        result[key] = value
    return result


# Anycubic profiles come from the exact verified installed package, not a
# public Git tag. The authenticated installer catalogue is its install source.
_ANYCUBIC = "anycubicslicernext"
_ANYCUBIC_VERSION = re.compile(r"[0-9]+(?:\.[0-9]+){3}")
_RELEASE_DIGEST = re.compile(r"[a-f0-9]{64}")


def _anycubic_release_identity(version, digest):
    return (isinstance(version, str) and len(version) <= 80
            and _ANYCUBIC_VERSION.fullmatch(version) is not None
            and isinstance(digest, str) and _RELEASE_DIGEST.fullmatch(digest) is not None)


def _approved_anycubic_release(row):
    if (not isinstance(row, dict) or row.get("engine") != _ANYCUBIC
            or not _anycubic_release_identity(row.get("version"), row.get("bundle_sha256"))
            or row.get("architecture") != "linux/amd64"):
        return False
    return (row.get("source") == "official-anycubic-apt"
            or (row.get("source") == "community-anycubic-appimage"
                and row.get("distribution_reviewed") is True
                and row.get("runtime_approved") is False))


def _release_has_profile_source(row):
    if row.get("engine") == _ANYCUBIC:
        return _approved_anycubic_release(row)
    return _catalogue_available(row["engine"], row["version"])


ACTIVE = ("queued", "downloading", "verifying", "staged", "activating")


def _serialize(op):
    return {
        "id": str(op.pk), "engine": op.engine, "version": op.version,
        "action": op.action, "status": op.status,
        "progress": op.progress, "message": op.status_message,
        "created_at": op.created_at.isoformat(),
        "completed_at": op.completed_at.isoformat() if op.completed_at else None,
    }


def _sync_operations(rows):
    if not isinstance(rows, list) or len(rows) > 30:
        return
    permitted = set(ACTIVE) | {"completed", "failed", "cancelled"}
    for row in rows:
        if not isinstance(row, dict) or row.get("status") not in permitted:
            continue
        try:
            operation_id = uuid.UUID(str(row["id"]))
        except (TypeError, ValueError, KeyError):
            continue
        operation = SlicerEngineOperation.objects.filter(pk=operation_id).first()
        if not operation or operation.status in {"completed", "failed", "cancelled"}:
            continue
        if row.get("engine") != operation.engine or row.get("version") != operation.version:
            continue
        operation.status = row["status"]
        progress = row.get("progress")
        if type(progress) is int and operation.progress <= progress <= 100:
            operation.progress = progress
        operation.status_message = str(row.get("message") or "")[:200]
        if operation.status in {"completed", "failed", "cancelled"}:
            operation.completed_at = timezone.now()
        operation.save(update_fields=["status", "progress", "status_message",
                                     "completed_at", "updated_at"])


@transaction.non_atomic_requests
@login_required
@require_http_methods(["GET", "POST"])
def engine_operations(request):
    policy = SlicerEngineAccessSettings.current()
    can_manage = request.user.is_superuser or not policy.restrict_engine_management_to_admins
    if request.method == "POST" and not can_manage:
        return JsonResponse({"error": "Engine changes are restricted by this installation."},
                            status=403)
    enabled = bool(os.environ.get("MAKERVAULT_SLICER_INSTALLER_URL"))

    if request.method == "GET" and request.GET.get("catalogue") == "cura-preview":
        if not request.user.is_superuser:
            return JsonResponse({"error": "Administrator access required."}, status=403)
        try:
            if not enabled:
                raise EngineInstallerUnavailable("Installer not configured.")
            releases = installer_request("GET", "/cura-preview-releases")["versions"]
            if (not isinstance(releases, list) or len(releases) > 30
                    or any(not isinstance(value, str) or not re.fullmatch(
                        r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}", value
                    ) for value in releases)):
                raise ValueError("Invalid Cura preview versions.")
        except (EngineInstallerUnavailable, ValueError, KeyError, TypeError):
            return JsonResponse({"error": "Cura preview releases are unavailable."}, status=503)
        return JsonResponse({"versions": releases})

    if request.method == "GET":
        releases, connected, rollback_available = [], False, False
        installed = {}
        catalogue_status = "not_checked"
        github_retry_at = None
        github_token_configured = False
        github_token_environment = False
        cura_preview_available = False
        installer_cura_removal = False
        if enabled:
            try:
                report = installer_request("GET", "/status")
                _sync_operations(report.get("operations", []))
                rollback_available = report.get("rollback_available") is True
                github_token_configured = report.get("github_token_configured") is True
                github_token_environment = report.get("github_token_environment") is True
                installed = report.get("installed_versions", {})
                cura_preview_available = report.get("cura_preview_install_available") is True
                installer_cura_removal = report.get("cura_removal_enabled") is True
                connected = True
            except EngineInstallerUnavailable:
                pass
            if connected:
                try:
                    catalogue = installer_request("GET", "/catalog")
                    releases = catalogue.get("releases", [])
                    reset = catalogue.get("github_retry_at")
                    if type(reset) is int and 0 < reset < 4102444800:
                        github_retry_at = reset
                    reported_status = catalogue.get("status")
                    catalogue_status = (reported_status if reported_status in
                                        {"refreshing", "available", "empty", "unavailable"}
                                        else "available" if releases else "empty")
                except EngineInstallerUnavailable:
                    # GitHub may be offline without the local installer failing.
                    releases = []
                    catalogue_status = "unavailable"
        cura_versions, cura_selection = [], None
        if connected and request.user.is_superuser:
            try:
                from .slicer_cura_catalogue_api import _checked_versions
                inventory = installer_request("POST", "/cura-profiles", {
                    "engine": "cura", "action": "versions",
                })
                cura_versions = _checked_versions(inventory)
                qualified_receipts = {
                    row["version"]: row["source_receipt_sha256"]
                    for row in inventory["versions"] if row["status"] == "baseline_qualified"
                }
                selected = installer_request("POST", "/cura-profiles", {
                    "engine": "cura", "action": "preview-selection",
                })
                candidate = selected.get("selection")
                if (selected.get("engine") == "cura" and selected.get("status") == "preview_only"
                        and isinstance(candidate, dict) and candidate.get("candidate_only") is True
                        and isinstance(candidate.get("version"), str)
                        and candidate["version"] in qualified_receipts
                        and candidate.get("source_receipt_sha256") == qualified_receipts[candidate["version"]]):
                    cura_selection = candidate["version"]
            except (EngineInstallerUnavailable, ValueError, TypeError, KeyError, AttributeError):
                pass
        releases = [row for row in releases if isinstance(row, dict)
                    and isinstance(row.get("engine"), str)
                    and isinstance(row.get("version"), str)
                    and _release_has_profile_source(row)] if isinstance(releases, list) else []
        return JsonResponse({
            "approved_releases": releases,
            "installed_versions": installed if isinstance(installed, dict) else {},
            "can_manage": can_manage,
            "restrict_to_admins": policy.restrict_engine_management_to_admins,
            "operations": [_serialize(op) for op in
                           SlicerEngineOperation.objects.order_by("-created_at")[:30]],
            "host_updater_connected": connected,
            "installer_configured": enabled,
            "catalogue_status": catalogue_status,
            "github_retry_at": github_retry_at,
            "can_manage_github_token": request.user.is_superuser,
            "github_token_configured": github_token_configured if request.user.is_superuser else False,
            "github_token_environment": github_token_environment if request.user.is_superuser else False,
            "installation_available": bool(connected and releases),
            "cura_preview_install_available": request.user.is_superuser and cura_preview_available,
            "cura_preview_versions": cura_versions,
            "cura_preview_selected_version": cura_selection,
            "cura_removal_enabled": bool(request.user.is_superuser and connected and installer_cura_removal and connection.vendor == "postgresql" and os.environ.get("MAKERVAULT_CURA_REMOVAL_ENABLED") == "1"),
            "cura_pending_removals": list(CuraRuntimeGate.objects.filter(removal_token__isnull=False).values_list("version", flat=True)) if request.user.is_superuser else [],
            "cura_preview_can_select": request.user.is_superuser and connected,
            "cura_preview_slice_allowed": bool(request.user.is_superuser and
                os.environ.get("MAKERVAULT_CURA_PREVIEW_SLICING") == "1"),
            "rollback_available": bool(connected and rollback_available),
            "installation_note": "Downloads and integrity checks run automatically. New installations and updates require a matching reviewed profile source.",
        })

    if len(request.body) > 2048:
        return JsonResponse({"error": "Operation request is too large."}, status=413)
    try:
        data = json.loads(request.body, object_pairs_hook=_unique_json_object)
    except (ValueError, UnicodeError):
        return JsonResponse({"error": "Invalid engine request."}, status=400)
    if isinstance(data, dict) and set(data) == {"github_token"}:
        if not request.user.is_superuser:
            return JsonResponse({"error": "Administrator access required."}, status=403)
        value = data["github_token"]
        if not isinstance(value, str) or (value and not re.fullmatch(r"[A-Za-z0-9_]{20,255}", value)):
            return JsonResponse({"error": "Invalid GitHub token format."}, status=400)
        try:
            result = installer_request("POST", "/github-token", {"token": value})
        except EngineInstallerUnavailable:
            return JsonResponse({"error": "Could not change the installer token. Check environment configuration or try again."}, status=503)
        return JsonResponse({"github_token_configured": result.get("configured") is True})
    if not isinstance(data, dict) or set(data) != {
            "engine", "version", "action", "release_sha256"}:
        return JsonResponse({"error": "Invalid engine request."}, status=400)
    engine, version, action, digest = (
        data["engine"], data["version"], data["action"], data["release_sha256"])
    if any(not isinstance(x, str) for x in (engine, version, action, digest)):
        return JsonResponse({"error": "Invalid engine request."}, status=400)
    if engine == "cura" and action in {"remove", "reconcile"}:
        if not request.user.is_superuser:
            return JsonResponse({"error": "Administrator access required."}, status=403)
        if digest != "0" * 64 or not re.fullmatch(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}", version):
            return JsonResponse({"error": "Invalid Cura removal selection."}, status=400)
        if action == "remove" and os.environ.get("MAKERVAULT_CURA_REMOVAL_ENABLED") != "1":
            return JsonResponse({"error": "Cura removal is disabled."}, status=403)
        if action == "remove":
            try:
                if installer_request("GET", "/status").get("cura_removal_enabled") is not True:
                    return JsonResponse({"error": "Installer removal is disabled."}, status=403)
            except (EngineInstallerUnavailable, AttributeError, ValueError):
                return JsonResponse({"error": "Installer removal capability unavailable."}, status=503)
        from .slicer_cura_removal import remove_version, reconcile_version
        from .slicer_cura_runtime import CuraRuntimeConflict
        try:
            result = (remove_version if action == "remove" else reconcile_version)(version)
        except CuraRuntimeConflict as exc:
            return JsonResponse({"error": str(exc)}, status=409)
        except (EngineInstallerUnavailable, ValueError, OSError):
            return JsonResponse({"error": "Removal outcome unavailable. Check pending removal status before retrying."}, status=503)
        return JsonResponse({"version": version, "status": result["status"] if result else "none"})
    if action not in {"install", "update", "rollback", "activate", "uninstall"}:
        return JsonResponse({"error": "Unsupported engine operation."}, status=400)
    cura_preview = engine == "cura"
    if cura_preview:
        if not request.user.is_superuser:
            return JsonResponse({"error": "Administrator access required."}, status=403)
        if (action not in {"install", "update", "activate", "rollback"} or digest != "0" * 64
                or not re.fullmatch(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}", version)):
            return JsonResponse({"error": "Only exact official Cura preview downloads and version selection are available."}, status=400)
    if action == "activate" and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,79}", version):
        return JsonResponse({"error": "Invalid installed-engine version."}, status=400)
    try:
        get_engine(engine)
    except ValueError:
        return JsonResponse({"error": "Unsupported slicing engine."}, status=400)
    if not enabled:
        return JsonResponse({"error": "Engine installer is not configured."}, status=503)
    if not cura_preview and action in {"install", "update"}:
        if engine == _ANYCUBIC:
            if not _anycubic_release_identity(version, digest):
                return JsonResponse({"error": "Invalid Anycubic release selection."}, status=400)
            try:
                catalogue = installer_request("GET", "/catalog")
                candidates = catalogue.get("releases") if isinstance(catalogue, dict) else None
            except EngineInstallerUnavailable:
                candidates = None
            if not isinstance(candidates, list):
                return JsonResponse({"error": "The installer release catalogue is unavailable."}, status=503)
            if not any(_approved_anycubic_release(row) and row["version"] == version
                       and row["bundle_sha256"] == digest for row in candidates):
                return JsonResponse({"error": "This Anycubic release is no longer in the installer catalogue. Refresh and choose an approved release."}, status=409)
        elif not _catalogue_available(engine, version):
            return JsonResponse({"error": "This engine release has no matching reviewed official profile catalogue yet."}, status=409)
    if SliceJob.objects.filter(status__in=("queued", "running")).exists():
        return JsonResponse({"error": "Please finish active slicing jobs first."}, status=409)

    # The installer independently resolves the selected official release and
    # verifies its published checksum. No browser-supplied download URL.
    with transaction.atomic():
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", [276381104])
        if SlicerEngineOperation.objects.filter(status__in=ACTIVE).exists():
            return JsonResponse({"error": "An engine update is already in progress."},
                                status=409)
        try:
            if cura_preview and action in {"activate", "rollback"}:
                response = installer_request("POST", "/cura-preview-select", {"version": version})
                selection = response["selection"]
                if (response.get("engine") != "cura" or response.get("status") != "preview_only"
                        or not isinstance(selection, dict)
                        or selection.get("version") != version
                        or selection.get("candidate_only") is not True
                        or not isinstance(selection.get("source_receipt_sha256"), str)
                        or not re.fullmatch(r"[a-f0-9]{64}", selection["source_receipt_sha256"])):
                    raise ValueError("Unexpected Cura preview selection.")
                return JsonResponse({"engine": "cura", "status": "preview_only",
                                     "selection": selection})
            if cura_preview:
                response = installer_request("POST", "/cura-preview-install", {"version": version})
            elif action == "rollback":
                if engine != "crealityprint" or version != "previous" or digest != "0" * 64:
                    return JsonResponse({"error": "Invalid rollback request."}, status=400)
                response = installer_request("POST", "/rollback")
            elif action in {"activate", "uninstall"}:
                if (digest != "0" * 64
                        or (action == "uninstall" and version != "all")):
                    return JsonResponse({"error": "Invalid installed-engine operation."}, status=400)
                response = installer_request("POST", "/" + action, {
                    "engine": engine, "version": version,
                })
            else:
                response = installer_request("POST", "/install", {
                    "engine": engine, "version": version, "bundle_sha256": digest,
                })
            submitted = response["operation"]
            identity = uuid.UUID(submitted["id"])
            if (submitted["engine"] != engine or submitted["version"] != version
                    or submitted["status"] not in ACTIVE):
                raise ValueError("Unexpected installer response.")
        except (EngineInstallerUnavailable, ValueError, KeyError, TypeError):
            return JsonResponse({
                "error": "Installer could not start this version. Check the official release or installer status."
            }, status=503)
        record = SlicerEngineOperation.objects.create(
            id=identity, requested_by=request.user, engine=engine,
            version=version, action=action, release_sha256=digest,
            status="queued", status_message=("Preparing signed Cura preview" if cura_preview
                  else "Preparing official engine download"
                  if action in {"install", "update"} else "Preparing installed engine change"),
        )
    return JsonResponse({"operation": _serialize(record)}, status=202)
