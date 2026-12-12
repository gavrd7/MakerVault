"""Private inventory receiving workflow. Order records alone never affect stock."""
import hashlib
import json
import re
import uuid
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from .api_views import (
    _error, _inventory_unit_count, _next_inventory_id, _parse_date, _parse_decimal,
    _read_json, _record_inventory_history, _require_permission, _validation_response,
)
from .models import BoardModel, BOMItem, ComponentModel, InventoryItem, Project
from .purchase_order_models import PurchaseMovement, PurchaseOrder, PurchaseOrderLine, PurchaseStockDelta
from .purchase_tracking import COURIERS, TRACKING_FIELDS, apply_tracking, tracking_summary


class OrderConflict(ValueError):
    pass


def _json(request, allowed):
    data = _read_json(request)
    if not isinstance(data, dict) or set(data) - set(allowed):
        raise ValidationError("Unexpected stock order fields.")
    return data


def _uuid(value, field):
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError) as exc:
        raise ValidationError({field: "Choose a valid record."}) from exc


def _text(data, field, default="", *, required=False):
    value = data.get(field, default)
    if not isinstance(value, str) or (required and not value.strip()):
        raise ValidationError({field: "Enter text for this field."})
    return value.strip()


def _decimal(data, key, default=None):
    val = _parse_decimal(data.get(key, default), key, allow_none=False)
    if not val.is_finite() or val < 0:
        raise ValidationError({key: "Enter a finite amount of zero or more."})
    return val


def _quantity(data, field, *, receiving=False):
    val = _decimal(data, field)
    if not 0 < val <= 2_147_483_647 or val != val.to_integral_value():
        raise ValidationError({field: "Enter a positive whole number of items."})
    return _inventory_unit_count(val) if receiving else int(val)


def _owned_project(owner, value):
    if not value:
        return None
    result = Project.objects.filter(owner=owner, pk=_uuid(value, "project_id")).first()
    if not result:
        raise ValidationError({"project_id": "Selected project is not available."})
    return result


def _line(order, data):
    if not isinstance(data, dict) or set(data) - {
        "item_type", "board_id", "component_id", "bom_item_id", "name", "quantity", "unit_price",
    }:
        raise ValidationError("Unexpected purchase order line fields.")
    kind = _text(data, "item_type", required=True)
    if kind not in {"board", "component", "tool", "other"}:
        raise ValidationError({"item_type": "Choose a board, component, tool or other stock item."})
    board = component = None
    board_id, component_id = data.get("board_id"), data.get("component_id")
    if kind == "board" and board_id and not component_id:
        board = BoardModel.objects.filter(pk=_uuid(board_id, "board_id")).first()
    if kind == "component" and component_id and not board_id:
        component = ComponentModel.objects.filter(pk=_uuid(component_id, "component_id")).first()
    if ((kind == "board" and not board) or (kind == "component" and not component) or
            (kind not in {"board", "component"} and (board_id or component_id))):
        raise ValidationError("Select the matching catalogue part for this item type.")
    bom = None
    if data.get("bom_item_id"):
        value = data["bom_item_id"]
        if isinstance(value, bool) or not str(value).isascii() or not str(value).isdecimal() or len(str(value)) > 18:
            raise ValidationError({"bom_item_id": "Choose a valid BOM requirement."})
        bom = BOMItem.objects.filter(pk=int(value), project__owner=order.owner).first()
        if not bom or (order.project_id and bom.project_id != order.project_id):
            raise ValidationError({"bom_item_id": "The selected requirement is not available for this order."})
        if (bom.board_id and (not board or bom.board_id != board.pk)) or (
                bom.component_id and (not component or bom.component_id != component.pk)):
            raise ValidationError({"bom_item_id": "The selected catalogue item does not match this requirement."})
    name = _text(data, "name") or (str(board) if board else str(component) if component else "")
    line = PurchaseOrderLine(order=order, item_type=kind, board=board, component=component, bom_item=bom,
                             name=name, quantity=_quantity(data, "quantity"), unit_price=_decimal(data, "unit_price"))
    line.full_clean()
    return line


