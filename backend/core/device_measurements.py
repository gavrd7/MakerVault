"""Weigh-station preview and confirmed history; bearer-only device routes."""
import json
import hashlib
from django.core import signing
from decimal import Decimal, InvalidOperation
from uuid import UUID

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from .device_api_views import require_device_scope, _error, MAX_JSON_BYTES
from .models import ConnectedDevice, DeviceWeighRequest, DeviceWeightMeasurement, Spool, PrintedPart, Project, ReusableSpool, MakerTag, UserApiKey
from .radio_tag_identity import radio_tag_matches

TARGETS = {"spool": Spool, "printed_part": PrintedPart, "project": Project}
MAX_WEIGHT_G = Decimal("1000000.00")
PREVIEW_TTL_SECONDS = 300


def _parse(request):
    if len(request.body) > MAX_JSON_BYTES:
        raise OverflowError()
    try:
        data = json.loads(request.body)
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError("Invalid JSON.") from exc
    if not isinstance(data, dict) or not {"request_id", "target_type", "target_id", "gross_weight_g", "tare_weight_g", "update_inventory"} <= set(data) or set(data) - {"request_id", "target_type", "target_id", "gross_weight_g", "tare_weight_g", "update_inventory", "preview_receipt", "weighing_mode"}:
        raise ValueError("Unexpected or missing fields.")
    if not isinstance(data["target_type"], str) or data["target_type"] not in TARGETS or not isinstance(data["update_inventory"], bool):
        raise ValueError("Unsupported target or operation.")
    try:
        data["request_id"] = UUID(data["request_id"])
        data["target_id"] = UUID(data["target_id"])
        for field in ("gross_weight_g", "tare_weight_g"):
            value = data[field]
            if not isinstance(value, str) or len(value) > 14:
                raise ValueError("Weights must be decimal strings.")
            number = Decimal(value)
            if not number.is_finite() or number < 0 or number > MAX_WEIGHT_G or number.as_tuple().exponent < -2:
                raise ValueError("Weight out of range.")
            data[field] = number
    except (ValueError, TypeError, InvalidOperation, AttributeError) as exc:
        raise ValueError("Invalid UUID or weight.") from exc
    mode = data.get("weighing_mode", "gross")
    if mode not in ("gross", "session_tared") or (mode == "session_tared" and
            (data["target_type"] != "spool" or data["tare_weight_g"] != 0)):
        raise ValueError("Session tare requires a spool and zero additional tare.")
    data["weighing_mode"] = mode
    if data["tare_weight_g"] > data["gross_weight_g"]:
        raise ValueError("Tare exceeds gross.")
    if data["update_inventory"] and data["target_type"] != "spool":
        raise ValueError("Only filament spools support inventory weight updates.")
    return data


def _preview_fingerprint(owner, data):
    fields = {
        "owner": owner.pk,
        "request_id": str(data["request_id"]),
        "target_type": data["target_type"],
        "target_id": str(data["target_id"]),
        "gross_weight_g": str(data["gross_weight_g"]),
        "tare_weight_g": str(data["tare_weight_g"]),
        "update_inventory": data["update_inventory"],
    }
    if data["weighing_mode"] != "gross":
        fields["weighing_mode"] = data["weighing_mode"]
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def _tare_details(owner, target):
    reel = ReusableSpool.objects.filter(owner=owner, filament_spool=target).select_related("design").first()
    if reel is None:
        tare = target.filament.empty_spool_weight_g
        if tare is not None and tare > 0:
            return {"source": "filament_catalogue", "weight_g": grams(tare), "reel_id": None}
        return {"source": "manual", "weight_g": None, "reel_id": None}
    tare = reel.effective_tare_g
    return {
        "source": "measured_reusable_spool" if reel.measured_tare_g is not None else (
            "nominal_reusable_spool" if tare is not None else "unknown"
        ),
        "weight_g": str(tare) if tare is not None else None,
        "reel_id": str(reel.pk),
    }


def _target(owner, kind, pk, *, lock=False):
    model = TARGETS[kind]
    manager = model.objects.select_for_update() if lock else model.objects
    return manager.filter(owner=owner, pk=pk).first()


def _check_permission(owner, kind, *, update):
    model = TARGETS[kind]
    action = "change" if update else "view"
    return owner.has_perm(f"core.{action}_{model._meta.model_name}")


def grams(value):
    return format(value, ".2f") if value is not None else None


def _capacity(spool):
    if spool.initial_weight_g and spool.initial_weight_g > 0:
        return spool.initial_weight_g
    value = spool.filament.nominal_weight_g
    return value if value and value > 0 else None


