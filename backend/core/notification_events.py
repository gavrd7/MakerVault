"""Read-only observations. A continuing condition has the same key until it clears."""
from collections import defaultdict
from datetime import timedelta
import re
from zoneinfo import ZoneInfo

from django.core.cache import cache
from django.db.models import Sum
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .models import (ConnectedDevice, InventoryItem, PrinterConnection, PrintJob,
                     PrintMaterialUsage, Project, PurchaseOrder, Spool)

GROUPS = {
    "3D Printing": {
        "print_completed": "Print completed", "print_failed": "Print failed",
        "paused": "Printer paused", "printer_error": "Printer error",
        "runout": "Filament runout", "insufficient": "Insufficient filament for a planned print",
        "maintenance": "Printer maintenance interval reached",
    },
    "Projects & Inventory": {
        "upcoming": "Project due today or tomorrow", "overdue": "Project overdue",
        "delivery": "Delivery overdue", "ready": "Components available for project",
        "stock": "Low catalogue stock", "filament": "Low filament weight",
    },
    "Workshop & Devices": {"dry": "Filament drying completed", "offline": "Device inactive for 24 hours"},
    "System & Security": {
        "backup": "Backup failed", "update": "MakerVault update available",
        "engine": "Slicer update available", "quota": "Storage at 80% or above",
        "login": "New sign-in", "security": "Account password changed",
    },
}
LABELS = {k: v for group in GROUPS.values() for k, v in group.items()}
ADMIN = {"backup", "update", "engine"}
BASE = ("print_completed", "print_failed", "upcoming", "overdue")


def selected(prefs):
    names = set(prefs.options.get("events", [])) | {k for k in BASE if getattr(prefs, k)}
    return names if prefs.owner.is_superuser else names - ADMIN


def catalogue(user, names):
    stock = defaultdict(int)
    rows = InventoryItem.objects.filter(owner=user, item_type__in=["component", "board"]).exclude(status="retired").select_related("board", "component")
    for item in rows.annotate(allocated=Sum("bom_allocations__quantity")):
        if item.component_id or item.board_id:
            key = (item.component_id, item.board_id, item.project_id)
            names[key[:2]] = str(item.component or item.board)
            stock.setdefault((*key[:2], None), 0)
            if item.status == "available":
                stock[key] += max(0, item.quantity - (item.allocated or 0))
    return stock


def ready(project, stock):
    needs = defaultdict(int)
    for item in project.bom_items.annotate(allocated=Sum("allocations__quantity")):
        if not (item.component_id or item.board_id) or item.unit.strip().lower() != "item":
            return False
        needs[item.component_id, item.board_id] += max(0, item.quantity - (item.allocated or 0))
    return bool(needs) and all(stock.get((*key, None), 0) + stock.get((*key, project.pk), 0) >= qty
                               for key, qty in needs.items())


def versions(kind):
    # Only opted-in administrators trigger checks. Cache successes and back off on failure.
    key = "mv-notifications-release-" + kind
    result = cache.get(key)
    if result is not None:
        return result

    def number(value):
        return tuple(map(int, value.lstrip("v").split("."))) if re.fullmatch(r"v?\d+(?:\.\d+)+", value) else ()

    result = []
    try:
        if kind == "update":
            import requests
            from makervault.version import VERSION
            response = requests.get("https://api.github.com/repos/gavrd7/MakerVault/releases/latest",
                                    timeout=5, allow_redirects=False)
            response.raise_for_status()
            tag = response.json()["tag_name"]
            if number(tag) > number(VERSION):
                result.append(tag)
        else:
            from .slicer_engine_installer_client import installer_request
            installed = installer_request("GET", "/status").get("installed_versions", {})
            catalogue_data = installer_request("GET", "/catalog")
            if catalogue_data.get("status") in {"refreshing", "unavailable"}:
                cache.set(key, False, 60)
                return False
            releases = catalogue_data["releases"]
            for engine, entries in installed.items():
                current = max((number(row["version"]) for row in entries), default=())
                latest = max((number(row["version"]) for row in releases if row["engine"] == engine), default=())
                if current and latest > current:
                    result.append(engine + " " + ".".join(map(str, latest)))
    except Exception:
        cache.set(key, False, 900)
        return False
    cache.set(key, result, 21600)
    return result


PRINTER_ALERTS = {"paused", "printer_error", "runout"}


def printer_observations(prefs, now, printer_id=None):
    enabled, user = selected(prefs), prefs.owner
    if enabled & PRINTER_ALERTS:
        rows = PrinterConnection.objects.filter(printer__owner=user, printer__is_active=True, enabled=True)
        if printer_id:
            rows = rows.filter(printer_id=printer_id)
        for row in rows.select_related("printer"):
            snap = row.last_snapshot or {}
            meta = snap.get("source_metadata") or {}
            state = str(meta.get("activity_state") or snap.get("state") or "").lower()
            for event, match in (("paused", state in {"paused", "pause"}),
                                 ("printer_error", snap.get("state") == "error" or state in {"error", "fault", "shutdown"}),
                                 ("runout", meta.get("filament_runout") is True or state == "filament_runout")):
                if match and row.last_seen_at and row.last_seen_at >= now - timedelta(seconds=max(300, 2 * row.poll_interval_seconds)):
                    yield event, row.printer_id, row.printer.name


