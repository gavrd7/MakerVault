"""Durable outbox. No outbound I/O in printer control, authentication or API handlers."""
from datetime import timedelta
from hashlib import sha256
from zoneinfo import ZoneInfo

from allauth.account.signals import password_changed, password_reset
from django.contrib.auth.signals import user_logged_in
from django.db import transaction
from django.core.cache import cache
from django.dispatch import receiver
from django.db.models.signals import post_delete, post_save
from django.utils import timezone

from . import notification_channels as channels
from .models import (BOMAllocation, BOMItem, InventoryItem, Notification, NotificationPreferences,
                     PrinterConnection, PrintJob, PrintMaterialUsage, Project, PurchaseMovement,
                     PurchaseOrder, PurchaseOrderLine, Spool, UserStorageProfile)
from .notification_stream import changed
from .notification_events import LABELS, PRINTER_ALERTS, observations, printer_observations, selected


def enqueue(prefs, event, detail, now, *, channel=None):
    targets = [channel] if channel else prefs.options.get("channels", [])
    external = {name: "pending" for name in targets if name != "inbox"}
    message = "MakerVault test notification" if event in {"test", "provider_test"} else LABELS[event]
    if detail:
        message += " · " + str(detail)
    row = Notification.objects.create(
        owner=prefs.owner, event=event, message=message[:400], unread="inbox" in targets,
        deliveries=external, next_attempt=now if external else None)
    if external:
        from .tasks import deliver_notification
        # The minute sweep still owns recovery if publishing fails or the worker stops.
        transaction.on_commit(lambda: deliver_notification.apply_async(args=(row.pk,), retry=False,
                                                                       ignore_result=True), robust=True)
    changed(row.owner_id)
    return row


def identity(event, key):
    return sha256(f"{event}:{key}".encode()).hexdigest()


@transaction.atomic
def record_printer_state(printer_id):
    # Serialise adapters for the same owner and share identities with the periodic scan.
    prefs = NotificationPreferences.objects.select_for_update(of=("self",)).filter(
        owner__makervault_printers__pk=printer_id, owner__is_active=True,
        enabled_since__isnull=False).first()
    if not prefs or not prefs.options.get("channels") or not selected(prefs) & PRINTER_ALERTS:
        return
    now = timezone.now()
    current = {event: detail for event, _, detail in printer_observations(prefs, now, printer_id)}
    previous = prefs.observed.copy()
    for event in PRINTER_ALERTS & selected(prefs):
        key = identity(event, printer_id)
        if event in current:
            if key not in previous:
                enqueue(prefs, event, current[event], now)
            prefs.observed[key] = event
        else:
            prefs.observed.pop(key, None)
    if previous != prefs.observed:
        prefs.save(update_fields=["observed"])


@receiver(post_save, sender=PrinterConnection)
def snapshot_saved(sender, instance, raw, update_fields, **kwargs):
    if not raw and (update_fields is None or "last_snapshot" in update_fields):
        printer_id = instance.printer_id
        transaction.on_commit(lambda: record_printer_state(printer_id), robust=True)


# Recheck only affected conditions. In particular, stock edits must never wait
# for the remote version catalogue, nor clear unrelated deduplication keys.
SOURCES = {
    PrintJob: {"print_completed", "print_failed", "maintenance", "insufficient"},
    PrintMaterialUsage: {"insufficient"},
    Spool: {"dry", "filament", "insufficient"},
    InventoryItem: {"stock", "ready"},
    BOMAllocation: {"stock", "ready"},
    BOMItem: {"ready"},
    Project: {"ready", "upcoming", "overdue"},
    PurchaseOrder: {"delivery"},
    PurchaseOrderLine: {"delivery"},
    PurchaseMovement: {"delivery"},
    UserStorageProfile: {"quota"},
}


def request_scan(owner_id, events):
    from .tasks import scan_notifications
    prefs = NotificationPreferences.objects.select_related("owner").filter(
        owner_id=owner_id, enabled_since__isnull=False, owner__is_active=True).first()
    if not prefs or not prefs.options.get("channels") or not selected(prefs) & events:
        return
    names = sorted(events)
    key = scan_key(prefs.pk, names)
    if cache.add(key, True, timeout=60):
        scan_notifications.apply_async(args=(prefs.pk, names), retry=False, ignore_result=True)


def scan_key(pk, names):
    return f"notification-scan:{pk}:" + ",".join(names)


def source_changed(sender, instance, raw=False, update_fields=None, **kwargs):
    if raw or (sender is PrintJob and instance.status == "printing" and update_fields
               and "status" not in update_fields):
        return

    def schedule():
        if sender is UserStorageProfile:
            owner = instance.user_id
        elif sender is PrintMaterialUsage:
            owner = PrintJob.objects.filter(pk=instance.print_job_id).values_list("owner_id", flat=True).first()
        elif sender in (PurchaseMovement, PurchaseOrderLine):
            owner = PurchaseOrder.objects.filter(pk=instance.order_id).values_list("owner_id", flat=True).first()
        elif sender is BOMItem:
            owner = Project.objects.filter(pk=instance.project_id).values_list("owner_id", flat=True).first()
        elif sender is BOMAllocation:
            owner = BOMItem.objects.filter(pk=instance.bom_item_id).values_list("project__owner_id", flat=True).first()
        else:
            owner = instance.owner_id
        if owner:
            request_scan(owner, SOURCES[sender])

    transaction.on_commit(schedule, robust=True)