def _order_values(order, data):
    for key in ("supplier", "reference", "currency"):
        if key in data or order._state.adding:
            default = getattr(order, key, "")
            setattr(order, key, _text(data, key, default, required=key in {"supplier", "currency"}))
    order.currency = order.currency.upper()
    if not re.fullmatch(r"[A-Z]{3}", order.currency):
        raise ValidationError({"currency": "Use a three-letter currency code."})
    for key in ("ordered_on", "expected_on"):
        if key in data or order._state.adding:
            setattr(order, key, _parse_date(data.get(key), key))
    if not order.ordered_on:
        raise ValidationError({"ordered_on": "Choose an order date."})
    if order.expected_on and order.expected_on < order.ordered_on:
        raise ValidationError({"expected_on": "Expected delivery cannot precede the order date."})
    for key in ("shipping", "fees"):
        if key in data:
            setattr(order, key, _decimal(data, key))
    if "project_id" in data:
        order.project = _owned_project(order.owner, data["project_id"])
    apply_tracking(order, data)
    order.full_clean()


_FIELDS = ("supplier", "reference", "ordered_on", "expected_on", "currency", "shipping", "fees", "project_id", "lines", *TRACKING_FIELDS)


def _set_lines(order, data):
    if not isinstance(data, list) or not 1 <= len(data) <= 200:
        raise ValidationError({"lines": "Enter between 1 and 200 stock lines per order."})
    lines = [_line(order, row) for row in data]
    order.lines.all().delete()
    PurchaseOrderLine.objects.bulk_create(lines)


def _overview(order, *, detail=False):
    receipts, returns = {}, {}
    movements = list(order.movements.all())
    for move in movements:
        destination = receipts if move.action == "receive" else returns
        destination[move.line_id] = destination.get(move.line_id, 0) + move.quantity
    lines = []
    total = order.shipping + order.fees
    ordered = received = returned = incoming = cancelled = 0
    for line in order.lines.all():
        line_received = receipts.get(line.pk, 0)
        line_returned = returns.get(line.pk, 0)
        line_cancelled = line.quantity - line_received if order.cancelled_at or line.cancelled_at else 0
        line_incoming = line.quantity - line_received - line_cancelled
        incoming += line_incoming
        cancelled += line_cancelled
        cost = line.unit_price * line.quantity
        total += cost
        ordered += line.quantity
        received += line_received
        returned += line_returned
        if detail:
            lines.append({
                "id": line.pk, "name": line.name, "item_type": line.item_type, "quantity": line.quantity,
                "board_id": str(line.board_id) if line.board_id else None,
                "component_id": str(line.component_id) if line.component_id else None,
                "bom_item_id": line.bom_item_id, "unit_price": str(line.unit_price), "cost": str(cost),
                "received_quantity": line_received, "returned_quantity": line_returned,
                "incoming_quantity": line_incoming, "cancelled_quantity": line_cancelled,
            })
    state = ("cancelled" if cancelled and not incoming else "received" if received == ordered else
             "partially_received" if received else "ordered")
    data = {
        "id": str(order.pk), "supplier": order.supplier, "reference": order.reference,
        "ordered_on": order.ordered_on.isoformat(),
        "expected_on": order.expected_on.isoformat() if order.expected_on else None,
        "currency": order.currency, "shipping": str(order.shipping), "fees": str(order.fees), "total": str(total),
        "state": state, "received_quantity": received, "returned_quantity": returned,
        "ordered_quantity": ordered, "incoming_quantity": incoming, "cancelled_quantity": cancelled,
        "project_id": str(order.project_id) if order.project_id else None,
    }
    if detail:
        data.update(tracking_summary(order))
        data.update(lines=lines, movements=[_movement(move) for move in movements])
        invoice = order.invoice
        data["invoice"] = (
            {"id": str(invoice.pk), "name": invoice.name, "url": invoice.file.url,
             "project_id": str(invoice.project_id) if invoice.project_id else None}
            if invoice and invoice.owner_id == order.owner_id and invoice.file else None
        )
    return data


