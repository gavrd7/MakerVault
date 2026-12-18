"""Browser-initiated weigh work; inventory writes use the measurement service."""
import uuid

from django.conf import settings
from django.db import models

from .models import TimeStampedModel


class DeviceWeighRequest(TimeStampedModel):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    device = models.ForeignKey("ConnectedDevice", null=True, on_delete=models.SET_NULL)
    # A re-paired device inherits its UUID but must never inherit pending work.
    credential = models.ForeignKey("UserApiKey", null=True, on_delete=models.SET_NULL)
    spool = models.ForeignKey("Spool", on_delete=models.CASCADE)
    request_id = models.UUIDField()
    measurement_request_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    state = models.CharField(max_length=12, default="pending")
    expires_at = models.DateTimeField()
    preview_id = models.UUIDField(null=True)
    preview_expires_at = models.DateTimeField(null=True)
    sample = models.JSONField(default=dict)
    preview = models.JSONField(default=dict)
    receipt = models.TextField(blank=True)
    result = models.JSONField(default=dict)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("owner", "request_id"), name="uniq_browser_weigh_request"),
            models.CheckConstraint(
                condition=models.Q(state__in=("pending", "accepted", "ready", "confirmed", "cancelled")),
                name="browser_weigh_request_state",
            ),
        ]
        indexes = [models.Index(fields=("device", "state", "expires_at"), name="device_weigh_pending_idx")]
