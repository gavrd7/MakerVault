from unittest.mock import Mock, patch

import requests
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings

from core.models import ExternalSpoolLink, FilamentProduct, PrintingIntegrationSetting, Spool
from core.spoolman_client import SpoolmanClient, SpoolmanError, encrypt_secret, validate_url
from core.tasks import printing_integration_sync_task

MEMORY_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
URL = "http://192.168.50.2:7912/spoolman"
SECRET = "example-secret-never-expose"


def response(status, body=None):
    result = Mock(status_code=status)
    result.json.return_value = body
    return result


@override_settings(CACHES=MEMORY_CACHE)
class SpoolmanClientTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def client_for(self, method, options=None):
        return SpoolmanClient(URL, method=method, options=options, encrypted_secret=encrypt_secret(SECRET))

    @patch("core.spoolman_client.requests.get")
    def test_none_uses_legacy_url_and_no_auth(self, get):
        get.side_effect = [response(200, []), response(200, {"version": "0.27.1"})]
        result = SpoolmanClient("http://spoolman.local:7912").probe()
        self.assertEqual(result["info"], {"version": "0.27.1"})
        self.assertNotIn("Authorization", get.call_args.kwargs["headers"])
        self.assertEqual(get.call_args_list[0].args[0], "http://spoolman.local:7912/api/v1/spool")
        self.assertFalse(get.call_args.kwargs["allow_redirects"])

    @patch("core.spoolman_client.requests.get")
    def test_probe_bearer_requires_inventory_and_does_not_follow_redirect(self, get):
        client = self.client_for("bearer")
        get.return_value = response(401, {"message": SECRET})
        with self.assertRaisesRegex(SpoolmanError, "Invalid or expired") as error:
            client.probe()
        self.assertNotIn(SECRET, str(error.exception))
        self.assertEqual(get.call_count, 1)
        self.assertEqual(get.call_args.args[0], URL + "/api/v1/spool")
        self.assertEqual(get.call_args.kwargs["headers"]["Authorization"], "Bearer " + SECRET)
        get.return_value = response(302)
        with self.assertRaisesRegex(SpoolmanError, "redirected"):
            client.probe()
        self.assertFalse(get.call_args.kwargs["allow_redirects"])

    @patch("core.spoolman_client.requests.get")
    @patch("core.spoolman_client.requests.post")
    def test_password_cache_and_one_renewal(self, post, get):
        post.side_effect = [response(200, {"access_token": "first-token", "token_type": "bearer"}),
                            response(200, {"access_token": "second-token", "token_type": "bearer"})]
        client = self.client_for("password", {"username": "worker"})
        get.side_effect = [response(200, []), response(401), response(200, [])]
        client.request("GET", "/spool")
        client.request("GET", "/spool")
        self.assertEqual(post.call_count, 2)
        self.assertEqual(post.call_args.args[0], URL + "/api/v1/auth/login")
        self.assertEqual(post.call_args.kwargs["json"], {"username": "worker", "password": SECRET})
        self.assertNotIn("second-token", cache.get(client.key))
        self.assertEqual(get.call_args.kwargs["headers"]["Authorization"], "Bearer second-token")

    @patch("core.spoolman_client.requests.post")
    def test_invalid_password_is_rate_limited(self, post):
        post.return_value = response(401, {"detail": SECRET})
        client = self.client_for("password", {"username": "worker"})
        for _ in range(2):
            with self.assertRaises(SpoolmanError) as error:
                client.request("GET", "/spool")
            self.assertNotIn(SECRET, str(error.exception))
        # Re-saving an identical password creates new ciphertext but must
        # not circumvent the shared credential failure backoff.
        with self.assertRaisesRegex(SpoolmanError, "Recent authentication failed"):
            self.client_for("password", {"username": "worker"}).request("GET", "/spool")
        self.assertEqual(post.call_count, 1)

    @patch("core.spoolman_client.requests.get")
    @patch("core.spoolman_client.requests.post")
    def test_probe_requires_native_account_identity_and_reports_readonly(self, post, get):
        post.return_value = response(200, {"access_token": "account-token", "token_type": "bearer"})
        get.side_effect = [response(200, []), response(200, {"version": "2026.12.1"}),
                           response(200, {"built_in": True, "username": "worker", "role": "readonly"})]
        result = self.client_for("password", {"username": "worker"}).probe()
        self.assertEqual(result["info"]["role"], "readonly")

    @patch("core.spoolman_client.requests.patch")
    def test_readonly_write_rejected_without_retry(self, request):
        request.return_value = response(403)
        with self.assertRaisesRegex(SpoolmanError, "denied permission"):
            self.client_for("bearer").request("PATCH", "/spool/42", json={"remaining_weight": 100})
        self.assertEqual(request.call_count, 1)

    @patch("core.spoolman_client.requests.get")
    def test_tls_error_redaction(self, get):
        get.side_effect = requests.exceptions.SSLError(SECRET)
        with self.assertRaisesRegex(SpoolmanError, "TLS certificate") as error:
            self.client_for("bearer").probe()
        self.assertNotIn(SECRET, str(error.exception))

    @patch("core.spoolman_client.socket.getaddrinfo", return_value=[(None, None, None, None, ("192.168.50.3", 443))])
    @patch("core.spoolman_client.requests.get")
    @patch("core.spoolman_client.requests.post")
    def test_oauth_discovery_client_credentials_and_renewal(self, post, get, _):
        issuer = "https://identity.example.test/realm"
        metadata = {"issuer": issuer, "token_endpoint": issuer + "/token",
                    "grant_types_supported": ["client_credentials"], "token_endpoint_auth_methods_supported": ["client_secret_post"]}
        get.side_effect = [response(200, metadata), response(200, []), response(200, metadata), response(200, [])]
        post.side_effect = [response(200, {"access_token": "oauth-token", "token_type": "Bearer", "expires_in": 90}),
                            response(200, {"access_token": "renewed-token", "token_type": "Bearer", "expires_in": 90})]
        client = self.client_for("oauth", {"issuer_url": issuer, "client_id": "mv", "scopes": "inventory", "audience": "spoolman"})
        client.request("GET", "/spool")
        cache.delete(client.key)
        client.request("GET", "/spool")
        self.assertEqual(post.call_count, 2)
        self.assertEqual(post.call_args.kwargs["data"], {"grant_type": "client_credentials", "scope": "inventory", "audience": "spoolman", "client_id": "mv", "client_secret": SECRET})
        self.assertEqual(get.call_args.kwargs["headers"]["Authorization"], "Bearer renewed-token")

    @patch("core.spoolman_client.socket.getaddrinfo", return_value=[(None, None, None, None, ("192.168.50.3", 443))])
    @patch("core.spoolman_client.requests.get")
    @patch("core.spoolman_client.requests.post")
    def test_oauth_rejects_cross_origin_token_endpoint(self, post, get, _):
        issuer = "https://identity.example.test/realm"
        get.return_value = response(200, {"issuer": issuer, "token_endpoint": "https://evil.example.test/token"})
        client = self.client_for("oauth", {"issuer_url": issuer, "client_id": "mv"})
        with self.assertRaisesRegex(SpoolmanError, "share the verified issuer origin"):
            client.request("GET", "/spool")
        post.assert_not_called()

    def test_auth_url_constraints(self):
        for url in ("http://example.com", "http://169.254.169.254", "https://user:secret@example.com", "https://example.com/?token=secret", "https://example.com/#secret"):
            with self.subTest(url=url), self.assertRaises(SpoolmanError):
                validate_url(url, authenticated=True, resolve=False)


