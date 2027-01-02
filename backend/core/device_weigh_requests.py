"""Owner-initiated weighing over existing session and paired-device authentication."""
import json
from datetime import timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.db.models import F
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from . import device_measurements as measurements
from .device_api_views import MAX_JSON_BYTES, require_device_scope
from .device_pairing import secure
from .models import ConnectedDevice, DeviceWeighRequest, Spool, UserApiKey

CAPABILITY = "weigh_requests"
REQUEST_TTL = timedelta(minutes=10)
ONLINE_WINDOW = timedelta(minutes=3)
ACTIVE = ("pending", "accepted", "ready")


def _json(data, status=200):
    response = JsonResponse(data, status=status)
    response["Cache-Control"] = "no-store"
    return response


def _error(code, message, status=400):
    return _json({"code": code, "error": message}, status=status)


def _body(request):
    if len(request.body) > MAX_JSON_BYTES:
        raise OverflowError
    value = json.loads(request.body)
    if not isinstance(value, dict):
        raise ValueError
    return value


def _permissions(owner):
    return owner.is_active and owner.has_perms(("core.view_spool", "core.change_spool"))


def _usable(device, key):
    return bool(device and key and device.owner_id == key.owner_id and device.api_key_id == key.pk
                and device.device_type == "filament_scale" and not device.revoked_at and key.is_active()
                and "spools:weight" in key.scopes)


def _online(device, now):
    return bool(device and device.last_seen_at and device.last_seen_at > now - ONLINE_WINDOW)


def _status(item, now, *, online=True):
    if item.state not in ACTIVE:
        return item.state
    if item.expires_at <= now:
        return "expired"
    if not _usable(item.device, item.credential):
        return "unavailable"
    if item.state == "ready" and item.preview_expires_at and item.preview_expires_at > now:
        return "ready"
    if online and not _online(item.device, now):
        return "unavailable"
    return "accepted" if item.state == "ready" else item.state


def _public(data):
    return {k: v for k, v in data.items() if k != "request_id"}


def _present(item, status, *, include_spool=False):
    data = {
        "id": str(item.request_id), "status": status,
        "device_id": str(item.device_id) if item.device_id else None,
        "spool_id": str(item.spool_id), "expires_at": item.expires_at.isoformat(),
        "preview": _public(item.preview) if status == "ready" else None,
        "preview_id": str(item.preview_id) if status in ("ready", "confirmed") else None,
    }
    if status == "ready":
        data["preview_expires_at"] = item.preview_expires_at.isoformat()
    if status == "confirmed":
        data["measurement"] = _public(item.result)
    if status == "unavailable":
        data["error"] = "The assigned weigh station is unavailable."
    if status == "expired":
        data["error"] = "The weighing request expired. Start a new request."
    if include_spool and status in ACTIVE:
        data["spool"] = measurements.spool_summary(item.owner, item.spool)
    return data


def _reply(item, now, *, include_spool=False, http_status=200, online=True):
    return _json({"request": _present(item, _status(item, now, online=online),
                                     include_spool=include_spool)}, status=http_status)


def _clear(item):
    item.sample = {}
    item.preview = {}
    item.receipt = ""
    item.preview_expires_at = None
    item.save(update_fields=("state", "sample", "preview", "receipt", "preview_expires_at",
                             "preview_id", "result", "updated_at"))


def _reading(item, sample, receipt=None):
    body = {**sample, "request_id": str(item.measurement_request_id), "target_type": "spool",
            "target_id": str(item.spool_id), "update_inventory": True}
    if receipt is not None:
        body["preview_receipt"] = receipt
    return measurements._parse(SimpleNamespace(body=json.dumps(body).encode("utf-8")))


def _find(owner, request_id):
    return DeviceWeighRequest.objects.filter(owner=owner, request_id=request_id,
                                             spool__owner=owner)


def _not_found():
    return _error("request_not_found", "Weighing request not found.", 404)


