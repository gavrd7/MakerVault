import base64
import json
import os
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from django.contrib.auth import get_user_model
from django.test import TestCase

from core.models import Notification, NotificationPreferences, NotificationPushKey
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
        response = self.client.get(self.url).json()
        self.assertNotIn("gotify", response["available"])
        self.assertEqual(response["options"]["channels"], [])
        self.assertEqual(self.configure().status_code, 403)
        self.assertEqual(self.select(["gotify"]).status_code, 400)

    @patch("core.notification_channels.http.client.HTTPSConnection")
    def test_ntfy_save_identifies_invalid_field_without_contacting_server(self, connection):
        for url, topic, token, hint in [
            ("http://192.168.1.127:8888", "demo", "private", "HTTPS"),
            ("https://example.org", "bad/topic", "private", "Private topic"),
            ("https://example.org", "demo", "private token", "Check the token"),
        ]:
            response = self.configure(provider="ntfy", url=url, topic=topic, token=token)
            self.assertEqual(response.status_code, 400)
            self.assertIn(hint, response.json()["error"])
            for value in (url, topic, token):
                self.assertNotIn(value, response.json()["error"])
        self.assertFalse(NotificationPreferences.objects.exclude(encrypted_routes="").exists())
        connection.assert_not_called()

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

    @patch("core.notification_channels.http.client.HTTPSConnection")
    def test_base_urls_and_explicit_endpoints(self, connection):
        from core.notification_channels import send
        connection.return_value.getresponse.return_value.status = 200
        for name, suffix, expected in [
            ("gotify", "", "/message"), ("gotify", "/", "/message"),
            ("gotify", "/message?priority=5", "/message?priority=5"),
            ("home_assistant", "", "/api/services/notify/notify"),
            ("home_assistant", "/api/services/notify/mobile_app_phone", "/api/services/notify/mobile_app_phone"),
            ("ntfy", "/my-topic", "/my-topic"), ("apprise", "/notify/key", "/notify/key"),
        ]:
            self.assertEqual(self.configure(provider=name, url="https://example.org" + suffix).status_code, 200)
            self.assertTrue(send(NotificationPreferences.objects.get(owner=self.admin), name, "Hello"))
            self.assertEqual(connection.return_value.request.call_args.args, ("POST", expected))

    @patch("core.notification_channels.http.client.HTTPSConnection")
    def test_existing_base_url_and_device_service(self, connection):
        from core.notification_providers import cipher
        old = {"home_assistant": {"url": "https://example.org", "token": "secret"}}
        prefs = NotificationPreferences.objects.create(owner=self.admin, encrypted_routes=cipher(
            self.admin.pk).encrypt(json.dumps(old).encode()).decode())
        from core.notification_channels import send
        connection.return_value.getresponse.return_value.status = 200
        send(prefs, "home_assistant", "Legacy")
        self.assertEqual(connection.return_value.request.call_args.args[1], "/api/services/notify/notify")
        data = dict(provider="home_assistant", url="https://example.org", keep_token=True, token="")
        self.assertEqual(self.configure(**data, service="../bad").status_code, 400)
        self.assertEqual(self.configure(**data, service="notify.mobile_app_phone").status_code, 200)
        connection.return_value.getresponse.return_value.status = 401
        response = self.post({"action": "provider_test", "channel": "home_assistant"})
        deliver(response.json()["id"])
        call = connection.return_value.request.call_args
        self.assertEqual(call.args[1], "/api/services/notify/mobile_app_phone")
        self.assertEqual(call.kwargs["headers"]["Authorization"], "Bearer secret")
        row = Notification.objects.get()
        self.assertIn("HTTP 401", row.message)
        self.assertNotIn("secret", row.message)
        self.assertEqual(row.deliveries["home_assistant"], "failed")

    @patch("core.notification_channels.http.client.HTTPSConnection")
    def test_private_targets_on_server_urls(self, connection):
        from core.notification_channels import send
        connection.return_value.getresponse.return_value.status = 200
        for name, field, suffix, expected in [
            ("apprise", "config_key", "", "/notify/Private_123"),
            ("apprise", "config_key", "/notify/", "/notify/Private_123"),
            ("ntfy", "topic", "/?priority=4", "/Private_123?priority=4"),
        ]:
            data = dict(provider=name, url="https://example.org" + suffix)
            self.assertEqual(self.configure(**data).status_code, 400)
            self.assertEqual(self.configure(**data, **{field: "../bad"}).status_code, 400)
            self.assertEqual(self.configure(**data, **{field: "Private_123"}).status_code, 200)
            edit = self.post({"action": "edit", "provider": name}, "providers/").json()
            self.assertTrue(edit["has_target"])
            self.assertNotIn("Private_123", str(edit))
            self.assertEqual(self.configure(**data, **{field: ""}).status_code, 200)
            send(NotificationPreferences.objects.get(owner=self.admin), name, "Test")
            self.assertEqual(connection.return_value.request.call_args.args, ("POST", expected))
            self.assertEqual(self.configure(provider=name, url="https://different.example.org").status_code, 400)

    def test_active_removal_cancels_pending_delivery(self):
        self.configure()
        self.select(["gotify", "inbox"])
        self.post({"action": "test"})

        self.assertEqual(self.configure(action="remove").status_code, 200)
        self.assertEqual(Notification.objects.get().deliveries["gotify"], "cancelled")
        response = self.client.get(self.url).json()
        self.assertNotIn("gotify", response["available"])
        self.assertEqual(response["options"]["channels"], ["inbox"])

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
        post.return_value.status_code = 201
        response = self.post({"action": "provider_test", "channel": "push", "subscription": subscription})
        self.assertEqual(response.status_code, 200)
        deliver(response.json()["id"])
        self.assertEqual(Notification.objects.get().deliveries, {"push": "sent"})
        self.assertEqual(NotificationPreferences.objects.get(owner=self.other).subscription, "")
        self.assertFalse(post.call_args.kwargs["allow_redirects"])
        self.assertNotIn(b"New MakerVault notification", post.call_args.kwargs["data"])

    def test_edit_active_destination(self):
        for channel in ("gotify", "apprise", "ntfy", "home_assistant"):
            self.configure(provider=channel)
            self.select([channel, "inbox"])
            data = self.post({"action": "edit", "provider": channel}, "providers/").json()
            self.assertEqual(data, {"url": "https://example.org/private/message", "has_token": True})
            self.assertEqual(self.configure(provider=channel, keep_token=True, token="").status_code, 200)
            self.assertEqual(self.configure(provider=channel, url="https://new.example.org",
                                            keep_token=True, token="").status_code, 400)
            self.assertEqual(self.configure(provider=channel, url="https://new.example.org",
                                            config_key="config", topic="topic").status_code, 200)
            self.assertEqual(self.client.get(self.url).json()["options"]["channels"], [channel, "inbox"])
            self.assertEqual(self.configure(provider=channel, action="remove").status_code, 200)

    @patch("core.notification_channels.send", return_value=True)
    def test_direct_before_enabling_and_per_provider_limit(self, send):
        self.assertEqual(self.post({"action": "provider_test", "channel": "gotify"}).status_code, 400)
        for channel in ("gotify", "apprise", "ntfy", "home_assistant"):
            self.configure(provider=channel)
            request = {"action": "provider_test", "channel": channel}
            response = self.post(request)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(self.post(request).status_code, 429)
            deliver(response.json()["id"])
            self.assertEqual(send.call_args.args[1], channel)
            self.assertEqual(Notification.objects.get(pk=response.json()["id"]).deliveries, {channel: "sent"})
        self.assertEqual(send.call_count, 4)
        self.assertEqual(self.client.get(self.url).json()["options"]["channels"], [])

    def test_edit_cancels_old_queue(self):
        self.configure()
        self.configure(provider="ntfy")
        self.select(["gotify", "ntfy"])
        self.post({"action": "test"})
        self.configure(url="https://new.example.org/message")
        self.assertEqual(Notification.objects.get().deliveries, {"gotify": "cancelled", "ntfy": "pending"})

    def test_push_contact_and_removal(self):
        self.post({"action": "push", "contact": "admin@example.org"}, "providers/")
        original = NotificationPushKey.objects.get().public_key
        payload = {"action": "save", "provider": "push", "contact": "new@example.org"}
        self.assertEqual(self.post(payload, "providers/").status_code, 200)
        self.assertEqual(NotificationPushKey.objects.get().public_key, original)
        self.assertEqual(self.post({"action": "edit", "provider": "push"}, "providers/").json(),
                         {"contact": "new@example.org"})
        prefs = NotificationPreferences.objects.create(owner=self.other, subscription="test",
                                                        options={"channels": ["push", "inbox"]})
        remove = {"action": "remove", "provider": "push"}
        self.assertEqual(self.post(remove, "providers/").status_code, 400)
        self.assertEqual(self.post(dict(remove, confirm_instance=True), "providers/").status_code, 200)
        prefs.refresh_from_db()
        self.assertFalse(NotificationPushKey.objects.exists())
        self.assertEqual(prefs.subscription, "")
        self.assertEqual(prefs.options["channels"], ["inbox"])

    def test_remove_before_preferences_have_been_saved(self):
        self.configure()
        self.assertEqual(self.configure(action="remove").status_code, 200)
        self.assertEqual(self.select(["inbox"]).status_code, 200)