def _movement(move):
    return {"id": move.pk, "request_id": str(move.request_id), "action": move.action,
            "line_id": move.line_id, "quantity": move.quantity,
            "occurred_on": move.occurred_on.isoformat(), "inventory": [
                {"id": row.pk, "inventory_id": str(row.inventory_id) if row.inventory_id else None,
                 "label": row.inventory_label, "quantity": row.quantity, "receipt_delta_id": row.receipt_delta_id}
                for row in move.stock_deltas.all()
            ]}


def _load(owner, order_id, *, lock=False):
    orders = PurchaseOrder.objects.filter(owner=owner, pk=order_id)
    return (orders.select_for_update() if lock else
            orders.prefetch_related("lines", "movements__stock_deltas")).first()


def _failure(error):
    if isinstance(error, ValidationError):
        return _validation_response(error)
    if isinstance(error, IntegrityError):
        return _error("Stock changed while saving. Refresh and try again.", status=409)
    return _error(str(error), status=409 if isinstance(error, OrderConflict) else 400)


@login_required
@require_http_methods(["GET", "POST"])
def orders(request):
    if request.method == "GET":
        page = request.GET.get("page", "1")
        if not page.isascii() or not page.isdecimal() or len(page) > 6 or int(page) < 1:
            return _error("Enter a valid page.")
        start = (int(page) - 1) * 40
        rows = list(PurchaseOrder.objects.filter(owner=request.user).prefetch_related("lines", "movements")[start:start + 41])
        return JsonResponse({"rows": [_overview(row) for row in rows[:40]], "has_next": len(rows) > 40, "tracking_couriers": list(COURIERS)})
    denied = _require_permission(request, "core.add_inventoryitem")
    if denied:
        return denied
    try:
        payload = _json(request, _FIELDS)
        with transaction.atomic():
            row = PurchaseOrder(owner=request.user)
            _order_values(row, payload)
            row.save()
            _set_lines(row, payload.get("lines"))
            return JsonResponse({"order": _overview(row, detail=True)}, status=201)
    except (ValidationError, ValueError, IntegrityError) as error:
        return _failure(error)


@login_required
@require_http_methods(["GET", "PATCH"])
def order_detail(request, order_id):
    if request.method == "GET":
        row = _load(request.user, order_id)
        return JsonResponse({"order": _overview(row, detail=True)}) if row else _error("Order not found.", status=404)
    denied = _require_permission(request, "core.change_inventoryitem")
    if denied:
        return denied
    try:
        payload = _json(request, _FIELDS)
        with transaction.atomic():
            row = _load(request.user, order_id, lock=True)
            if row is None:
                return _error("Order not found.", status=404)
            if (_overview(row)["state"] == "cancelled" or
                    (set(payload) - {"expected_on", *TRACKING_FIELDS} and
                     (row.movements.exists() or row.lines.filter(cancelled_at__isnull=False).exists()))):
                raise OrderConflict("Only delivery dates and tracking can change after receipt or line cancellation. Cancelled orders cannot be edited.")
            if "project_id" in payload and "lines" not in payload and row.lines.filter(bom_item__isnull=False).exists():
                raise ValidationError({"project_id": "Submit the linked BOM requirements with a changed project."})
            _order_values(row, payload)
            row.save()
            if "lines" in payload:
                _set_lines(row, payload["lines"])
            return JsonResponse({"order": _overview(row, detail=True)})
    except (ValidationError, ValueError, IntegrityError) as error:
        return _failure(error)