@login_required
@require_http_methods(["POST"])
def browser_begin(request):
    if not secure(request):
        return _error("https_required", "HTTPS required.", 403)
    if not _permissions(request.user):
        return _error("insufficient_permission", "Spool view and edit permissions are required.", 403)
    try:
        data = _body(request)
        if set(data) != {"device_id", "spool_id", "request_id"}:
            raise ValueError
        device_id, spool_id, request_id = (UUID(data[field]) for field in ("device_id", "spool_id", "request_id"))
    except OverflowError:
        return _error("payload_too_large", "Request is too large.", 413)
    except (AttributeError, TypeError, ValueError):
        return _error("invalid_request", "Provide valid station, spool and request IDs.")

    def existing_reply(item):
        if item.device_id != device_id or item.spool_id != spool_id:
            return _error("request_conflict", "This request ID was already used.", 409)
        return _reply(item, timezone.now())

    with transaction.atomic():
        prior = _find(request.user, request_id).first()
        if prior:
            return existing_reply(prior)
        device = ConnectedDevice.objects.select_for_update().filter(pk=device_id, owner=request.user).first()
        if device is None:
            return _error("station_not_found", "Weigh station not found.", 404)
        key = UserApiKey.objects.select_for_update().filter(pk=device.api_key_id, owner=request.user).first()
        now = timezone.now()
        if not _usable(device, key) or CAPABILITY not in device.capabilities:
            return _error("station_unsupported", "The selected station does not support app weighing.", 409)
        if not _online(device, now):
            return _error("station_offline", "The selected station is offline.", 409)
        # A retry may have waited behind the same station lock.
        prior = _find(request.user, request_id).first()
        if prior:
            return existing_reply(prior)
        spool = Spool.objects.select_for_update(of=("self",)).filter(pk=spool_id, owner=request.user).first()
        if spool is None:
            return _error("spool_not_found", "Spool not found.", 404)
        active = DeviceWeighRequest.objects.filter(owner=request.user, state__in=ACTIVE, expires_at__gt=now)
        if active.filter(device=device, credential=key).exists():
            return _error("station_busy", "This station already has a weighing request.", 409)
        if active.filter(spool=spool, device__revoked_at__isnull=True, device__api_key_id__isnull=False,
                         credential_id=F("device__api_key_id"),
                         credential__revoked_at__isnull=True).exists():
            return _error("spool_busy", "This spool already has a weighing request.", 409)
        try:
            with transaction.atomic():
                item = DeviceWeighRequest.objects.create(owner=request.user, device=device, credential=key,
                                                         spool=spool, request_id=request_id,
                                                         expires_at=now + REQUEST_TTL)
        except IntegrityError:
            prior = _find(request.user, request_id).first()
            if prior is None:
                raise
            return existing_reply(prior)
        return _reply(item, now, http_status=201)


@login_required
@require_http_methods(["GET", "POST"])
def browser_detail(request, request_id):
    if not secure(request):
        return _error("https_required", "HTTPS required.", 403)
    if not _permissions(request.user):
        return _error("insufficient_permission", "Spool view and edit permissions are required.", 403)
    items = _find(request.user, request_id)
    if request.method == "GET":
        item = items.select_related("device", "credential").first()
        return _reply(item, timezone.now()) if item else _not_found()

    try:
        data = _body(request)
        action = data.get("action")
        if action == "cancel" and set(data) == {"action"}:
            preview_id = None
        elif action == "confirm" and set(data) == {"action", "preview_id"}:
            preview_id = UUID(data["preview_id"])
        else:
            raise ValueError
    except OverflowError:
        return _error("payload_too_large", "Request is too large.", 413)
    except (AttributeError, TypeError, ValueError):
        return _error("invalid_action", "Cancel the request or confirm the reviewed preview ID.")

    with transaction.atomic():
        item = items.first()
        if not item:
            return _not_found()
        # All mutable operations take the station lock then the request lock.
        device = ConnectedDevice.objects.select_for_update().filter(pk=item.device_id, owner=request.user).first()
        key = UserApiKey.objects.select_for_update().filter(pk=item.credential_id, owner=request.user).first()
        item = items.select_for_update(of=("self",)).first()
        if not item:
            return _not_found()
        item.device, item.credential = device, key
        now = timezone.now()
        status = _status(item, now, online=False)
        if action == "cancel":
            if status == "confirmed":
                return _error("already_confirmed", "This weighing was already confirmed.", 409)
            if item.state in ACTIVE:
                item.state = "cancelled"
                item.preview_id = None
                _clear(item)
            return _reply(item, now)
        if status == "confirmed" and item.preview_id == preview_id:
            return _reply(item, now)
        if status in ("cancelled", "expired"):
            return _error("request_ended", "The weighing request was cancelled or expired.", 410)
        if status == "unavailable":
            return _error("station_unavailable", "The assigned station and credential are no longer active.", 409)
        if status != "ready" or item.preview_id != preview_id:
            return _error("review_required", "Review the current reading before confirming.", 409)
        result = measurements._confirm(request.user, key, _reading(item, item.sample, item.receipt),
                                       confirmed_by=request.user)
        data = json.loads(result.content)
        if result.status_code not in (200, 201):
            if result.status_code == 409:
                item.state = "accepted"
                item.preview_id = None
                _clear(item)
            return _error(data.get("code") or "confirmation_failed",
                          data.get("error", "The measurement could not be confirmed."), result.status_code)
        item.state = "confirmed"
        item.result = data["measurement"]
        _clear(item)
        return _reply(item, now, http_status=result.status_code)


