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

from .slicer_cura_preview_contract import cura_removal_enabled, cura_workbench_enabled
from .models import SliceJob, SlicerEngineOperation, SlicerEngineAccessSettings, CuraRuntimeGate
from .slicer_engine_installer_client import installer_request, EngineInstallerUnavailable
from .slicer_engines import get_engine
from .slicer_official_release_resolver import resolve_official_release
from .slicer_official_profiles import OfficialProfileError
from .slicer_prusa3_release_policy import (approved_prusa3_release, approved_url as prusa3_approved_url,
                                          is_prusa3_version, VERSION as PRUSA3_VERSION, approved_archive_identity)


def _catalogue_available(engine, version):
    # Polling the modal must not repeatedly resolve failed upstream tags.
    if len(engine) > 48 or len(version) > 80:
        return False
    key = f"slicer-profile-admission-v2:{engine}:{version}"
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
    if is_prusa3_version(row.get("engine"),row.get("version")):
        return approved_prusa3_release(row)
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
    reports = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("status") not in permitted:
            continue
        try:
            reports[uuid.UUID(str(row["id"]))] = row
        except (TypeError, ValueError, KeyError):
            continue
    # One lookup per poll, no writes unless the progress actually changed.
    for operation in SlicerEngineOperation.objects.filter(pk__in=reports, status__in=ACTIVE):
        row = reports[operation.pk]
        if row.get("engine") != operation.engine or row.get("version") != operation.version:
            continue
        status = row["status"]
        if status in ACTIVE and ACTIVE.index(status) < ACTIVE.index(operation.status):
            continue
        progress = row.get("progress")
        if type(progress) is not int or not operation.progress <= progress <= 100:
            progress = operation.progress
        message = str(row.get("message") or "")[:200]
        if (status, progress, message) == (operation.status, operation.progress, operation.status_message):
            continue
        now = timezone.now()
        # Don't overwrite a newer observation from a concurrent poll.
        SlicerEngineOperation.objects.filter(pk=operation.pk, status=operation.status,
            progress=operation.progress, updated_at=operation.updated_at).update(
                status=status, progress=progress, status_message=message,
                completed_at=now if status not in ACTIVE else None, updated_at=now)


def _engine_release_catalogue(enabled, *, refresh=False):
    releases, catalogue_status, github_retry_at = [], "not_checked", None
    if enabled:
        try:
            catalogue = installer_request("GET", "/catalog?refresh=1" if refresh else "/catalog")
            releases = catalogue.get("releases", [])
            reset = catalogue.get("github_retry_at")
            if type(reset) is int and 0 < reset < 4102444800:
                github_retry_at = reset
            reported_status = catalogue.get("status")
            catalogue_status = (reported_status if reported_status in
                                {"refreshing", "available", "empty", "unavailable"}
                                else "available" if releases else "empty")
        except EngineInstallerUnavailable:
            catalogue_status = "unavailable"
    releases = [row for row in releases if isinstance(row, dict)
                and isinstance(row.get("engine"), str)
                and isinstance(row.get("version"), str)
                and _release_has_profile_source(row)] if isinstance(releases, list) else []
    return {
        "approved_releases": releases,
        "catalogue_status": catalogue_status,
        "github_retry_at": github_retry_at,
        "installation_available": bool(releases),
    }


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
        if not can_manage:
            return JsonResponse({"error": "Engine changes are restricted by this installation."}, status=403)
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
        view = request.GET.get("view")
        if view == "releases":
            return JsonResponse(_engine_release_catalogue(enabled, refresh=request.GET.get("refresh") == "1"))
        connected, rollback_available = False, False
        installed = {}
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
        cura_versions, cura_selection = [], None
        if connected and can_manage:
            try:
                from .slicer_cura_catalogue_api import cura_runtime_inventory
                cura_versions, cura_selection = cura_runtime_inventory(installer_request)
            except (EngineInstallerUnavailable, ValueError, TypeError, KeyError, AttributeError):
                pass
        return JsonResponse({
            # Preserve the combined response for existing clients. Engine Manager
            # polls the small status view independently of release discovery.
            **(_engine_release_catalogue(connected) if view != "status" else {}),
            "installed_versions": installed if isinstance(installed, dict) else {},
            "can_manage": can_manage,
            "restrict_to_admins": policy.restrict_engine_management_to_admins,
            "operations": [_serialize(op) for op in
                           SlicerEngineOperation.objects.order_by("-created_at")[:30]],
            "host_updater_connected": connected,
            "installer_configured": enabled,
            "can_manage_github_token": request.user.is_superuser,
            "github_token_configured": github_token_configured if request.user.is_superuser else False,
            "github_token_environment": github_token_environment if request.user.is_superuser else False,
            "cura_preview_install_available": can_manage and cura_preview_available,
            "cura_preview_versions": cura_versions,
            "cura_preview_selected_version": cura_selection,
            "cura_removal_enabled": bool(can_manage and connected and installer_cura_removal and connection.vendor == "postgresql" and cura_removal_enabled()),
            "cura_pending_removals": list(CuraRuntimeGate.objects.filter(removal_token__isnull=False).values_list("version", flat=True)) if can_manage else [],
            "cura_preview_can_select": can_manage and connected,
            "cura_preview_slice_allowed": bool(request.user.is_superuser and
                cura_workbench_enabled()),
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
        if digest != "0" * 64 or not re.fullmatch(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}", version):
            return JsonResponse({"error": "Invalid Cura removal selection."}, status=400)
        if action == "remove" and not cura_removal_enabled():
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
    if is_prusa3_version(engine,version) and action in {"install","update","activate"}:
        if version != PRUSA3_VERSION or prusa3_approved_url() is None:
            return JsonResponse({"error":"This Prusa 3 pre-release is not yet approved for installation."},status=409)
        if action in {"install","update"}:
            identity = approved_archive_identity()
            if identity is None or digest != identity[0]:
                return JsonResponse({"error":"Invalid reviewed Prusa 3 release selection."},status=400)
            try:
                catalogue=installer_request("GET","/catalog")
                candidates=catalogue.get("releases") if isinstance(catalogue,dict) else None
            except EngineInstallerUnavailable:
                candidates=None
            if not isinstance(candidates,list):
                return JsonResponse({"error":"The installer release catalogue is unavailable."},status=503)
            if not any(approved_prusa3_release(row) for row in candidates):
                return JsonResponse({"error":"The exact reviewed Prusa 3 package is no longer available. Refresh the catalogue."},status=409)
    elif not cura_preview and action in {"install", "update"}:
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