@login_required
@require_http_methods(["POST"])
def cancel_order(request, order_id):
    denied = _require_permission(request, "core.change_inventoryitem")
    if denied:
        return denied
    try:
        data = _json(request, ("line_id",))
        line_id = data.get("line_id")
        if "line_id" in data and (type(line_id) is not int or not 1 <= line_id < 2**63):
            raise ValidationError("Choose a valid order line.")
        with transaction.atomic():
            row = _load(request.user, order_id, lock=True)
            if row is None:
                return _error("Order not found.", status=404)
            if line_id is not None:
                line = row.lines.filter(pk=line_id).first()
                if line is None:
                    return _error("Order line not found.", status=404)
                if not row.cancelled_at and not line.cancelled_at:
                    received = line.movements.filter(action="receive").aggregate(n=Sum("quantity"))["n"] or 0
                    if received >= line.quantity:
                        raise OrderConflict("There is no incoming quantity left to cancel on this line.")
                    line.cancelled_at = timezone.now()
                    line.save(update_fields=["cancelled_at"])
                    row.save(update_fields=["updated_at"])
            elif not row.cancelled_at:
                summary = _overview(row)
                if not summary["incoming_quantity"]:
                    if summary["state"] != "cancelled":
                        raise OrderConflict("There is no incoming quantity left to cancel.")
                else:
                    row.cancelled_at = timezone.now()
                    row.save(update_fields=["cancelled_at", "updated_at"])
            return JsonResponse({"order": _overview(row, detail=True)})
    except (ValidationError, ValueError, IntegrityError) as error:
        return _failure(error)


def _eligible_stock(line, inventory):
    return inventory.item_type == line.item_type and inventory.status == "available" and (
        inventory.board_id == line.board_id and inventory.component_id == line.component_id
    ) and (line.board_id or line.component_id or inventory.custom_name.casefold() == line.name.casefold())


def _receipt_delta(move, owner, line, inventory_id, location):
    if inventory_id:
        target = InventoryItem.objects.select_for_update().filter(owner=owner, pk=inventory_id).first()
        if (not target or not _eligible_stock(line, target) or target.serial_number or
                target.project_id or target.quantity <= 1 or target.quantity != target.quantity.to_integral_value()):
            raise ValidationError({"inventory_id": "Choose compatible, unassigned grouped stock at that location, or receive as new items."})
        before = target.quantity
        target.quantity += move.quantity
        target.full_clean()
        target.save(update_fields=["quantity", "updated_at"])
        _history(target, owner, "Stock received", before, move)
        PurchaseStockDelta.objects.create(movement=move, inventory=target, inventory_label=target.inventory_id, quantity=move.quantity)
        return

    # Serialise generated ID assignment among order receivers. The inventory
    # uniqueness constraint still guards simultaneous non-order stock creation.
    get_user_model().objects.select_for_update().only("pk").get(pk=owner.pk)
    for _ in range(move.quantity):
        target = InventoryItem(owner=owner, item_type=line.item_type,
                               inventory_id=_next_inventory_id(owner, line.item_type),
                               board=line.board, component=line.component,
                               custom_name=line.name if not (line.board_id or line.component_id) else "",
                               quantity=1, status="available", location=location,
                               purchase_price=line.unit_price.quantize(Decimal("0.01")),
                               currency=move.order.currency, supplier=move.order.supplier, purchased_on=move.order.ordered_on)
        target.full_clean()
        target.save()
        _record_inventory_history(target, owner, created=True)
        PurchaseStockDelta.objects.create(movement=move, inventory=target, inventory_label=target.inventory_id, quantity=1)


def _history(target, owner, label, before, move):
    target.history.create(changed_by=owner, event_type="updated", summary=label, changes={
        "quantity": {"before": str(before), "after": str(target.quantity)},
        "purchase_order": str(move.order_id), "purchase_movement": move.pk,
    })


def _return_delta(move, owner, line, receipt_delta_id):
    receipt = PurchaseStockDelta.objects.filter(pk=receipt_delta_id, movement__line=line,
                                              movement__order=move.order, movement__action="receive").first()
    if not receipt or not receipt.inventory_id:
        raise ValidationError({"receipt_delta_id": "Choose an existing inventory item from this order line's receipts."})
    stock = InventoryItem.objects.select_for_update().filter(pk=receipt.inventory_id, owner=owner).first()
    if not stock or not _eligible_stock(line, stock) or stock.project_id:
        raise OrderConflict("This received stock is not available for return.")
    returned = receipt.returns.aggregate(n=Sum("quantity"))["n"] or 0
    allocated = stock.bom_allocations.aggregate(n=Sum("quantity"))["n"] or Decimal("0")
    if move.occurred_on < receipt.movement.occurred_on:
        raise ValidationError("The return cannot precede the receipt.")
    if move.quantity > receipt.quantity - returned or move.quantity > stock.quantity - allocated:
        raise OrderConflict("The return exceeds the unreturned, unallocated stock for this receipt.")
    before = stock.quantity
    stock.quantity -= move.quantity
    if stock.quantity == 0:
        stock.status = "retired"
    stock.full_clean()
    stock.save(update_fields=["quantity", "status", "updated_at"])
    _history(stock, owner, "Stock returned to supplier", before, move)
    PurchaseStockDelta.objects.create(movement=move, inventory=stock, inventory_label=stock.inventory_id,
                                      quantity=move.quantity, receipt_delta=receipt)


