from datetime import datetime, timedelta, timezone as tz
import json
import os
from unittest.mock import patch

from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase
from django.utils import timezone

from core.models import Notification, NotificationPreferences, Printer, PrinterConnection, PrintJob, Project
from core.notification_channels import encrypt_subscription, send
from core.notification_events import LABELS, ADMIN
from core.notification_views import DEFAULTS
from core.notifications import deliver, enqueue, quiet, scan


class DeliveryTests(TestCase):
    url = "/api/account/notifications/"

    def setUp(self):
        self.user = get_user_model().objects.create_user("maker", "maker@example.org")
        self.client.force_login(self.user)
        self.prefs = NotificationPreferences.objects.create(
            owner=self.user, enabled_since=timezone.now(), upcoming=True, print_completed=True,
            options=dict(DEFAULTS, channels=["inbox"], events=["paused", "runout", "printer_error"]))
        self.printer = Printer.objects.create(owner=self.user, name="K2")
        self.connection = PrinterConnection.objects.create(
            printer=self.printer, adapter="moonraker", enabled=True, last_seen_at=timezone.now())

    def observe(self, state, runout=False):
        self.connection.last_snapshot = {"state": state, "source_metadata": {"filament_runout": runout}}
        self.connection.save()
        scan(self.prefs.pk)

    def test_transitions_and_runout(self):
        self.observe("paused")
        self.observe("paused")
        self.assertEqual(Notification.objects.count(), 1)
        self.observe("printing")
        self.observe("paused", True)
        self.observe("error")
        self.assertCountEqual(Notification.objects.values_list("event", flat=True),
                              ["paused", "paused", "runout", "printer_error"])

    def test_completion_and_deadlines(self):
        PrintJob.objects.create(owner=self.user, status="success", printer=self.printer,
                                settings={"live_monitor": {"finished_observed_at": timezone.now().isoformat()}})
        Project.objects.create(owner=self.user, name="Owned", due_date=timezone.now().date())
        self.observe("idle")
        self.observe("idle")
        self.assertCountEqual(Notification.objects.values_list("event", flat=True), ["print_completed", "upcoming"])

    def test_opt_ins_and_test_throttle(self):
        data = self.client.get(self.url).json()
        body = dict(data["preferences"], options=data["options"])
        body["options"]["events"] = ["backup"]
        self.assertEqual(self.client.post(self.url, body, content_type="application/json").status_code, 400)
        body["options"]["events"] = list(set(LABELS) - ADMIN - {"upcoming", "overdue", "print_completed", "print_failed"})
        self.assertEqual(self.client.post(self.url, body, content_type="application/json").status_code, 200)
        self.observe("printing")
        for code in [200, 429]:
            self.assertEqual(self.client.post(self.url, {"action": "test"}, content_type="application/json").status_code, code)
        self.assertEqual(Notification.objects.count(), 1)

    def test_inbox_owner(self):
        self.observe("paused")
        pk = Notification.objects.get().pk
        other = get_user_model().objects.create_user("other")
        self.client.force_login(other)
        inbox = self.url + "inbox/"
        self.assertEqual(self.client.post(inbox, {"through": pk}, content_type="application/json").json()["items"], [])
        self.assertTrue(Notification.objects.get().unread)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(inbox).json()["unread"], 1)
        self.assertEqual(self.client.post(inbox, {"through": pk}, content_type="application/json").json()["unread"], 0)

    def test_overnight_dst(self):
        self.prefs.time_zone = "Europe/London"
        self.prefs.options.update(start="22:00", end="07:00")
        for hour, expected in [(21, True), (5, True), (6, False), (15, False)]:
            self.assertEqual(quiet(self.prefs, datetime(2026, 7, 1, hour, tzinfo=tz.utc)), expected)

    @patch("core.notification_channels.send")
    def test_retry_only_failed_channel(self, outbound):
        # PostgreSQL JSONB does not preserve insertion order.
        outbound.side_effect = lambda prefs, channel, message: channel == "gotify"
        self.prefs.options["channels"] = ["ntfy", "gotify"]
        self.prefs.save()
        row = enqueue(self.prefs, "test", "", timezone.now())
        for attempt in range(4):
            deliver(row.pk)
            row.refresh_from_db()
            self.assertEqual(row.attempts, attempt + 1)
            if attempt < 3:
                self.assertGreater(row.next_attempt, timezone.now())
                Notification.objects.update(next_attempt=timezone.now()-timedelta(seconds=1))
        deliver(row.pk)
        self.assertCountEqual([call.args[1] for call in outbound.call_args_list],
                              ["gotify"] + ["ntfy"] * 4)
        self.assertIsNone(row.next_attempt)
        self.assertEqual(row.deliveries, {"gotify": "sent", "ntfy": "failed"})

    @patch("core.notification_channels.http.client.HTTPSConnection")
    def test_http_routes(self, connection):
        connection.return_value.getresponse.return_value.status = 202
        for name in ["gotify", "apprise", "home_assistant", "ntfy"]:
            route = {"url": "https://example.org/send", "token": "private"}
            with patch.dict(os.environ, MAKERVAULT_NOTIFICATION_ROUTES=json.dumps({str(self.user.pk): {name: route}})):
                self.assertTrue(send(self.prefs, name, "hello"))
                args = connection.return_value.request.call_args
                self.assertEqual(args.args, ("POST", "/send"))
                self.assertIn(b"hello", args.kwargs["body"])
                self.assertNotIn(b"private", args.kwargs["body"])
                self.assertIn("X-Gotify-Key" if name == "gotify" else "Authorization", args.kwargs["headers"])

    def test_verified_email(self):
        self.assertFalse(send(self.prefs, "email", "hello"))
        EmailAddress.objects.create(user=self.user, email=self.user.email, verified=True)
        self.assertTrue(send(self.prefs, "email", "hello"))
        self.assertEqual(mail.outbox[0].to, [self.user.email])

    @patch("pywebpush.webpush")
    def test_push_encrypted_and_restricted(self, webpush):
        sub = {"endpoint": "https://example.org/push", "keys": {"auth": "a"*22, "p256dh": "b"*87}}
        with self.assertRaises(ValueError):
            encrypt_subscription(self.user, sub)
        sub["endpoint"] = "https://fcm.googleapis.com/send/private"
        self.prefs.subscription = encrypt_subscription(self.user, sub)
        self.assertNotIn("private", self.prefs.subscription)
        webpush.return_value.status_code = 201
        with patch.dict(os.environ, MAKERVAULT_VAPID_CONTACT="mailto:test@example.org", MAKERVAULT_VAPID_PRIVATE="test"):
            self.assertTrue(send(self.prefs, "push", "sensitive"))
        self.assertNotIn("sensitive", webpush.call_args.kwargs["data"])