def spool_summary(owner, spool):
    product = spool.filament
    manufacturer = product.filament_manufacturer or product.manufacturer
    return {
        "id": str(spool.pk), "spool_id": spool.spool_id,
        "remaining_weight_g": grams(spool.remaining_weight_g),
        "known_tare": _tare_details(owner, spool),
        "original_capacity_g": grams(_capacity(spool)),
        "filament_name": product.name,
        "manufacturer": manufacturer.name if manufacturer else None,
        "material": product.material,
        "colour_name": product.color_name,
        "colour_hex": product.color_hex,
    }


def _weigh_error(code, message, status):
    response = JsonResponse({"error": message, "code": code}, status=status)
    response["Cache-Control"] = "no-store"
    return response


def _spool_check(owner, spool, data):
    if not data["update_inventory"]:
        return None
    net = data["gross_weight_g"] - data["tare_weight_g"]
    if spool.status == "retired":
        return _weigh_error("retired_spool", "Use an active spool for inventory weighing.", 409)
    if data["gross_weight_g"] > Decimal("5000"):
        return _weigh_error("scale_capacity", "Reading exceeds the supported 5 kg range.", 422)
    capacity = _capacity(spool)
    if capacity is not None and net > capacity + max(Decimal("5"), capacity * Decimal(".02")):
        return _weigh_error("implausible_weight", "Check the spool, empty weight and recorded capacity.", 422)
    if data["weighing_mode"] == "gross":
        tare = _tare_details(owner, spool)
        if tare["weight_g"] is not None:
            if Decimal(tare["weight_g"]) != data["tare_weight_g"]:
                return _weigh_error("tare_mismatch", "Use the recorded empty spool weight or correct the spool metadata.", 409)
        elif data["tare_weight_g"] <= 0:
            return _weigh_error("tare_required", "Supply a verified empty spool weight or weigh with an empty-reel session tare.", 422)
    return None


def _snapshot(owner, spool):
    return {
        "weight_g": str(spool.remaining_weight_g) if spool.remaining_weight_g is not None else None,
        "updated_at": spool.updated_at.isoformat(),
        "capacity_g": grams(_capacity(spool)),
        "known_tare": _tare_details(owner, spool),
    }


def _result(data, record=None, *, prior=None, capacity=None):
    net = data["gross_weight_g"] - data["tare_weight_g"]
    mode = data["weighing_mode"]
    result = {
        "request_id": str(data["request_id"]),
        "target_type": data["target_type"],
        "target_id": str(data["target_id"]),
        "gross_weight_g": str(data["gross_weight_g"]),
        "tare_weight_g": str(data["tare_weight_g"]),
        "net_weight_g": str(net),
        "update_inventory": data["update_inventory"],
        "measurement_id": str(record.pk) if record else None,
        "weighing_mode": mode,
        "measured_gross_weight_g": grams(data["gross_weight_g"]) if mode == "gross" else None,
    }
    if record:
        prior, capacity = record.previous_spool_weight_g, record.original_capacity_g
        result["recorded_at"] = record.recorded_at.isoformat()
    if data["target_type"] == "spool":
        result.update(
            previous_spool_weight_g=grams(prior), original_capacity_g=grams(capacity),
            remaining_percentage=grams(net * 100 / capacity) if capacity else None,
            difference_g=grams(net - prior) if prior is not None else None,
        )
    return result


def measurement_row(record):
    return {
        "id": str(record.pk), "recorded_at": record.recorded_at.isoformat(),
        "gross_weight_g": str(record.gross_weight_g),
        "measured_gross_weight_g": grams(record.gross_weight_g) if record.weighing_mode == "gross" else None,
        "tare_weight_g": str(record.tare_weight_g),
        "net_weight_g": str(record.net_weight_g),
        "updated_spool": record.updated_spool,
        "previous_spool_weight_g": grams(record.previous_spool_weight_g),
        "original_capacity_g": grams(record.original_capacity_g),
        "weighing_mode": record.weighing_mode,
        "source": "physical_measurement",
        "source_device_name": record.source_device_name or None,
        "source_device_id": str(record.source_device_id) if record.source_device_id else None,
    }


def _parse_error(request):
    try:
        return _parse(request), None
    except OverflowError:
        return None, _error("Request is too large.", 413)
    except ValueError:
        return None, _weigh_error("invalid_measurement", "Invalid measurement payload.", 400)


@require_http_methods(["POST"])
@require_device_scope("spools:weight")
def preview_measurement(request):
    data, error = _parse_error(request)
    return error if error is not None else _preview(request.device_owner, request.device_key, data)