@login_required
@require_http_methods(["POST"])
def move_stock(request, order_id):
    try:
        data = _json(request, ("action", "request_id", "line_id", "quantity", "date", "inventory_id", "location", "receipt_delta_id"))
        action = data.get("action")
        if action not in ("receive", "return"):
            raise ValidationError("Choose receive or return.")
        request_id = _uuid(data.get("request_id"), "request_id")
        quantity = _quantity(data, "quantity", receiving=action == "receive")
        line_id = data.get("line_id")
        if type(line_id) is not int or not 1 <= line_id < 2**63:
            raise ValidationError("Choose a valid order line.")
        if action == "return":
            delta_id = data.get("receipt_delta_id")
            if type(delta_id) is not int or not 1 <= delta_id < 2**63 or "inventory_id" in data or "location" in data:
                raise ValidationError("Choose an existing receipt item for the return.")
            inventory_id, location = None, ""
        else:
            if "receipt_delta_id" in data or (data.get("inventory_id") and data.get("location")):
                raise ValidationError("Choose either existing stock or new inventory, not both.")
            delta_id = None
            inventory_id = _uuid(data["inventory_id"], "inventory_id") if data.get("inventory_id") else None
            location = _text(data, "location")
        denied = _require_permission(request, "core.add_inventoryitem" if action == "receive" and not inventory_id else "core.change_inventoryitem")
        if denied:
            return denied
        requested_date = _parse_date(data.get("date"), "date")
        fingerprint = hashlib.sha256(json.dumps(
            [action, line_id, quantity, str(requested_date), str(inventory_id), location, delta_id], separators=(",", ":")
        ).encode()).hexdigest()
        with transaction.atomic():
            order = _load(request.user, order_id, lock=True)
            if order is None:
                return _error("Order not found.", status=404)
            previous = PurchaseMovement.objects.filter(order=order, request_id=request_id).first()
            if previous:
                if previous.fingerprint != fingerprint:
                    raise OrderConflict("This request ID already belongs to a different inventory operation.")
                return JsonResponse({"movement": _movement(previous), "order": _overview(order, detail=True), "replayed": True})
            line = order.lines.filter(pk=line_id).first()
            if line is None:
                return _error("Order line not found.", status=404)
            if ((line.item_type == "board" and not line.board_id) or
                    (line.item_type == "component" and not line.component_id)):
                raise OrderConflict("The selected catalogue item is no longer available.")
            date = requested_date or timezone.localdate()
            if not order.ordered_on <= date <= timezone.localdate():
                raise ValidationError("Receipt or return date must be between the order date and today.")
            if action == "receive":
                received = line.movements.filter(action="receive").aggregate(n=Sum("quantity"))["n"] or 0
                if order.cancelled_at or line.cancelled_at or quantity > line.quantity - received:
                    raise OrderConflict("This line has less incoming quantity available to receive.")
            movement = PurchaseMovement.objects.create(order=order, line=line, action=action, quantity=quantity,
                                                       request_id=request_id, fingerprint=fingerprint, occurred_on=date)
            if action == "receive":
                _receipt_delta(movement, request.user, line, inventory_id, location)
            else:
                _return_delta(movement, request.user, line, delta_id)
            order.save(update_fields=["updated_at"])
            return JsonResponse({"movement": _movement(movement), "order": _overview(order, detail=True)}, status=201)
    except (ValidationError, ValueError, IntegrityError) as error:
        return _failure(error)
