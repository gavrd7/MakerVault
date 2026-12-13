"""Session-only preferences, test queue and inbox."""
import json
import re
from datetime import timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo, available_timezones

from cryptography.fernet import InvalidToken
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.core.cache import cache
from django.db.models import Count, Q
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from . import notification_channels as channels
from .models import Notification, NotificationPreferences, NotificationPushKey, Project
from .notification_events import ADMIN, GROUPS, LABELS, BASE as EVENTS
from .notifications import enqueue
from .notification_stream import changed
from . import notification_providers as providers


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


def cancel_pending(prefs, disabled):
    if disabled:
        # Do not forward old queued messages to a replacement destination.
        pending = Notification.objects.select_for_update().filter(owner=prefs.owner, next_attempt__isnull=False)
        for row in pending:
            if row.deliveries.keys() & disabled:
                for name in disabled:
                    if row.deliveries.get(name) == "pending":
                        row.deliveries[name] = "cancelled"
                if "pending" not in row.deliveries.values():
                    row.next_attempt = None
                row.save(update_fields=["deliveries", "next_attempt"])


def remove_channel(prefs, name):
    prefs.options = {**DEFAULTS, **prefs.options}
    prefs.options["channels"] = [k for k in prefs.options.get("channels", []) if k != name]
    if not prefs.options["channels"]:
        prefs.enabled_since = None
        prefs.observed = {}
    if name == "push":
        prefs.subscription = ""
    prefs.save()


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
    disabled = set(prefs.options.get("channels", [])) - set(options["channels"])
    cancel_pending(prefs, disabled)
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
            if isinstance(data, dict) and data.get("action") in ("assign_email", "remove_email"):
                remove = data["action"] == "remove_email"
                address = data.get("email")
                if not remove and (not isinstance(address, str) or not address or len(address) > 254
                                   or not channels.verified_addresses(request.user).filter(email=address).exists()):
                    return JsonResponse({"error": "Choose a verified email address on your account."}, status=400)
                if prefs.pk:
                    cancel_pending(prefs, {"email"})
                prefs.notification_email = "" if remove else address
                if remove:
                    remove_channel(prefs, "email")
                else:
                    prefs.save()
                return JsonResponse({"saved": True})
            if isinstance(data, dict) and data.get("action") == "provider_test":
                name = data.get("channel")
                if name not in channels.available(prefs):
                    raise ValueError
                now = timezone.now()
                recent = Notification.objects.filter(owner=request.user, created__gte=now-timedelta(minutes=1),
                                                     event__in=["test", "provider_test"])
                if recent.filter(deliveries__has_key=name).exists():
                    return JsonResponse({"error": "Wait a minute before testing this provider again."}, status=429)
                if name == "inbox":
                    raise ValueError
                if name == "push":
                    encrypted = channels.encrypt_subscription(request.user, data.get("subscription"))
                if not prefs.pk:
                    prefs.save()
                row = enqueue(prefs, "provider_test", channels.CHANNELS[name], now, channel=name)
                if name == "push":
                    cache.set(f"notification-push-test-{row.pk}", encrypted, 600)
                prefs.last_test = now
                prefs.save(update_fields=["last_test"])
                return JsonResponse({"queued": True, "id": row.pk})
            if isinstance(data, dict) and data.get("action") == "test":
                channel = data.get("channel")
                if channel is not None and (channel not in prefs.options.get("channels", [])
                                            or channel not in channels.available(prefs)):
                    raise ValueError
                now = timezone.now()
                if not prefs.options.get("channels"):
                    raise ValueError
                if prefs.last_test and now - prefs.last_test < timedelta(minutes=1):
                    return JsonResponse({"error": "Wait a minute before testing again."}, status=429)
                enqueue(prefs, "test", "", now, channel=channel)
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
        "public_key": providers.push_public(),
        "can_configure": request.user.is_superuser,
        "push_environment": any(providers.push_environment().values()),
        "notification_email": channels.destination_email(prefs),
        "verified_emails": list(channels.verified_addresses(request.user).values_list("email", flat=True)),
        "saved_routes": saved_route_names(prefs),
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
        changed(request.user.pk)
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

def saved_route_names(prefs):
    try:
        return list(providers.stored_routes(prefs))
    except InvalidToken:
        return []


@login_required
@never_cache
@require_http_methods(["POST"])
@transaction.atomic
def provider_settings(request):
    if not request.user.is_superuser:
        return JsonResponse({"error": "Administrator access required."}, status=403)
    try:
        data = json.loads(request.body)
        if not isinstance(data, dict):
            raise ValueError
        action, name = data.get("action"), data.get("provider")
        if action == "push":
            providers.provision_push(data.get("contact"))
        elif name == "push" and not any(providers.push_environment().values()):
            if action == "edit":
                return JsonResponse({"contact": providers.push_credentials()[1].removeprefix("mailto:")})
            if action == "save":
                providers.provision_push(data.get("contact"), edit=True)
            elif action == "remove" and data.get("confirm_instance") is True:
                key = NotificationPushKey.objects.select_for_update().get(pk=1)
                pending = Notification.objects.filter(next_attempt__isnull=False, deliveries__push="pending")
                affected = NotificationPreferences.objects.filter(~Q(subscription="") | Q(owner_id__in=pending.values("owner_id")))
                for prefs in affected.select_for_update().order_by("pk"):
                    cancel_pending(prefs, {"push"})
                    remove_channel(prefs, "push")
                key.delete()
            else:
                raise ValueError
        elif name in providers.HTTP_PROVIDERS and action in ("edit", "save", "remove"):
            get_user_model().objects.select_for_update().get(pk=request.user.pk)
            prefs, _ = NotificationPreferences.objects.select_for_update().get_or_create(
                owner=request.user, defaults={"time_zone": settings.TIME_ZONE})
            if action == "edit":
                route = providers.stored_routes(prefs).get(name)
                if not route:
                    raise ValueError
                details = {"url": route["url"], "has_token": bool(route.get("token"))}
                if name == "home_assistant" and "service" in route:
                    details["service"] = route["service"]
                if route.get("config_key") or route.get("topic"):
                    details["has_target"] = True
                return JsonResponse(details)
            providers.change_route(prefs, data)
            cancel_pending(prefs, {name})
            if action == "remove":
                remove_channel(prefs, name)
        else:
            raise ValueError
    except providers.DestinationError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    except NotificationPushKey.DoesNotExist:
        return JsonResponse({"error": "Browser push is not configured."}, status=409)
    except InvalidToken:
        return JsonResponse({"error": "Restore the original Django secret to unlock provider settings."}, status=409)
    except (ValueError, RecursionError):
        return JsonResponse({"error": "Check the server URL, topic, configuration key, notify service, token or push contact address."}, status=400)
    return JsonResponse({"saved": True})
