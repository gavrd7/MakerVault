"""Conservative, entirely local catalogue comparisons for physical BOM stock."""
from decimal import Decimal
import re

from django.db.models import Q, Sum

from .models import InventoryItem

# Exact comparisons are intentional: ratings, ranges and electrical units can
# describe different conditions. Never infer that one rating can replace another.
COMMON_FIELDS = {
    "package": ("package", "package_type"),
    "footprint": ("footprint", "pcb_footprint", "form_factor"),
    "operating voltage": ("operating_voltage", "supply_voltage", "voltage", "input_voltage"),
    "voltage rating": ("voltage_rating", "rated_voltage"),
    "current rating": ("current_rating", "rated_current", "current"),
    "power rating": ("power_rating", "rated_power", "power"),
    "interface": ("interface", "protocol"),
    "pin count": ("pin_count", "pins"),
    "value": ("value", "resistance", "capacitance", "inductance"),
    "type": ("type", "component_type"),
}


def _normalise(value, *, case_sensitive=False):
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return ""
    value = re.sub(r"\s+", "", str(value))
    return "" if value.casefold() in {"", "-", "na", "n/a", "unknown", "unspecified"} else (value if case_sensitive else value.casefold())


def _specs(record):
    raw = record.specifications if isinstance(record.specifications, dict) else {}
    keys = {re.sub(r"[^a-z0-9]+", "_", key.casefold()).strip("_"): value for key, value in raw.items()}
    output = {}
    for label, aliases in COMMON_FIELDS.items():
        case_sensitive = label in {"operating voltage", "voltage rating", "current rating", "power rating", "value"}
        matches = {_normalise(keys.get(key), case_sensitive=case_sensitive) for key in aliases} - {""}
        # Conflicting aliases are ambiguous, not evidence.
        if len(matches) == 1:
            output[label] = matches.pop()
    return output


def _comparison(item, stock):
    if item.board_id:
        first, second = item.board, stock.board
        if not second or stock.component_id or first.pk == second.pk:
            return None
        left, right = _specs(first), _specs(second)
        for record, fields in ((first, left), (second, right)):
            fields.update({label: value for label, value in {
                "MCU": _normalise(record.mcu), "architecture": _normalise(record.architecture),
                "GPIO count": _normalise(record.gpio_count), "USB connector": _normalise(record.usb_connector)
            }.items() if value})
        essential = {"MCU", "footprint", "GPIO count", "operating voltage"}
        related = bool(first.family and _normalise(first.family) == _normalise(second.family))
    else:
        first, second = item.component, stock.component
        if (not first or not second or stock.board_id or first.pk == second.pk
                or first.category_id is None or first.category_id != second.category_id):
            return None
        left, right = _specs(first), _specs(second)
        essential = {"package", "footprint", "value", "voltage rating", "current rating"}
        related = False

    comparable = left.keys() & right.keys()
    if any(left[field] != right[field] for field in comparable):
        return None
    if not related and not comparable:
        return None
    missing = sorted(essential - comparable)
    return {
        "classification": "review" if missing else "catalogue_match",
        "matched_fields": sorted(comparable),
        "unverified_fields": missing,
        # Keep the compared values as part of the confirmation and audit.
        "compared_values": {key: left[key] for key in sorted(comparable)},
    }


def _kind(item):
    return "board" if item.board_id and not item.component_id else (
        "component" if item.component_id and not item.board_id else None
    )


def _stock(item, owner):
    kind = _kind(item)
    if not kind or item.unit.strip().casefold() != "item":
        return InventoryItem.objects.none()
    return InventoryItem.objects.filter(
        owner=owner, item_type=kind, status="available", quantity__gt=0,
        **{f"{kind}__isnull": False},
    ).filter(Q(project_id=None) | Q(project_id=item.project_id))


def _available(stock, allocated):
    return max(Decimal("0"), (stock.quantity or Decimal("0")) - (allocated or Decimal("0")))


def _candidate(item, stock, available):
    evidence = _comparison(item, stock)
    if not evidence or available <= 0:
        return None
    return {
        "inventory_item_id": str(stock.pk), "inventory_id": stock.inventory_id,
        "kind": stock.item_type, "catalogue_id": str(stock.board_id or stock.component_id),
        "name": str(stock.board or stock.component), "location": stock.location,
        "available": str(available), "covers_requirement": available >= item.quantity,
        "stock_revision": stock.updated_at.isoformat(), **evidence,
    }


def candidates(item, owner):
    rows = _stock(item, owner).select_related("board__manufacturer", "component").annotate(
        allocated=Sum("bom_allocations__quantity"),
    ).order_by("inventory_id", "pk")
    matches = []
    for stock in rows.iterator(chunk_size=200):
        candidate = _candidate(item, stock, _available(stock, stock.allocated))
        if candidate:
            matches.append(candidate)
    return sorted(matches, key=lambda candidate: (
        candidate["classification"] != "catalogue_match", not candidate["covers_requirement"],
        candidate["name"].casefold(), candidate["inventory_id"], candidate["inventory_item_id"],
    ))


def locked_candidate(item, owner, stock_id):
    stock = _stock(item, owner).select_for_update().filter(pk=stock_id).first()
    if not stock:
        return None
    allocated = stock.bom_allocations.aggregate(total=Sum("quantity"))["total"]
    return _candidate(item, stock, _available(stock, allocated))


def requirement_snapshot(item):
    return {
        "kind": _kind(item), "catalogue_id": str(item.board_id or item.component_id or ""),
        "catalogue_name": str(item.board or item.component or ""),
        "custom_name": item.custom_name, "quantity": str(item.quantity),
        "unit": item.unit, "unit_cost": str(item.unit_cost) if item.unit_cost is not None else None,
        "currency": item.currency, "notes": item.notes,
    }