for source in SOURCES:
    post_save.connect(source_changed, sender=source)
    post_delete.connect(source_changed, sender=source)


def scan(pk, events=None):
    prefs = NotificationPreferences.objects.select_related("owner").filter(
        pk=pk, owner__is_active=True, enabled_since__isnull=False).first()
    if not prefs or not prefs.options.get("channels"):
        return
    now = timezone.now()
    enabled = selected(prefs)
    scope = enabled if events is None else enabled & events
    if not scope:
        return
    current = {}
    unavailable = set()
    for event, key, detail in observations(prefs, now, scope):
        if event in scope:
            if key is None:
                unavailable.add(event)
            else:
                current[identity(event, key)] = (event, detail)
    with transaction.atomic():
        locked = NotificationPreferences.objects.select_for_update().filter(pk=pk).first()
        if (not locked or locked.enabled_since != prefs.enabled_since or (events is None and locked.observed != prefs.observed)
                or locked.options != prefs.options or locked.time_zone != prefs.time_zone or selected(locked) != enabled):
            return
        if events is None:
            for event, key, detail in printer_observations(locked, timezone.now()):
                if event in enabled:
                    current[identity(event, key)] = (event, detail)
        else:
            before = {k for k, v in prefs.observed.items() if v in scope}
            if before != {k for k, v in locked.observed.items() if v in scope}:
                return
        fresh = [value for key, value in current.items() if key not in locked.observed]
        # Bound initial floods, especially when enabling reminders on an existing instance.
        for event in enabled:
            details = [detail for name, detail in fresh if event == name]
            if len(details) > 3:
                details = [f"{len(details)} items"]
            for detail in details:
                enqueue(locked, event, detail, now)
        observed = {key: value[0] for key, value in current.items()}
        observed.update({key: event for key, event in locked.observed.items() if event in unavailable
                         or (events is not None and event not in scope)})
        if observed != locked.observed:
            locked.observed = observed
            locked.save(update_fields=["observed"])


def quiet(prefs, now):
    start, end = prefs.options.get("start"), prefs.options.get("end")
    if not start or not end:
        return False
    local = timezone.localtime(now, ZoneInfo(prefs.time_zone)).strftime("%H:%M")
    return start <= local < end if start < end else local >= start or local < end


def deliver(pk):
    now = timezone.now()
    with transaction.atomic():
        row = Notification.objects.select_for_update().filter(pk=pk, next_attempt__lte=now).first()
        if not row:
            return
        prefs = NotificationPreferences.objects.select_related("owner").filter(owner=row.owner, owner__is_active=True).first()
        direct = row.event == "provider_test"
        if (not prefs or (direct and now - row.created >= timedelta(minutes=10))
                or (not direct and (not prefs.enabled_since or row.created < prefs.enabled_since
                                    or (row.event != "test" and row.event not in selected(prefs))))):
            row.next_attempt = None
            row.deliveries = {k: "cancelled" if v == "pending" else v for k, v in row.deliveries.items()}
            row.save()
            changed(row.owner_id)
            return
        if not direct and row.event != "test" and quiet(prefs, now):
            row.next_attempt = now + timedelta(minutes=1)
            row.save(update_fields=["next_attempt"])
            return
        row.attempts += 1
        row.next_attempt = now + timedelta(minutes=10)
        row.save(update_fields=["attempts", "next_attempt"])
    for name, status in row.deliveries.items():
        if status != "pending":
            continue
        reason = ""
        if not direct and name not in prefs.options.get("channels", []):
            row.deliveries[name] = "cancelled"
        else:
            try:
                if direct and name == "push":
                    prefs.subscription = cache.get(f"notification-push-test-{pk}") or ""
                ok = row.attempts <= 4 and channels.send(prefs, name, row.message)
            except channels.ProviderRejected as exc:
                reason = f"HTTP {exc.status}"
                ok = False
            except OSError:
                reason = "Check connection and TLS certificate"
                ok = False
            except Exception:
                ok = False
            row.deliveries[name] = "sent" if ok else "failed" if direct or row.attempts >= 4 else "pending"
        # A provider can be changed while another channel is sending.
        # Never overwrite a cancellation with a stale copy of the whole outbox.
        with transaction.atomic():
            latest = Notification.objects.select_for_update().filter(pk=pk).first()
            if latest is None:
                return
            if latest.deliveries.get(name) == "pending":
                latest.deliveries[name] = row.deliveries[name]
                fields = ["deliveries"]
                if direct and reason:
                    latest.message = f"{latest.message} · {reason}"[:400]
                    fields.append("message")
                latest.save(update_fields=fields)
                changed(latest.owner_id)
            row.deliveries.update(latest.deliveries)
    retry = "pending" in row.deliveries.values()
    due = timezone.now() + timedelta(minutes=4 ** (row.attempts - 1)) if retry else None
    Notification.objects.filter(pk=pk).update(next_attempt=due)


def account_event(user, event):
    prefs = NotificationPreferences.objects.filter(owner=user, owner__is_active=True).first()
    if prefs and event in selected(prefs) and prefs.options.get("channels"):
        enqueue(prefs, event, "", timezone.now())


@receiver(user_logged_in)
def login_notice(sender, user, **kwargs):
    transaction.on_commit(lambda: account_event(user, "login"), robust=True)


@receiver(password_reset)
@receiver(password_changed)
def password_notice(sender, user, **kwargs):
    transaction.on_commit(lambda: account_event(user, "security"), robust=True)
