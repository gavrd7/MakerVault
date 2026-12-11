"""Order invoices use the normal owner-scoped, encrypted Files library."""
import logging
from pathlib import Path

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from .api_views import _error, _require_permission, _sha256_upload, _storage_quota_response, _validation_response
from .models import FileAsset
from .purchase_order_api import _load, _overview
from .storage_usage import StorageQuotaExceeded, ensure_storage_capacity

logger = logging.getLogger(__name__)
INVOICE_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}


@login_required
@require_http_methods(["POST", "DELETE"])
def order_invoice(request, order_id):
    denied = _require_permission(request, "core.change_inventoryitem")
    if denied:
        return denied
    uploading = request.method == "POST"
    if uploading:
        denied = _require_permission(request, "core.add_fileasset")
        if denied:
            return denied
    asset = None
    committed = False
    try:
        with transaction.atomic():
            order = _load(request.user, order_id, lock=True)
            if not order:
                return _error("Order not found.", status=404)
            if uploading:
                uploaded = request.FILES.get("file")
                if not uploaded:
                    return _error("Choose an invoice file.")
                filename = Path(uploaded.name).name
                extension = Path(filename).suffix.lower()
                if extension not in INVOICE_EXTENSIONS:
                    return _error("Choose a PDF, PNG, JPEG or WebP invoice.")
                project = None
                if request.POST.get("attach_to_project") == "1":
                    if not order.project_id:
                        return _error("Link the order to a project before saving its invoice there.")
                    denied = _require_permission(request, "core.change_project")
                    if denied:
                        return denied
                    project = order.project
                    if project.owner_id != request.user.pk:
                        return _error("The linked project is not available.", status=404)
                checksum = _sha256_upload(uploaded)
                current = order.invoice
                if (current and current.owner_id == request.user.pk and current.sha256 == checksum
                        and current.project_id == getattr(project, "pk", None) and current.file):
                    return JsonResponse({"order": _overview(order, detail=True)})
                ensure_storage_capacity(request.user, uploaded.size)
                asset = FileAsset(
                    owner=request.user, project=project, category="document", name=filename[:255],
                    file=uploaded, sha256=checksum,
                    metadata={"original_name": filename, "size_bytes": uploaded.size,
                              "extension": extension, "uploaded_from": "purchase_order"},
                )
                asset.full_clean()
                asset.save()
                order.invoice = asset
                if project:
                    project.save(update_fields=["updated_at"])
            else:
                order.invoice = None
            order.save(update_fields=["invoice", "updated_at"])
            response = JsonResponse({"order": _overview(order, detail=True)}, status=201 if uploading else 200)
        committed = True
        return response
    except StorageQuotaExceeded as exc:
        return _storage_quota_response(request, exc)
    except ValidationError as exc:
        return _validation_response(exc)
    finally:
        # A failed DB transaction must not leave behind inaccessible private bytes.
        if not committed and asset is not None and asset.file and asset.file._committed:
            try:
                asset.file.delete(save=False)
            except OSError:
                logger.warning("Could not clean up a failed invoice upload", exc_info=True)
