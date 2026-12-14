"""Session-owned appearance preferences. No user-supplied styling."""
import json

from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .models import AppearancePreference


DEFAULT_APPEARANCE = {"palette": AppearancePreference.Palette.ORIGINAL, "mode": AppearancePreference.Mode.DARK}


def user_appearance(user):
    values = AppearancePreference.objects.filter(user=user).values("palette", "mode").first() or {}
    return {
        key: values[key] if values.get(key) in choices else DEFAULT_APPEARANCE[key]
        for key, choices in (("palette", AppearancePreference.Palette.values), ("mode", AppearancePreference.Mode.values))
    }


@never_cache
@login_required
@require_http_methods(["GET", "PATCH"])
def preferences(request):
    if request.method == "GET":
        return JsonResponse(user_appearance(request.user))
    try:
        payload = json.loads(request.body)
    except (UnicodeDecodeError, ValueError):
        payload = None
    if not isinstance(payload, dict) or not payload or set(payload) - DEFAULT_APPEARANCE.keys():
        return JsonResponse({"error": "Choose a supported appearance setting."}, status=400)
    if "palette" in payload and payload["palette"] not in AppearancePreference.Palette.values:
        return JsonResponse({"error": "Choose a supported appearance palette."}, status=400)
    if "mode" in payload and payload["mode"] not in AppearancePreference.Mode.values:
        return JsonResponse({"error": "Choose Dark, Light, or Follow device."}, status=400)

    with transaction.atomic():
        preference, _ = AppearancePreference.objects.select_for_update().get_or_create(user=request.user)
        values = {"palette": preference.palette, "mode": preference.mode, **payload}
        if values == DEFAULT_APPEARANCE:
            preference.delete()
        else:
            for key, value in payload.items():
                setattr(preference, key, value)
            preference.save(update_fields=list(payload))
    return JsonResponse(values)