@override_settings(CACHES=MEMORY_CACHE)
class SpoolmanAuthSettingsTests(TestCase):
    endpoint = "/api/settings/printing-integrations/spoolman/"

    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_superuser("spoolman-admin", "spool-admin@example.test", "test-password")
        self.client.force_login(self.user)

    def save(self, **data):
        result = self.client.patch(self.endpoint, data=data, content_type="application/json")
        self.assertEqual(result.status_code, 200, result.content)
        return result.json()["item"]

    def configure(self):
        return self.save(enabled=True, endpoint_url=URL, auth_method="bearer", auth_secret=SECRET, auto_sync=True)

    def test_legacy_config_and_encrypted_rotation(self):
        setting = PrintingIntegrationSetting.objects.create(provider="spoolman", owner=self.user, enabled=True, endpoint_url="http://spoolman.local:7912", config={"ignored_external_ids": ["12"]})
        self.assertEqual(setting.auth_method, "none")
        item = self.configure()
        setting.refresh_from_db()
        self.assertNotEqual(setting.auth_secret, SECRET)
        self.assertTrue(item["auth_secret_configured"])
        self.assertNotIn(SECRET, str(item))
        self.assertNotIn(setting.auth_secret, str(item))
        self.assertEqual(setting.config["ignored_external_ids"], ["12"])
        self.save(sync_direction="import")
        setting.refresh_from_db()
        self.assertTrue(setting.auth_secret)
        item = self.save(endpoint_url="http://192.168.50.3:7912")
        self.assertFalse(item["auth_secret_configured"])
        self.assertEqual(item["status"], "not_configured")
        self.save(auth_secret="new-token")
        item = self.save(clear_auth_secret=True)
        self.assertFalse(item["auth_secret_configured"])
        self.assertIsNone(item["next_sync_at"])
        self.save(auth_method="none")
        setting.refresh_from_db()
        self.assertEqual(setting.auth_secret, "")

    @patch("core.spoolman_client.requests.get")
    def test_connection_and_sync_fail_safe(self, get):
        self.configure()
        get.return_value = response(401, {"message": SECRET})
        for action in ("test/", "sync/"):
            result = self.client.post(self.endpoint + action)
            self.assertEqual(result.status_code, 502, result.content)
            self.assertNotIn(SECRET, result.content.decode())
        self.assertEqual(Spool.objects.filter(owner=self.user).count(), 0)
        setting = PrintingIntegrationSetting.objects.get(provider="spoolman", owner=self.user)
        self.assertNotIn(SECRET, setting.last_error)
        get.side_effect = [response(200, []), response(200, {"version": "2026.12.1", "secret": SECRET})]
        result = self.client.post(self.endpoint + "test/")
        self.assertEqual(result.status_code, 200, result.content)
        self.assertNotIn(SECRET, result.content.decode())
        self.assertEqual(result.json()["item"]["config"]["server_info"]["version"], "2026.12.1")

    @patch("core.spoolman_client.requests.get")
    @patch("core.spoolman_client.requests.patch")
    def test_scheduled_auth_failure_preserves_existing_inventory(self, remote_patch, get):
        self.configure()
        setting = PrintingIntegrationSetting.objects.get(provider="spoolman", owner=self.user)
        setting.sync_direction = "bidirectional"
        setting.config = {"ignored_external_ids": ["99"], "pending_reviews": [{"external_id": "88"}]}
        setting.save()
        filament = FilamentProduct.objects.create(name="PLA test", material="PLA")
        spool = Spool.objects.create(owner=self.user, spool_id="SPL-0001", filament=filament, remaining_weight_g=250)
        link = ExternalSpoolLink.objects.create(spool=spool, provider="spoolman", external_id="42")
        get.return_value = response(401, {"message": SECRET})
        result = printing_integration_sync_task.run(setting.pk)
        self.assertEqual(result["status"], "error")
        spool.refresh_from_db()
        setting.refresh_from_db()
        self.assertEqual(spool.remaining_weight_g, 250)
        self.assertTrue(ExternalSpoolLink.objects.filter(pk=link.pk).exists())
        self.assertEqual(setting.config["ignored_external_ids"], ["99"])
        self.assertEqual(setting.config["pending_reviews"], [{"external_id": "88"}])
        remote_patch.assert_not_called()

    def test_non_administrator_cannot_manage_credentials(self):
        user = get_user_model().objects.create_user("regular", password="test-password")
        self.client.force_login(user)
        result = self.client.patch(self.endpoint, data={"auth_method": "bearer", "auth_secret": SECRET}, content_type="application/json")
        self.assertEqual(result.status_code, 403)
        self.assertFalse(PrintingIntegrationSetting.objects.filter(owner=user, provider="spoolman").exists())