class EmailDestinationTests(TestCase):
    url = "/api/account/notifications/"

    def setUp(self):
        from allauth.account.models import EmailAddress
        self.user = get_user_model().objects.create_user("maker", "main@example.org")
        self.client.force_login(self.user)
        EmailAddress.objects.create(user=self.user, verified=True, primary=True, email=self.user.email)
        self.alternate = EmailAddress.objects.create(user=self.user, verified=True, email="alerts@example.org")
        EmailAddress.objects.create(user=self.user, verified=False, email="unverified@example.org")
        EmailAddress.objects.create(user=get_user_model().objects.create_user("other"),
                                    verified=True, email="private@example.org")

    def assign(self, email):
        return self.client.post(self.url, {"action": "assign_email", "email": email},
                                content_type="application/json")

    def test_verified_address_only_and_recheck_at_send(self):
        from django.core import mail
        from core.notification_channels import send
        data = self.client.get(self.url).json()
        self.assertEqual(data["notification_email"], self.user.email)
        self.assertEqual(data["verified_emails"], [self.user.email, self.alternate.email])
        for address in ("private@example.org", "unverified@example.org", "", None):
            self.assertEqual(self.assign(address).status_code, 400)
        self.assertEqual(self.assign(self.alternate.email).status_code, 200)
        prefs = NotificationPreferences.objects.get(owner=self.user)
        self.assertTrue(send(prefs, "email", "Hello"))
        self.assertEqual(mail.outbox[0].to, [self.alternate.email])
        self.alternate.verified = False
        self.alternate.save()
        self.assertFalse(send(prefs, "email", "Hello again"))
        self.assertEqual(len(mail.outbox), 1)

    def test_change_cancels_pending_and_delete_only_disables_email(self):
        from django.utils import timezone
        prefs = NotificationPreferences.objects.create(owner=self.user, enabled_since=timezone.now(),
                                                       options={"channels": ["email", "inbox"]})
        row = Notification.objects.create(owner=self.user, deliveries={"email": "pending"}, next_attempt=timezone.now())
        self.assertEqual(self.assign(self.alternate.email).status_code, 200)
        row.refresh_from_db()
        self.assertEqual(row.deliveries["email"], "cancelled")
        prefs.refresh_from_db()
        self.assertIn("email", prefs.options["channels"])
        self.assertEqual(self.client.post(self.url, {"action": "remove_email"},
                                          content_type="application/json").status_code, 200)
        data = self.client.get(self.url).json()
        self.assertIsNone(data["notification_email"])
        self.assertEqual(data["options"]["channels"], ["inbox"])
        self.assertIn(self.alternate.email, data["verified_emails"])
        self.assertNotIn("email", data["available"])
