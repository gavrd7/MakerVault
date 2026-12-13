"""Session-owned appearance preferences. No user-supplied styling."""
import json

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .models import AppearancePreference


def user_palette(user):
    palette = AppearancePreference.objects.filter(user=user).values_list("palette", flat=True).first()
    return palette if palette in AppearancePreference.Palette.values else AppearancePreference.Palette.ORIGINAL


@never_cache
@login_required
@require_http_methods(["GET", "PATCH"])
def preferences(request):
    if request.method == "GET":
        return JsonResponse({"palette": user_palette(request.user)})
    try:
        payload = json.loads(request.body)
    except (UnicodeDecodeError, ValueError):
        payload = None
    if not isinstance(payload, dict) or set(payload) != {"palette"} or payload["palette"] not in AppearancePreference.Palette.values:
        return JsonResponse({"error": "Choose a supported appearance palette."}, status=400)

    palette = payload["palette"]
    if palette == AppearancePreference.Palette.ORIGINAL:
        AppearancePreference.objects.filter(user=request.user).delete()
    else:
        AppearancePreference.objects.update_or_create(user=request.user, defaults={"palette": palette})
    return JsonResponse({"palette": palette})
