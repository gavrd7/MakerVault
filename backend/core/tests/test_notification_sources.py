from datetime import timedelta
from unittest.mock import patch

from allauth.account.signals import password_changed
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone

from core.live_print_jobs import sync_print_job_from_snapshot
from core.models import (
    BOMItem, ComponentModel, ConnectedDevice, FilamentProduct, InventoryItem, Notification,
    NotificationPreferences, Printer, PrinterConnection, PrintJob, PrintMaterialUsage,
    Project, PurchaseOrder, PurchaseOrderLine, Spool, UserStorageProfile,
)
from core.notification_events import ADMIN, BASE, LABELS
from core.notification_views import DEFAULTS
from core.notifications import scan


class SourceTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("maker")
        self.printer = Printer.objects.create(owner=self.user, name="K2")
        self.conn = PrinterConnection.objects.create(printer=self.printer, adapter="moonraker",
                                                      last_seen_at=timezone.now())
        self.prefs = NotificationPreferences.objects.create(
            owner=self.user, enabled_since=timezone.now(), time_zone="UTC",
            options=dict(DEFAULTS, channels=["inbox"], events=list(set(LABELS) - ADMIN - set(BASE))),
            **dict.fromkeys(BASE, True))

    def events(self):
        return list(Notification.objects.filter(owner=self.user).values_list("event", flat=True))

    def test_short_transitions_across_polls(self):
        for state in ("paused", "paused", "printing", "paused", "filament_runout", "error", "idle"):
            with self.captureOnCommitCallbacks(execute=True):
                self.conn.last_snapshot = {"state": state}
                self.conn.save(update_fields=["last_snapshot"])
        scan(self.prefs.pk)
        self.assertCountEqual(self.events(), ["paused", "paused", "runout", "printer_error"])

    def test_live_job_results(self):
        for terminal in ("complete", "failed", "cancelled"):
            for state in ("printing", terminal):
                sync_print_job_from_snapshot(self.conn, {"state": state, "job": {"file_name": "demo.gcode"}})
        scan(self.prefs.pk)
        scan(self.prefs.pk)
        self.assertCountEqual(self.events(), ["print_completed", "print_failed"])

    def test_workshop(self):
        now = timezone.now()
        project = Project.objects.create(owner=self.user, name="Lamp", due_date=now.date())
        Project.objects.create(owner=self.user, name="Late", due_date=now.date()-timedelta(days=1))
        led = ComponentModel.objects.create(name="LED")
        for _ in range(2):
            BOMItem.objects.create(component=led, quantity=1, project=project)
        stock = InventoryItem.objects.create(owner=self.user, component=led, item_type="component",
                                             inventory_id="L1", quantity=3)
        scan(self.prefs.pk)
        self.assertIn("ready", self.events())
        stock.status = "in_use"
        stock.save()
        order = PurchaseOrder.objects.create(owner=self.user, ordered_on=now.date()-timedelta(days=3),
                                             expected_on=now.date()-timedelta(days=1), supplier="Shop", currency="GBP")
        PurchaseOrderLine.objects.create(order=order, item_type="component", name="LED", quantity=2, unit_price=1)
        spool = Spool.objects.create(owner=self.user, filament=FilamentProduct.objects.create(name="PLA"),
                                     spool_id="A", remaining_weight_g=50, last_dried_at=now)
        ConnectedDevice.objects.create(owner=self.user, device_uid="demo", last_seen_at=now-timedelta(days=2))
        PrintJob.objects.create(owner=self.user, status="success", printer=self.printer, actual_minutes=30000)
        job = PrintJob.objects.create(owner=self.user, status="planned")
        PrintMaterialUsage.objects.create(print_job=job, used_g=75, spool=spool)
        UserStorageProfile.objects.update_or_create(user=self.user, defaults={"storage_used_bytes": 90,
                                                                             "quota_override_bytes": 100})
        scan(self.prefs.pk)
        scan(self.prefs.pk)
        self.assertCountEqual(self.events(), ["ready", "upcoming", "overdue", "stock", "delivery", "filament",
                                              "offline", "insufficient", "maintenance", "dry", "quota"])
        self.assertIn("LED", Notification.objects.get(event="stock").message)

    def test_account_events(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.client.force_login(self.user)
            password_changed.send(sender=type(self.user), request=None, user=self.user)
        self.assertCountEqual(self.events(), ["login", "security"])

    @patch("core.backups.list_backups", return_value=[{"id": "example", "status": "failed"}])
    @patch("core.slicer_engine_installer_client.installer_request")
    @patch("requests.get")
    def test_admin_sources_survive_unavailable_catalogue(self, get, installer, backups):
        keys = ["mv-notifications-release-" + key for key in ("update", "engine")]
        cache.delete_many(keys)
        self.addCleanup(cache.delete_many, keys)
        self.user.is_superuser = True
        self.user.save()
        self.prefs.options["events"] = list(ADMIN)
        self.prefs.save()
        get.return_value.json.return_value = {"tag_name": "v99.0"}
        for state in ("available", "refreshing", "available"):
            cache.delete(keys[1])
            installer.side_effect = [
                {"installed_versions": {"orca": [{"version": "2.0"}]}},
                {"status": state, "releases": [{"engine": "orca", "version": "3.0"}]},
            ]
            scan(self.prefs.pk)
        self.assertCountEqual(self.events(), ADMIN)
