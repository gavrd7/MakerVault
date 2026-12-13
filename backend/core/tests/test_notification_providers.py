import base64
import json
import os
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from django.contrib.auth import get_user_model
from django.test import TestCase

from core.models import Notification, NotificationPreferences, NotificationPushKey
from core.notification_channels import encrypt_subscription, push
from core.notifications import deliver


@patch.dict(os.environ, MAKERVAULT_NOTIFICATION_ROUTES="{}", MAKERVAULT_VAPID_PRIVATE="",
            MAKERVAULT_VAPID_PUBLIC="", MAKERVAULT_VAPID_CONTACT="")
class ProviderTests(TestCase):
    url = "/api/account/notifications/"

    def setUp(self):
        self.admin = get_user_model().objects.create_superuser("admin", "admin@example.org")
        self.other = get_user_model().objects.create_user("other")
        self.client.force_login(self.admin)

    def post(self, data, path=""):
        return self.client.post(self.url + path, data, content_type="application/json")

    def configure(self, **changes):
        return self.post(dict(dict(action="save", provider="gotify", token="do-not-show",
                                   url="https://example.org/private/message"), **changes), "providers/")

    def select(self, channels):
        data = self.client.get(self.url).json()
        options = dict(data["options"], channels=channels)
        return self.post(dict(data["preferences"], options=options))

    def test_restricted_encrypted_and_owner_scoped(self):
        self.assertEqual(self.configure().status_code, 200)
        prefs = NotificationPreferences.objects.get(owner=self.admin)
        response = self.client.get(self.url)
        for value in ("do-not-show", "example.org/private"):
            self.assertNotIn(value, prefs.encrypted_routes)
            self.assertNotIn(value.encode(), response.content)
        self.assertIn("gotify", response.json()["available"])
        self.client.force_login(self.other)
        self.assertNotIn("gotify", self.client.get(self.url).json()["available"])
        self.assertEqual(self.configure().status_code, 403)
        self.assertEqual(self.select(["gotify"]).status_code, 400)

    def test_invalid_settings(self):
        for url in ["http://example.org", "https://user:pass@example.org", "https://example.org:99999",
                    "https://example.org/\r\n", None]:
            self.assertEqual(self.configure(url=url).status_code, 400)
        self.assertEqual(self.configure(token="invalid\nvalue").status_code, 400)
        self.assertEqual(self.configure(provider="unknown").status_code, 400)

    @patch("core.notification_channels.http.client.HTTPSConnection")
    def test_selected_channel_delivery(self, connection):
        connection.return_value.getresponse.return_value.status = 200
        for channel in ["gotify", "ntfy"]:
            self.assertEqual(self.configure(provider=channel).status_code, 200)
        self.assertEqual(self.select(["gotify", "ntfy", "inbox"]).status_code, 200)
        self.assertEqual(self.post({"action": "test", "channel": "email"}).status_code, 400)
        self.assertEqual(self.post({"action": "test", "channel": "gotify"}).status_code, 200)
        row = Notification.objects.get()
        self.assertFalse(row.unread)
        self.assertEqual(row.deliveries, {"gotify": "pending"})
        deliver(row.pk)
        row.refresh_from_db()
        self.assertEqual(row.deliveries, {"gotify": "sent"})
        self.assertEqual(connection.return_value.request.call_args.kwargs["headers"]["X-Gotify-Key"], "do-not-show")

    def test_pending_delivery_cancelled_on_disable(self):
        self.configure()
        self.select(["gotify", "inbox"])
        self.post({"action": "test"})
        self.assertEqual(self.configure(action="remove").status_code, 409)
        self.select(["inbox"])
        self.assertEqual(self.configure(action="remove").status_code, 200)
        self.assertEqual(Notification.objects.get().deliveries["gotify"], "cancelled")
        self.assertNotIn("gotify", self.client.get(self.url).json()["available"])

    @patch("requests.Session.post")
    def test_generate_and_sign_browser_notification(self, post):
        setup = {"action": "push", "contact": "admin@example.org"}
        for _ in range(2):
            self.assertEqual(self.post(setup, "providers/").status_code, 200)
        key = NotificationPushKey.objects.get()
        self.assertNotIn("admin@example.org", key.encrypted_credentials)
        self.client.force_login(self.other)
        self.assertEqual(self.post(setup, "providers/").status_code, 403)
        data = self.client.get(self.url).json()
        self.assertEqual(data["public_key"], key.public_key)
        self.assertNotIn(key.encrypted_credentials, json.dumps(data))
        public = ec.generate_private_key(ec.SECP256R1()).public_key()
        subscription = {
            "endpoint": "https://fcm.googleapis.com/send/demo",
            "keys": {
                "auth": base64.urlsafe_b64encode(os.urandom(16)).decode().rstrip("="),
                "p256dh": base64.urlsafe_b64encode(public.public_bytes(
                    Encoding.X962, PublicFormat.UncompressedPoint)).decode().rstrip("="),
            },
        }
        prefs = NotificationPreferences(owner=self.other, subscription=encrypt_subscription(self.other, subscription))
        post.return_value.status_code = 201
        self.assertTrue(push(prefs))
        self.assertFalse(post.call_args.kwargs["allow_redirects"])
        self.assertNotIn(b"New MakerVault notification", post.call_args.kwargs["data"])
