import logging
import mimetypes
from pathlib import Path

import magic
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.shortcuts import redirect
from django.core.cache import cache
from django.db import connection
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import render
from django.utils.cache import add_never_cache_headers
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from .appearance import user_appearance
from .models import FileAsset, InventoryItem, Project, ReusableSpoolCatalogImageOverride, ReusableSpoolDesign

logger = logging.getLogger(__name__)

_PRIVATE_MEDIA_PREFIXES = ("private/", "files/", "projects/covers/", "inventory/")
# Keep authorising the original paths retained by existing installations.
_SPOOL_IMAGE_PREFIXES = (
    (("catalogue/reusable-spools/personal-catalogue/", "user/reusable-spool-catalogue/"), ReusableSpoolCatalogImageOverride),
    (("catalogue/reusable-spools/personal-designs/", "user/reusable-spool-designs/"), ReusableSpoolDesign),
)
_PROTECTED_MEDIA_PREFIXES = _PRIVATE_MEDIA_PREFIXES + tuple(
    prefix for prefixes, _ in _SPOOL_IMAGE_PREFIXES for prefix in prefixes
)


@never_cache
@ensure_csrf_cookie
def app_shell(request):
    from .first_run import needs_setup

    if needs_setup():
        return redirect("initial-setup")
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())
    return render(request, "core/app.html", {"appearance": user_appearance(request.user)})


@login_required
def media_file(request, path):
    # Private media is authorised by database ownership. The storage backend
    # transparently decrypts authenticated blobs; raw encrypted bytes are never
    # returned by this view.
    normalised = str(path or "").lstrip("/")
    private_prefix = normalised.startswith(_PROTECTED_MEDIA_PREFIXES)
    for prefixes, model in _SPOOL_IMAGE_PREFIXES:
        if normalised.startswith(prefixes):
            record = model.objects.filter(owner=request.user, image=normalised).only("image").first()
            if record is None:
                raise Http404
            return _personal_spool_image(record.image)

    asset = FileAsset.objects.filter(owner=request.user, file=normalised).first()
    project = None if asset else Project.objects.filter(owner=request.user, cover_image=normalised).first()
    inventory = None if asset or project else InventoryItem.objects.filter(owner=request.user, image=normalised).first()

    if asset or project or inventory:
        field = asset.file if asset else project.cover_image if project else inventory.image
        try:
            stream = field.storage.open(field.name, "rb")
        except (FileNotFoundError, OSError, ValueError):
            raise Http404

        if asset:
            metadata = asset.metadata or {}
            download_name = Path(str(metadata.get("original_name") or asset.name or "file")).name
        elif project:
            download_name = "project-cover"
        else:
            download_name = "inventory-image"

        try:
            head = stream.read(4096)
            stream.seek(0)
            content_type = magic.from_buffer(head, mime=True) if head else None
        except Exception:
            try:
                stream.seek(0)
            except Exception:
                pass
            content_type, _ = mimetypes.guess_type(download_name)

        inline_types = {"image/png", "image/jpeg", "image/webp", "image/gif"}
        return FileResponse(
            stream,
            as_attachment=content_type not in inline_types,
            filename=download_name,
            content_type=content_type or "application/octet-stream",
        )

    # A private-looking path with no owned database record is never served. This
    # also blocks possession of another user's opaque object name from becoming
    # an access mechanism.
    if private_prefix:
        raise Http404

    # Shared catalogue/reference media remains ordinary authenticated media.
    root = settings.MEDIA_ROOT.resolve()
    requested = (root / normalised).resolve()
    try:
        relative = requested.relative_to(root).as_posix()
    except ValueError as exc:
        raise Http404 from exc
    if relative.startswith(_PROTECTED_MEDIA_PREFIXES) or not requested.is_file():
        raise Http404

    content_type, _ = mimetypes.guess_type(requested.name)
    inline_types = {"image/png", "image/jpeg", "image/webp", "image/gif"}
    return FileResponse(
        requested.open("rb"),
        as_attachment=content_type not in inline_types,
        filename=requested.name,
        content_type=content_type or "application/octet-stream",
    )


def _personal_spool_image(field):
    try:
        stream = field.storage.open(field.name, "rb")
    except (FileNotFoundError, OSError, ValueError) as exc:
        raise Http404 from exc
    filename = Path(field.name).name
    content_type, _ = mimetypes.guess_type(filename)
    response = FileResponse(
        stream,
        as_attachment=content_type not in {"image/png", "image/jpeg", "image/webp", "image/gif"},
        filename=filename,
        content_type=content_type or "application/octet-stream",
    )
    add_never_cache_headers(response)
    return response


def healthz(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        cache.set("makervault-health", "ok", timeout=10)
        if cache.get("makervault-health") != "ok":
            raise RuntimeError("Redis cache round-trip failed")
        return JsonResponse({"status": "ok"})
    except Exception:
        logger.exception("MakerVault health check failed")
        return JsonResponse({"status": "error"}, status=503)
