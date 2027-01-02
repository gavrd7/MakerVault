"""Exercise the production refresh and poll paths without printer or provider traffic."""
import json
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone

from core.models import Notification, NotificationPreferences, Printer, PrinterConnection, PrintJob
from core.notification_views import DEFAULTS
from core.tasks import deliver_notification, live_printer_connection_poll_task, notification_tick, scan_notifications


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                                       "LOCATION": "printer-notification-tests"}})
class PrinterNotificationTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("operator")
        self.client.force_login(self.user)
        self.printer = Printer.objects.create(owner=self.user, name="Workshop K2")
        self.connection = PrinterConnection.objects.create(
            printer=self.printer, adapter="creality_local", endpoint_url="http://printer.invalid", enabled=True)
        self.url = f"/api/printing/printers/{self.printer.pk}/connections/{self.connection.pk}/refresh/"
        self.prefs = NotificationPreferences.objects.create(
            owner=self.user, enabled_since=timezone.now(), print_completed=True, print_failed=True,
            options=dict(DEFAULTS, channels=["inbox", "gotify"], events=["paused", "printer_error", "runout"]))
        self.mock("core.tasks.backup_in_progress", return_value=False)
        self.mock("core.notification_stream.broker")
        self.mock("core.notification_providers.environment_routes", return_value={
            "gotify": {"url": "https://gotify.invalid", "token": "test"}})
        self.http = self.mock("core.notification_channels.http.client.HTTPSConnection").return_value
        self.http.getresponse.return_value.status = 200
        self.creality = self.mock("core.printer_connectivity._fetch_creality_status")
        self.moonraker = self.mock("core.printer_connectivity._get")
        # Run the actual workers as soon as their on-commit callbacks publish.
        for task in (scan_notifications, deliver_notification):
            publisher = patch.object(task, "apply_async", side_effect=lambda args, kwargs=None, *, task=task, **kw: task(*args, **(kwargs or {})))
            publisher.start()
            self.addCleanup(publisher.stop)

    def mock(self, target, **kwargs):
        replacement = patch(target, **kwargs)
        self.addCleanup(replacement.stop)
        return replacement.start()

    def refresh(self, state, progress=30, error=None):
        self.creality.return_value = dict(state=state, printProgress=progress,
                                          printFileName="part.gcode", err=error or {})
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.url)
            self.assertEqual(response.status_code, 200, response.content)

    def poll(self, state, message=""):
        self.moonraker.return_value = {"result": {"status": {
            "print_stats": {"state": state, "filename": "part.gcode", "message": message}}}}
        with self.captureOnCommitCallbacks(execute=True):
            result = live_printer_connection_poll_task(str(self.connection.pk))
            self.assertEqual(result["status"], "connected")

    def assert_alerts(self, *events):
        rows = list(Notification.objects.all())
        self.assertCountEqual([row.event for row in rows], events)
        inbox = self.client.get("/api/account/notifications/inbox/").json()
        self.assertEqual(inbox["unread"], len(events))
        sent = self.http.request.call_args_list
        self.assertEqual(len(sent), len(events))
        self.assertCountEqual([json.loads(call.kwargs["body"])["message"] for call in sent],
                              [item["message"] for item in inbox["items"]])
        for call in sent:
            self.assertEqual(call.args, ("POST", "/message"))
        for row in rows:
            self.assertEqual(row.owner_id, self.user.pk)
            self.assertIn(self.printer.name, row.message)
            self.assertEqual(row.deliveries, {"gotify": "sent"})

    def test_creality_pause_resume_runout_and_finish(self):
        self.refresh(1)
        self.refresh(5)
        self.refresh(5)
        self.assert_alerts("paused")
        self.refresh(1)
        for _ in range(2):
            self.refresh(5, error={"errcode": 500, "key": "filament_runout"})
        self.assert_alerts("paused", "paused", "runout", "printer_error")
        self.assertEqual(PrintJob.objects.get().status, "printing")
        self.refresh(1)
        self.refresh(0, 100)
        self.refresh(0, 100)
        self.assert_alerts("paused", "paused", "runout", "printer_error", "print_completed")
        self.assertEqual(PrintJob.objects.get().status, "success")

    def test_moonraker_poll_runout_resume_and_failure(self):
        PrinterConnection.objects.filter(pk=self.connection.pk).update(adapter="moonraker")
        self.poll("printing")
        self.poll("paused", "Filament runout detected")
        self.poll("paused", "Filament runout detected")
        self.assert_alerts("paused", "runout")
        self.poll("printing")
        self.poll("error", "Heater fault")
        self.poll("error", "Heater fault")
        self.assert_alerts("paused", "runout", "printer_error", "print_failed")
        self.assertEqual(PrintJob.objects.get().status, "failed")

    def test_cancellation_is_not_failure_and_latched_warning_is_not_runout(self):
        self.refresh(1, error={"errcode": 500, "key": 121})
        self.refresh(4)
        self.assertEqual(PrintJob.objects.get().status, "cancelled")
        self.assert_alerts()

    def test_other_account_cannot_trigger_refresh(self):
        self.client.force_login(get_user_model().objects.create_user("other"))
        self.assertEqual(self.client.post(self.url).status_code, 404)
        self.creality.assert_not_called()
        self.assert_alerts()

    def test_sweep_after_immediate_send_does_not_repeat_alerts(self):
        self.refresh(1)
        self.refresh(5)
        self.refresh(1)
        self.refresh(0, 100)
        self.assert_alerts("paused", "print_completed")
        with self.captureOnCommitCallbacks(execute=True):
            notification_tick()
        self.assert_alerts("paused", "print_completed")

    def test_opt_out_suppresses_pause_but_allows_completion(self):
        self.prefs.options["events"] = []
        self.prefs.save()
        self.refresh(1)
        self.refresh(5)
        self.assert_alerts()
        self.refresh(1)
        self.refresh(0, 100)
        self.assert_alerts("print_completed")

    def test_quiet_hours_defer_only_external_delivery(self):
        self.refresh(1)
        with patch("core.notifications.quiet", return_value=True):
            self.refresh(5)
        row = Notification.objects.get()
        self.assertTrue(row.unread)
        self.assertEqual(row.deliveries, {"gotify": "pending"})
        self.http.request.assert_not_called()
        Notification.objects.filter(pk=row.pk).update(next_attempt=timezone.now())
        with self.captureOnCommitCallbacks(execute=True):
            notification_tick()
        self.assert_alerts("paused")

    def test_creality_error_at_zero_before_job_exists(self):
        for _ in range(2):
            self.refresh(0, progress=0, error={"errcode": 500, "key": 121})
        self.assert_alerts("printer_error")
        self.refresh(0, progress=0)
        self.refresh(5, progress=0, error={"errcode": 500, "key": 121})
        self.assert_alerts("printer_error", "paused", "printer_error")
        self.assertFalse(PrintJob.objects.exists())

    def test_preprint_error_during_london_quiet_hours(self):
        # Keep the simulated quiet hours on the current London calendar day so
        # the authenticated test session is not advanced beyond its expiry.
        now = timezone.now().astimezone(ZoneInfo("Europe/London")).replace(
            hour=3, minute=5, second=0, microsecond=0)
        self.prefs.time_zone = "Europe/London"
        self.prefs.enabled_since = now
        self.prefs.options.update(start="00:00", end="07:00", events=["printer_error"])
        self.prefs.save()
        with patch("django.utils.timezone.now", return_value=now):
            self.refresh(5, progress=0, error={"errcode": 500, "key": 121})
            row = Notification.objects.get()
            self.assertTrue(row.unread)
            self.assertEqual(row.deliveries, {"gotify": "pending"})
            self.http.request.assert_not_called()
        with patch("django.utils.timezone.now", return_value=now.replace(hour=7)), self.captureOnCommitCallbacks(execute=True):
            notification_tick()
        self.assert_alerts("printer_error")
