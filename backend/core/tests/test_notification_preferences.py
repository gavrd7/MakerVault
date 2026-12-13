from datetime import datetime, timezone
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from core.models import NotificationPreferences, Project


class NotificationTests(TestCase):
    url = "/api/account/notifications/"
    choices = dict(print_completed=True, print_failed=False, upcoming=True, overdue=True,
                   time_zone="Europe/London")

    def setUp(self):
        self.user = get_user_model().objects.create_user(username="alice")
        self.other = get_user_model().objects.create_user(username="bob")
        self.client.force_login(self.user)

    def save(self, **changes):
        return self.client.post(self.url, {**self.choices, **changes}, content_type="application/json")

    def test_defaults_isolation_and_deletion(self):
        initial = self.client.get(self.url).json()
        self.assertEqual(initial["preview"], {})
        for key in self.choices.keys() - {"time_zone"}:
            self.assertIs(initial["preferences"][key], False)
        self.assertFalse(NotificationPreferences.objects.exists())
        self.assertEqual(self.save().status_code, 200)
        self.assertEqual(self.client.get(self.url).json()["preferences"], self.choices)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.url).json(), initial)
        self.user.delete()
        self.assertFalse(NotificationPreferences.objects.exists())

    def test_session_csrf_and_validation(self):
        self.assertEqual(Client().get(self.url).status_code, 302)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(self.url, self.choices, content_type="application/json").status_code, 403)
        for change in (dict(owner=self.other.pk), dict(time_zone="unknown"), dict(upcoming="false"),
                       dict(token="unused")):
            self.assertEqual(self.save(**change).status_code, 400)
        self.assertFalse(NotificationPreferences.objects.exists())

    def test_local_day_and_owner_scope(self):
        for i, day in enumerate([None, 1, 2, 3, 4]):
            Project.objects.create(owner=self.user, name=f"Build {i}", due_date=f"2026-07-0{day}" if day else None)
        for status in ("complete", "archived"):
            Project.objects.create(owner=self.user, name=status, status=status, due_date="2026-07-01")
        Project.objects.create(owner=self.other, name="Private", due_date="2026-07-02")
        with patch("django.utils.timezone.now", return_value=datetime(2026, 7, 1, 23, 30, tzinfo=timezone.utc)):
            self.assertEqual(self.save().json()["preview"], {"upcoming": 2, "overdue": 1})
            self.assertEqual(self.save(time_zone="UTC", upcoming=False).json()["preview"], {"overdue": 0})