class SpoolmanAuthMigrationTests(TransactionTestCase):
    def test_existing_connection_survives_upgrade_and_rollback(self):
        old = [("core", "0102_appearance_mode")]
        new = [("core", "0103_spoolman_authentication")]
        executor = MigrationExecutor(connection)
        targets = executor.loader.graph.leaf_nodes()
        executor.migrate(old)
        try:
            apps = executor.loader.project_state(old).apps
            User = apps.get_model("auth", "User")
            Setting = apps.get_model("core", "PrintingIntegrationSetting")
            owner = User.objects.create(username="legacy-spoolman")
            row = Setting.objects.create(owner=owner, provider="spoolman", enabled=True,
                                         endpoint_url="http://spoolman.local:7912",
                                         sync_direction="bidirectional", auto_sync=True,
                                         config={"ignored_external_ids": ["45"]})
            executor = MigrationExecutor(connection)
            executor.migrate(new)
            Setting = executor.loader.project_state(new).apps.get_model("core", "PrintingIntegrationSetting")
            upgraded = Setting.objects.get(pk=row.pk)
            self.assertEqual(upgraded.auth_method, "none")
            self.assertEqual(upgraded.auth_options, {})
            self.assertEqual(upgraded.auth_secret, "")
            self.assertEqual(upgraded.endpoint_url, row.endpoint_url)
            self.assertEqual(upgraded.config, row.config)
            self.assertEqual(upgraded.sync_direction, "bidirectional")
            self.assertTrue(upgraded.auto_sync)
            executor = MigrationExecutor(connection)
            executor.migrate(old)
            Setting = executor.loader.project_state(old).apps.get_model("core", "PrintingIntegrationSetting")
            self.assertEqual(Setting.objects.get(pk=row.pk).config, row.config)
        finally:
            MigrationExecutor(connection).migrate(targets)