def pending_snapshot(request, device, now):
    """Called only from the authenticated, shared pending-work endpoint."""
    if CAPABILITY not in device.capabilities or not _permissions(request.device_owner):
        return _json({"weigh_request": None})
    item = DeviceWeighRequest.objects.filter(owner=request.device_owner, device=device,
                                            credential=request.device_key, spool__owner=request.device_owner,
                                            state__in=ACTIVE, expires_at__gt=now).select_related(
                                                "owner", "device", "credential", "spool"
                                            ).order_by("created_at").first()
    if item is None:
        return _json({"weigh_request": None})
    status = _status(item, now, online=False)
    return _json({"weigh_request": _present(item, status, include_spool=True) if status in ACTIVE else None})


@require_http_methods(["GET", "POST"])
@require_device_scope("spools:weight", write_action=True)
def device_detail(request, request_id):
    owner = request.device_owner
    if not _permissions(owner):
        return _error("insufficient_permission", "Spool view and edit permissions are required.", 403)
    items = _find(owner, request_id).filter(
        credential=request.device_key, device__api_key=request.device_key,
        device__owner=owner, device__device_type="filament_scale", device__revoked_at__isnull=True,
    )
    if request.method == "GET":
        item = items.select_related("owner", "device", "credential", "spool").first()
        return _reply(item, timezone.now(), include_spool=True, online=False) if item else _not_found()
    try:
        data = _body(request)
        action = data.get("action")
        sample = data.get("measurement")
        if action == "submit":
            if (set(data) != {"action", "measurement"} or not isinstance(sample, dict)
                    or not {"gross_weight_g", "tare_weight_g"} <= set(sample)
                    or set(sample) - {"gross_weight_g", "tare_weight_g", "weighing_mode"}):
                raise ValueError
        elif action not in ("accept", "cancel") or set(data) != {"action"}:
            raise ValueError
    except OverflowError:
        return _error("payload_too_large", "Request is too large.", 413)
    except (AttributeError, TypeError, ValueError):
        return _error("invalid_action", "Provide an accept, submit or cancel action and a valid sample when submitting.")
    with transaction.atomic():
        item = items.first()
        if not item:
            return _not_found()
        device = ConnectedDevice.objects.select_for_update().filter(pk=item.device_id, owner=owner).first()
        key = UserApiKey.objects.select_for_update().filter(pk=item.credential_id, owner=owner).first()
        item = items.select_for_update(of=("self",)).first()
        if not item or not _usable(device, key):
            return _not_found()
        item.device, item.credential = device, key
        now = timezone.now()
        status = _status(item, now, online=False)
        if action == "cancel" and status == "cancelled":
            return _reply(item, now, online=False)
        if status not in ACTIVE:
            return _error("request_ended", "The weighing request is no longer active.", 410)
        if action == "cancel":
            item.state = "cancelled"
            item.preview_id = None
            _clear(item)
        elif action == "accept":
            if status == "pending":
                item.state = "accepted"
                item.save(update_fields=("state", "updated_at"))
        elif status == "pending":
            return _error("accept_required", "Accept the request before submitting a measurement.", 409)
        elif status == "ready":
            if sample != item.sample:
                return _error("preview_locked", "A different reading is already awaiting review.", 409)
        else:
            try:
                reading = _reading(item, sample)
            except (OverflowError, AttributeError, TypeError, ValueError):
                return _error("invalid_measurement", "Invalid measurement payload.")
            response = measurements._preview(owner, key, reading)
            if response.status_code != 200:
                return response
            payload = json.loads(response.content)
            item.state = "ready"
            item.sample = sample
            item.preview = payload["preview"]
            item.receipt = payload["preview_receipt"]
            item.preview_id = uuid4()
            item.preview_expires_at = min(item.expires_at, now + timedelta(seconds=payload["expires_in_seconds"]))
            item.save(update_fields=("state", "sample", "preview", "receipt", "preview_id",
                                     "preview_expires_at", "updated_at"))
        return _reply(item, now, include_spool=True, online=False)