def _preview(owner, key, data):
    if not _check_permission(owner, data["target_type"], update=data["update_inventory"]):
        return _error("Insufficient record permission.", 403)
    target = _target(owner, data["target_type"], data["target_id"])
    if target is None:
        return _error("Record not found.", 404)
    if data["target_type"] == "spool":
        error = _spool_check(owner, target, data)
        if error is not None:
            return error
        preview = _result(data, prior=target.remaining_weight_g, capacity=_capacity(target))
        preview["known_tare"] = _tare_details(owner, target)
    else:
        preview = _result(data)
    receipt = signing.dumps({
        "fingerprint": _preview_fingerprint(owner, data),
        "api_key": key.identifier,
        "spool_snapshot": _snapshot(owner, target) if data["update_inventory"] else None,
    }, salt="device-weigh-preview-v1", compress=True)
    return JsonResponse({"preview": preview, "preview_receipt": receipt, "expires_in_seconds": PREVIEW_TTL_SECONDS, "requires_confirmation": True})


@require_http_methods(["POST"])
@require_device_scope("spools:weight")
def confirm_measurement(request):
    data, error = _parse_error(request)
    if error is not None:
        return error
    if DeviceWeighRequest.objects.filter(owner=request.device_owner, measurement_request_id=data["request_id"]).exists():
        return _weigh_error("app_confirmation_required", "Confirm this weighing in MakerVault.", 409)
    return _confirm(request.device_owner, request.device_key, data)


def _replay(owner, key, data):
    existing = DeviceWeightMeasurement.objects.filter(owner=owner, request_id=data["request_id"]).first()
    if existing is None:
        return None
    if (existing.api_key_id != key.pk or existing.target_type != data["target_type"]
            or existing.target_id != data["target_id"] or existing.gross_weight_g != data["gross_weight_g"]
            or existing.tare_weight_g != data["tare_weight_g"] or existing.updated_spool != data["update_inventory"]
            or existing.weighing_mode != data["weighing_mode"]):
        return _weigh_error("request_conflict", "Request ID already used for a different measurement.", 409)
    return JsonResponse({"created": False, "measurement": _result(data, existing)})


def _confirm(owner, key, data, *, confirmed_by=None):
    if not _check_permission(owner, data["target_type"], update=data["update_inventory"]):
        return _error("Insufficient record permission.", 403)
    receipt = data.get("preview_receipt")
    if not isinstance(receipt, str) or len(receipt) > 768:
        return _weigh_error("preview_required", "A valid measurement preview must be confirmed.", 400)
    try:
        receipt_data = signing.loads(receipt, salt="device-weigh-preview-v1")
    except signing.BadSignature:
        return _weigh_error("invalid_preview", "Measurement preview is invalid; preview again.", 409)
    if (not isinstance(receipt_data, dict) or receipt_data.get("fingerprint") != _preview_fingerprint(owner, data)
            or receipt_data.get("api_key") != key.identifier):
        return _weigh_error("invalid_preview", "Measurement changed after preview; preview again.", 409)
    try:
        with transaction.atomic():
            fresh_key = UserApiKey.objects.select_for_update().filter(pk=key.pk, owner=owner).first()
            if fresh_key is None or not fresh_key.is_active() or "spools:weight" not in fresh_key.scopes:
                return _error("Inactive credential or insufficient scope.", 403)
            existing = _replay(owner, key, data)
            if existing is not None:
                return existing
            try:
                signing.loads(receipt, salt="device-weigh-preview-v1", max_age=PREVIEW_TTL_SECONDS)
            except signing.SignatureExpired:
                return _weigh_error("preview_expired", "Measurement preview expired; preview again.", 409)
            target = _target(owner, data["target_type"], data["target_id"], lock=True)
            if target is None:
                return _error("Record not found.", 404)
            prior, capacity = None, None
            if data["target_type"] == "spool":
                prior, capacity = target.remaining_weight_g, _capacity(target)
            if data["update_inventory"]:
                snapshot = receipt_data.get("spool_snapshot")
                current = _snapshot(owner, target)
                # Accept unexpired legacy receipts during deployment, but always revalidate tare.
                if snapshot != current and snapshot != {k: current[k] for k in ("weight_g", "updated_at")}:
                    return _weigh_error("stale_inventory", "Spool inventory or tare changed; preview again.", 409)
                error = _spool_check(owner, target, data)
                if error is not None:
                    return error
                target.remaining_weight_g = data["gross_weight_g"] - data["tare_weight_g"]
                target.save(update_fields=["remaining_weight_g", "updated_at"])
            device = ConnectedDevice.objects.filter(owner=owner, api_key=key).first()
            record = DeviceWeightMeasurement.objects.create(
                owner=owner, api_key=key, request_id=data["request_id"],
                target_type=data["target_type"], target_id=data["target_id"],
                gross_weight_g=data["gross_weight_g"], tare_weight_g=data["tare_weight_g"],
                net_weight_g=data["gross_weight_g"] - data["tare_weight_g"],
                updated_spool=data["update_inventory"], previous_spool_weight_g=prior,
                weighing_mode=data["weighing_mode"], original_capacity_g=capacity,
                source_device_name=device.name if device else fresh_key.name,
                source_device_id=device.pk if device else None, confirmed_by=confirmed_by,
            )
    except IntegrityError:
        # Concurrent requests from different keys can race the owner/UUID unique constraint.
        # The savepoint rolls back any inventory write before resolving the winning row.
        existing = _replay(owner, key, data)
        if existing is not None:
            return existing
        raise
    return JsonResponse({"created": True, "measurement": _result(data, record)}, status=201)


