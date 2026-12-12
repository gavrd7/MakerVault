"""Session-only preferences, test queue and inbox."""
import json
import os
import re
from datetime import timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo, available_timezones

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from . import notification_channels as channels
from .models import Notification, NotificationPreferences, Project
from .notification_events import ADMIN, GROUPS, LABELS, BASE as EVENTS
from .notifications import enqueue


@lru_cache(maxsize=1)
def zones():
    return sorted(available_timezones())


def deadline_counts(prefs):
    today = timezone.localdate(timezone=ZoneInfo(prefs.time_zone))
    filters = {}
    if prefs.upcoming:
        filters["upcoming"] = Count("pk", filter=Q(due_date__range=(today, today + timedelta(days=1))))
    if prefs.overdue:
        filters["overdue"] = Count("pk", filter=Q(due_date__lt=today))
    if not filters:
        return {}
    return Project.objects.filter(owner=prefs.owner).exclude(
        status__in=("complete", "archived")
    ).aggregate(**filters)


DEFAULTS = dict(channels=[], events=[], start="", end="", hours=500, units=2, grams=100)


def save_options(prefs, options, subscription):
    if not isinstance(options, dict) or set(options) != set(DEFAULTS):
        raise ValueError
    for name, choices in (("channels", channels.available(prefs)),
                          ("events", set(LABELS) - set(EVENTS) - (set() if prefs.owner.is_superuser else ADMIN))):
        items = options[name]
        if not isinstance(items, list) or any(not isinstance(x, str) or x not in choices for x in items):
            raise ValueError
    for name in ("hours", "units", "grams"):
        if type(options[name]) is not int or not 1 <= options[name] <= 100000:
            raise ValueError
    start, end = options["start"], options["end"]
    if any(not isinstance(value, str) or (value and not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value))
           for value in (start, end)) or bool(start) != bool(end) or (start and start == end):
        raise ValueError
    if "push" not in options["channels"]:
        prefs.subscription = ""
    elif subscription:
        prefs.subscription = channels.encrypt_subscription(prefs.owner, subscription)
    elif not prefs.subscription:
        raise ValueError
    prefs.options = options
    prefs.enabled_since = (prefs.enabled_since or timezone.now()) if options["channels"] else None
    if not prefs.enabled_since:
        prefs.observed = {}


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def preferences(request):
    query = NotificationPreferences.objects.filter(owner=request.user)
    if request.method == "POST":
        # Serialise first-time saves as well as updates and test requests.
        get_user_model().objects.select_for_update().get(pk=request.user.pk)
        query = query.select_for_update()
    prefs = query.first() or NotificationPreferences(owner=request.user, time_zone=settings.TIME_ZONE)
    if request.method == "POST":
        try:
            data = json.loads(request.body)
            if data == {"action": "test"}:
                now = timezone.now()
                if not prefs.options.get("channels"):
                    raise ValueError
                if prefs.last_test and now - prefs.last_test < timedelta(minutes=1):
                    return JsonResponse({"error": "Wait a minute before testing again."}, status=429)
                enqueue(prefs, "test", "", now)
                prefs.last_test = now
                prefs.save(update_fields=["last_test"])
                return JsonResponse({"queued": True})
            if not isinstance(data, dict):
                raise ValueError
            options = data.pop("options", DEFAULTS)
            subscription = data.pop("subscription", None)
            if (set(data) != {*EVENTS, "time_zone"} or any(type(data[key]) is not bool for key in EVENTS)
                    or data["time_zone"] not in zones()):
                raise ValueError
            save_options(prefs, options, subscription)
            for key, value in data.items():
                setattr(prefs, key, value)
            prefs.save()
        except (ValueError, RecursionError):
            return JsonResponse({"error": "Check channels, quiet hours and notification preferences."}, status=400)
    return JsonResponse({
        "preferences": {key: getattr(prefs, key) for key in (*EVENTS, "time_zone")},
        "options": prefs.options or DEFAULTS,
        "groups": {title: {k: v for k, v in group.items() if request.user.is_superuser or k not in ADMIN}
                   for title, group in GROUPS.items()},
        "channels": channels.CHANNELS, "available": channels.available(prefs),
        "public_key": os.getenv("MAKERVAULT_VAPID_PUBLIC", ""),
        "time_zones": zones(), "preview": deadline_counts(prefs),
    })


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def inbox(request):
    rows = Notification.objects.filter(owner=request.user)
    if request.method == "POST":
        try:
            through = json.loads(request.body)["through"]
            if type(through) is not int or not 0 < through < 2**63:
                raise ValueError
        except (KeyError, TypeError, ValueError, RecursionError):
            return JsonResponse({"error": "Invalid notification."}, status=400)
        rows.filter(pk__lte=through, unread=True).update(unread=False)
    return JsonResponse({"unread": rows.filter(unread=True).count(),
                         "items": list(rows.values("id", "message", "created", "deliveries", "unread")[:50])
                         if "count" not in request.GET else []})


def push_worker(request):
    return HttpResponse("""
self.addEventListener("push", event => {
  event.waitUntil(self.registration.showNotification("MakerVault", {body: "New MakerVault notification"}));
});
self.addEventListener("notificationclick", event => {
  event.notification.close();
  event.waitUntil(clients.openWindow("/"));
});
""", content_type="application/javascript")
