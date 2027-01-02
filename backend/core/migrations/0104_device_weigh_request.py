import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0103_weigh_station_measurement_mode"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="DeviceWeighRequest",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("request_id", models.UUIDField()),
                ("measurement_request_id", models.UUIDField(default=uuid.uuid4, editable=False, unique=True)),
                ("state", models.CharField(default="pending", max_length=12)),
                ("expires_at", models.DateTimeField()),
                ("preview_id", models.UUIDField(null=True)),
                ("preview_expires_at", models.DateTimeField(null=True)),
                ("sample", models.JSONField(default=dict)),
                ("preview", models.JSONField(default=dict)),
                ("receipt", models.TextField(blank=True)),
                ("result", models.JSONField(default=dict)),
                ("credential", models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, to="core.userapikey")),
                ("device", models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, to="core.connecteddevice")),
                ("owner", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
                ("spool", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="core.spool")),
            ],
            options={
                "indexes": [models.Index(fields=["device", "state", "expires_at"], name="device_weigh_pending_idx")],
                "constraints": [
                    models.UniqueConstraint(fields=("owner", "request_id"), name="uniq_browser_weigh_request"),
                    models.CheckConstraint(
                        condition=models.Q(state__in=("pending", "accepted", "ready", "confirmed", "cancelled")),
                        name="browser_weigh_request_state",
                    ),
                ],
            },
        ),
    ]