@require_http_methods(["POST"])
@require_device_scope("spools:weight")
def identify_spool(request):
    """Locate an owned spool by its active Maker Tag or legacy RFID UID."""
    if len(request.body) > MAX_JSON_BYTES:
        return _error("Request is too large.", 413)
    try:
        data = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        return _error("Invalid identification payload.", 400)
    if not isinstance(data, dict) or set(data) != {"kind", "uid"}:
        return _error("Provide kind and uid.", 400)
    kind, uid = data["kind"], data["uid"]
    if not isinstance(kind, str) or kind not in ("nfc", "rfid") or not isinstance(uid, str):
        return _error("Unsupported RFID identity.", 400)
    compact = uid.replace(":", "").replace("-", "").replace(" ", "")
    if len(compact) not in (8, 14, 20) or any(c not in "0123456789abcdefABCDEF" for c in compact):
        return _error("Invalid RFID UID.", 400)
    owner = request.device_owner
    if not owner.has_perm("core.view_spool"):
        return _error("Insufficient spool permission.", 403)
    code = compact.upper()
    targets = list(radio_tag_matches(MakerTag.objects.filter(owner=owner, status="active"), kind, code)
                   .values_list("target_type", "target_id")[:3])
    legacy = Q(rfid_uid=code) | Q(rfid_uid_secondary=code)
    ids = [pk for target_type, pk in targets if target_type == "spool"]
    spools = list(Spool.objects.filter(owner=owner).filter(legacy | Q(pk__in=ids))
                  .select_related("filament__manufacturer", "filament__filament_manufacturer")[:3])
    if len(spools) > 1 or (spools and any(item != ("spool", spools[0].pk) for item in targets)):
        reason = "ambiguous_tag"
    elif not spools:
        reason = "spool_missing" if ids else "not_spool_tag" if targets else "unknown_tag"
    else:
        return JsonResponse({"found": True, "spool": spool_summary(owner, spools[0])})
    return JsonResponse({"found": False, "kind": kind, "uid": code, "code": reason})


@require_http_methods(["GET"])
@require_device_scope("spools:weight")
def measurement_history(request):
    kind, identifier = request.GET.get("target_type"), request.GET.get("target_id")
    if kind not in TARGETS:
        return _error("Unsupported measurement target.", 400)
    try:
        pk = UUID(identifier)
    except (ValueError, TypeError, AttributeError):
        return _error("Invalid target ID.", 400)
    owner = request.device_owner
    if not _check_permission(owner, kind, update=False):
        return _error("Insufficient record permission.", 403)
    if _target(owner, kind, pk) is None:
        return _error("Record not found.", 404)
    rows = DeviceWeightMeasurement.objects.filter(owner=owner, target_type=kind, target_id=pk).order_by("-recorded_at")[:25]
    return JsonResponse({"rows": [measurement_row(record) for record in rows]})


@require_http_methods(["GET"])
@require_device_scope("spools:weight")
def measurement_request_status(request, request_id):
    """Recover a confirmed outcome after lost responses or expired previews.

    Reveal only measurements created by this *same* API key; other keys
    (including keys owned by the same user) receive the same 404 as unknown IDs.
    """
    owner = request.device_owner
    record = DeviceWeightMeasurement.objects.filter(
        owner=owner, api_key=request.device_key, request_id=request_id,
    ).first()
    if record is None:
        return _error("Measurement request not found.", 404)
    if not _check_permission(owner, record.target_type, update=record.updated_spool):
        return _error("Insufficient record permission.", 403)
    if _target(owner, record.target_type, record.target_id) is None:
        return _error("Record not found.", 404)
    data = {
        "request_id": record.request_id, "target_type": record.target_type,
        "target_id": record.target_id, "gross_weight_g": record.gross_weight_g,
        "tare_weight_g": record.tare_weight_g, "update_inventory": record.updated_spool,
        "weighing_mode": record.weighing_mode,
    }
    return JsonResponse({"confirmed": True, "measurement": _result(data, record)})
