"""Session-only preferences and local preview. No outbound delivery."""
import json
from datetime import timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo, available_timezones

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .models import NotificationPreferences, Project

EVENTS = ("print_completed", "print_failed", "upcoming", "overdue")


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


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def preferences(request):
    if request.method == "POST":
        try:
            data = json.loads(request.body)
        except (ValueError, RecursionError):
            return JsonResponse({"error": "Invalid JSON."}, status=400)
        if (not isinstance(data, dict) or set(data) != {*EVENTS, "time_zone"}
                or any(type(data[key]) is not bool for key in EVENTS)
                or data["time_zone"] not in zones()):
            return JsonResponse({"error": "Invalid notification preferences."}, status=400)
        prefs, _ = NotificationPreferences.objects.update_or_create(owner=request.user, defaults=data)
    else:
        prefs = NotificationPreferences.objects.filter(owner=request.user).first()
        if prefs is None:
            prefs = NotificationPreferences(owner=request.user, time_zone=settings.TIME_ZONE)
    return JsonResponse({
        "preferences": {key: getattr(prefs, key) for key in (*EVENTS, "time_zone")},
        "time_zones": zones(),
        "preview": deadline_counts(prefs),
    })
