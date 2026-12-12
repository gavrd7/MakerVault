import hashlib
import json
import uuid

from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from .bom_substitutions import candidates, locked_candidate, requirement_snapshot
from .models import BOMItem, BOMSubstitution

_SALT = "makervault.bom-substitution.v1"
_TOKEN_AGE = 15 * 60


def _confirmation(user, item, candidate):
    encoded = json.dumps(candidate, sort_keys=True, separators=(",", ":")).encode()
    return {
        "user": str(user.pk), "line": str(item.pk),
        "revision": item.updated_at.isoformat(),
        "candidate": candidate["inventory_item_id"],
        "evidence": hashlib.sha256(encoded).hexdigest(),
    }


@login_required
@require_http_methods(["GET", "POST"])
def bom_substitutions(request, project_id, bom_id):
    from .api_views import _error, _read_json, _require_permission, _serialise_bom_item, _validation_response

    denied = _require_permission(request, "core.change_project")
    if denied:
        return denied
    owned = BOMItem.objects.filter(pk=bom_id, project_id=project_id, project__owner=request.user)
    if request.method == "GET":
        item = owned.select_related("board__manufacturer", "component").first()
        if not item:
            return _error("BOM item not found.", status=404)
        matches = candidates(item, request.user)
        return JsonResponse({
            "requirement": requirement_snapshot(item),
            "has_allocations": item.allocations.exists(),
            "candidates": [{**candidate, "confirmation": signing.dumps(
                _confirmation(request.user, item, candidate), salt=_SALT)}
                for candidate in matches[:50]],
            "candidate_count": len(matches),
            "history": list(item.substitutions.values("created_at", "original", "replacement", "evidence")[:30]),
        })

    try:
        payload = _read_json(request)
        if (not isinstance(payload, dict) or set(payload) - {"confirmation", "confirmed", "reviewed"}
                or payload.get("confirmed") is not True or not isinstance(payload.get("confirmation"), str)
                or len(payload["confirmation"]) > 2048):
            return _error("Review a suggested alternative and explicitly confirm the replacement.")
        token = signing.loads(payload["confirmation"], salt=_SALT, max_age=_TOKEN_AGE)
        if token["user"] != str(request.user.pk) or token["line"] != str(bom_id):
            return _error("This confirmation does not belong to this requirement.", status=403)
        stock_id = uuid.UUID(token["candidate"])
        with transaction.atomic():
            # Follow the same project/BOM then inventory lock order as allocation.
            item = owned.select_related("project").select_for_update().first()
            if not item:
                return _error("BOM item not found.", status=404)
            if item.allocations.exists():
                return _error("Release existing allocations before replacing this requirement.", status=409)
            candidate = locked_candidate(item, request.user, stock_id)
            if candidate is None or _confirmation(request.user, item, candidate) != token:
                return _error("The requirement, catalogue evidence or available stock changed. Refresh suggestions.", status=409)
            if candidate["classification"] == "review" and payload.get("reviewed") is not True:
                return _error("Acknowledge the unverified specifications before replacing this requirement.")
            before = requirement_snapshot(item)
            if candidate["kind"] == "board":
                item.board_id = candidate["catalogue_id"]
            else:
                item.component_id = candidate["catalogue_id"]
            # A label/cost for the original part should not silently describe a different item.
            item.custom_name = ""
            item.unit_cost = None
            item.full_clean()
            item.save()
            BOMSubstitution.objects.create(
                bom_item=item, changed_by=request.user,
                original=before, replacement=requirement_snapshot(item), evidence=candidate,
            )
            item.project.save(update_fields=["updated_at"])
            return JsonResponse({"bom_item": _serialise_bom_item(item)})
    except signing.BadSignature:
        return _error("This confirmation is invalid or expired. Refresh suggestions.", status=409)
    except ValidationError as exc:
        return _validation_response(exc)
    except (ValueError, KeyError, TypeError):
        return _error("Invalid substitution request.")
