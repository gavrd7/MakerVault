from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import transaction
from django.test import TestCase
from django.utils import timezone

from core.models import Notification, NotificationPreferences, PrintJob, Project
from core.notification_stream import topic, updates
from core.notification_views import DEFAULTS
from core.notifications import enqueue, scan
from core.tasks import deliver_notification, notification_tick, scan_notifications


class DispatchTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("maker")
        self.prefs = NotificationPreferences.objects.create(
            owner=self.user, enabled_since=timezone.now(), upcoming=True, print_completed=True,
            options=dict(DEFAULTS, channels=["inbox", "gotify"]))
        broker = patch("core.notification_stream.broker")
        self.redis = broker.start().return_value
        self.addCleanup(broker.stop)

    @patch.object(deliver_notification, "apply_async")
    def test_commit_and_rollback(self, dispatch):
        with self.captureOnCommitCallbacks(execute=True):
            with transaction.atomic():
                enqueue(self.prefs, "test", "", timezone.now())
                transaction.set_rollback(True)
            row = enqueue(self.prefs, "provider_test", "Gotify", timezone.now(), channel="gotify")
            dispatch.assert_not_called()
            self.redis.publish.assert_not_called()
        dispatch.assert_called_once_with(args=(row.pk,), retry=False, ignore_result=True)
        self.redis.publish.assert_called_once_with(topic(self.user.pk), "refresh")

    @patch.object(deliver_notification, "apply_async")
    def test_inbox_only(self, dispatch):
        with self.captureOnCommitCallbacks(execute=True):
            enqueue(self.prefs, "test", "", timezone.now(), channel="inbox")
        dispatch.assert_not_called()
        self.redis.publish.assert_called_once_with(topic(self.user.pk), "refresh")

    @patch("core.tasks.backup_in_progress", return_value=False)
    @patch("core.notification_channels.send", return_value=True)
    def test_sweep_recovers_missed_dispatch_without_resending(self, send, backup):
        self.assertEqual(settings.CELERY_BEAT_SCHEDULE["notification-tick"]["schedule"], 60)
        with patch.object(deliver_notification, "apply_async", side_effect=ConnectionError), self.assertLogs(
                "django.test", level="ERROR"), self.captureOnCommitCallbacks(execute=True):
            row = enqueue(self.prefs, "test", "", timezone.now())
        with patch.object(scan_notifications, "delay"), patch.object(deliver_notification, "delay") as recover:
            notification_tick()
            recover.assert_called_once_with(row.pk)
        deliver_notification(row.pk)
        deliver_notification(row.pk)
        send.assert_called_once()

    @patch("core.tasks.backup_in_progress", return_value=False)
    @patch.object(deliver_notification, "apply_async")
    @patch.object(scan_notifications, "apply_async")
    def test_changes_trigger_scoped_scans(self, schedule, dispatch, backup):
        from core.notifications import scan_key, SOURCES
        for model in (Project, PrintJob):
            cache.delete(scan_key(self.prefs.pk, sorted(SOURCES[model])))
        with self.captureOnCommitCallbacks(execute=True):
            project = Project.objects.create(owner=self.user, due_date=timezone.now().date(), name="Lamp")
            project.save()
            PrintJob.objects.create(owner=self.user, status="success",
                                    settings={"live_monitor": {"finished_observed_at": timezone.now().isoformat()}})
        self.assertEqual(schedule.call_count, 2)
        with self.captureOnCommitCallbacks(execute=True):
            for call in schedule.call_args_list:
                scan_notifications(*call.kwargs["args"])
        self.assertCountEqual(Notification.objects.values_list("event", flat=True), ["upcoming", "print_completed"])
        self.assertEqual(dispatch.call_count, 2)
        scan(self.prefs.pk)
        self.assertEqual(Notification.objects.count(), 2)

    def test_stream_scoped_and_released(self):
        url = "/api/account/notifications/events/"
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(self.user)
        response = self.client.get(url, **{"wsgi.multithread": True})
        self.assertEqual(response["X-Accel-Buffering"], "no")
        stream = self.redis.pubsub.return_value.__enter__.return_value
        stream.get_message.side_effect = [{"type": "subscribe"}, None, {"data": "private"}]
        # Exhaust the stream through Django's test client so its request_finished
        # wrapper preserves the PostgreSQL connection inside TestCase's transaction.
        with patch("core.notification_stream.monotonic", side_effect=[0, 1, 2, 3, 56]):
            messages = list(response.streaming_content)
        self.assertIn(b"retry", messages[0])
        self.assertEqual(messages[1:], [b"data: refresh\n\n", b": heartbeat\n\n", b"data: refresh\n\n"])
        self.redis.pubsub.return_value.__exit__.assert_called_once()
        self.assertEqual(list(updates(self.user.pk, False)), [b"retry: 60000\n\n"])
