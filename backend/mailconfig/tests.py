from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.mail import send_mail
from django.test import TestCase, override_settings

from .models import MailConfiguration


@override_settings(EMAIL_BACKEND="mailconfig.backend.EmailBackend", EMAIL_HOST="env.example.org",
                   EMAIL_HOST_PASSWORD="environment-only")
class MailTests(TestCase):
    url = "/api/settings/account-onboarding/"
    values = dict(host="smtp.example.org", username="user", password="private-value",
                  from_email="Maker <mail@example.org>", transport="STARTTLS", port=587, timeout=12)

    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser("admin", "admin@example.org"))

    def post(self, data):
        return self.client.post(self.url, data, content_type="application/json")

    @patch("mailconfig.backend.SMTP")
    def test_override_and_restore(self, smtp):
        response = self.post(self.values)
        self.assertEqual(response.status_code, 200)
        smtp.assert_not_called()
        self.assertNotIn(b"private-value", response.content)
        self.assertNotIn("private-value", MailConfiguration.objects.get().encrypted)
        send_mail("Test", "Body", None, ["admin@example.org"])
        self.assertEqual(smtp.call_args.kwargs["password"], "private-value")
        self.assertTrue(smtp.call_args.kwargs["use_tls"])
        self.assertEqual(smtp.return_value.send_messages.call_args.args[0][0].from_email,
                         self.values["from_email"])
        self.assertEqual(self.post({"action": "environment"}).json()["settings"]["smtp"]["host"],
                         "env.example.org")
        self.assertFalse(MailConfiguration.objects.exists())

    def test_reject_invalid_and_unauthorised(self):
        for change in (dict(port=0), dict(transport="Plain"), dict(from_email="bad"), dict(password="")):
            self.assertEqual(self.post(dict(self.values, **change)).status_code, 400)
        self.client.force_login(get_user_model().objects.create_user("other"))
        self.assertEqual(self.post(self.values).status_code, 403)
        self.assertFalse(MailConfiguration.objects.exists())