def observations(prefs, now, events=None):
    from .purchase_order_api import _overview
    user, options, enabled = prefs.owner, prefs.options, selected(prefs)
    if events is not None:
        enabled &= events
    today = timezone.localtime(now, ZoneInfo(prefs.time_zone)).date()
    since = max(prefs.enabled_since, now - timedelta(days=1))
    if enabled & {"print_completed", "print_failed"}:
        jobs = PrintJob.objects.filter(owner=user, updated_at__gte=since, status__in=["success", "failed"])
        for job in jobs.select_related("printer"):
            event = "print_completed" if job.status == "success" else "print_failed"
            meta = job.settings.get("live_monitor") if isinstance(job.settings, dict) else None
            try:
                finished = parse_datetime(str(meta.get("finished_observed_at"))) if isinstance(meta, dict) else None
            except ValueError:
                continue
            if finished and timezone.is_aware(finished) and since <= finished <= now:
                yield event, job.pk, job.printer.name if job.printer and job.printer.owner_id == user.pk else "Print job"
    if "insufficient" in enabled:
        usage = PrintMaterialUsage.objects.filter(print_job__owner=user, print_job__status="planned", spool__owner=user)
        for line in usage.values("print_job_id", "spool_id", "spool__spool_id", "spool__remaining_weight_g").annotate(
                grams=Sum("used_g") + Sum("waste_g")):
            if line["spool__remaining_weight_g"] is not None and line["grams"] > line["spool__remaining_weight_g"]:
                yield "insufficient", (line["print_job_id"], line["spool_id"]), line["spool__spool_id"]
    if "maintenance" in enabled:
        jobs = PrintJob.objects.filter(owner=user, printer__owner=user, status__in=["success", "failed"])
        for row in jobs.values("printer_id", "printer__name").annotate(minutes=Sum("actual_minutes")):
            interval = (row["minutes"] or 0) // (60 * options["hours"])
            if interval:
                yield "maintenance", (row["printer_id"], interval), row["printer__name"]
    names = {}
    stock = catalogue(user, names) if enabled & {"ready", "stock"} else {}
    if "stock" in enabled:
        for key, qty in stock.items():
            if key[2] is None and qty <= options["units"]:
                yield "stock", key, f"{names[key[:2]]} · {qty} free"
    if enabled & {"upcoming", "overdue", "ready"}:
        for project in Project.objects.filter(owner=user).exclude(status__in=["complete", "archived"]):
            due = project.due_date
            if due and due <= today + timedelta(days=1):
                yield "overdue" if due < today else "upcoming", (project.pk, due), f"{project.name} · {due}"
            if "ready" in enabled and ready(project, stock):
                yield "ready", project.pk, project.name
    if "delivery" in enabled:
        orders = PurchaseOrder.objects.filter(owner=user, expected_on__lt=today, cancelled_at=None)
        for order in orders.prefetch_related("lines", "movements"):
            if _overview(order)["incoming_quantity"]:
                yield "delivery", (order.pk, order.expected_on), order.reference or order.supplier
    if "filament" in enabled:
        for spool in Spool.objects.filter(owner=user, remaining_weight_g__lte=options["grams"]).exclude(status="retired"):
            yield "filament", spool.pk, f"{spool.spool_id} · {spool.remaining_weight_g} g"
    if "dry" in enabled:
        for spool in Spool.objects.filter(owner=user, updated_at__gte=since, last_dried_at__date=timezone.localdate(now)).exclude(status="drying"):
            yield "dry", (spool.pk, spool.last_dried_at), spool.spool_id
    if "offline" in enabled:
        for device in ConnectedDevice.objects.filter(owner=user, revoked_at=None, last_seen_at__lt=now-timedelta(days=1)):
            yield "offline", device.pk, device.name
    if "quota" in enabled:
        from .storage_usage import storage_summary
        summary = storage_summary(user, refresh=False)
        if summary["warning_level"] in {"warning", "critical", "full"}:
            yield "quota", summary["warning_level"], f'{summary["percent_used"]}% used'
    if "backup" in enabled:
        from .backups import list_backups
        for backup in list_backups()[:1]:
            if backup.get("status") in {"failed", "interrupted"}:
                yield "backup", backup["id"], "Check Backups in Settings"
    for event in enabled & {"update", "engine"}:
        releases = versions(event)
        if releases is False:
            yield event, None, None
            continue
        for version in releases:
            yield event, version, version
