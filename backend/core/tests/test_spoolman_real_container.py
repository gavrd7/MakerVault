"""Opt-in, actual loopback-only disposable upstream qualification.

Start the exact containers in .github/workflows/spoolman-auth-qualification.yml.
These tests run the production client, settings models and sync task; no mocked
HTTP, no live inventory, no production URLs or credentials.
"""
import base64
import hashlib
import hmac
import json
import os
import time
from decimal import Decimal
from unittest import skipUnless

import requests
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase

from core.models import ExternalSpoolLink, PrintingIntegrationSetting, Spool
from core.spoolman_client import SpoolmanClient, SpoolmanError, encrypt_secret
from core.tasks import printing_integration_sync_task

UPSTREAM = "http://127.0.0.1:17801"
NG_OPEN = "http://127.0.0.1:17802"
NG_AUTH = "http://127.0.0.1:17803/ci-spoolman"
OIDC_RESOURCE = "https://localhost:18444/protected"
OIDC_ISSUER = "https://localhost:18443/realms/mv-spool-test"


def fixture_client(url, method="none", secret="", options=None, identity=""):
    return SpoolmanClient(url, method=method, options=options or {},
                          encrypted_secret=encrypt_secret(secret) if secret else "",
                          cache_identity=identity)


def base64url(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


@skipUnless(os.getenv("MV_SPOOLMAN_REAL_TEST") == "1", "requires isolated Spoolman CI containers")
class SpoolmanRealContainerTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.machine_token = os.environ["MV_SPOOLMAN_MACHINE_TOKEN"]
        cls.signing_secret = os.environ["MV_SPOOLMAN_SIGNING_SECRET"]
        cls.password = os.environ["MV_SPOOLMAN_TEST_PASSWORD"]
        cls.oauth_secret = os.environ["MV_SPOOLMAN_OAUTH_SECRET"]
        cls.admin = fixture_client(NG_AUTH, "bearer", cls.machine_token)
        for username, role in (("mv-ci-admin", "admin"), ("mv-ci-reader", "readonly")):
            response = cls.admin.request("POST", "/auth/users", json={
                "username": username, "password": cls.password, "role": role,
            })
            if response.status_code not in (200, 201):
                raise AssertionError(f"Disposable account creation failed: HTTP {response.status_code}")

    def _seed(self, client, name, *, archived=False):
        vendor = client.request("POST", "/vendor", json={"name": name})
        self.assertIn(vendor.status_code, (200, 201))
        filament = client.request("POST", "/filament", json={
            "name": name, "vendor_id": vendor.json()["id"], "material": "PLA",
            "density": 1.24, "diameter": 1.75, "weight": 1000,
            "spool_weight": 200, "color_hex": "223344",
        })
        self.assertIn(filament.status_code, (200, 201))
        spool = client.request("POST", "/spool", json={
            "filament_id": filament.json()["id"], "remaining_weight": 700,
            "archived": archived, "location": "CI inventory",
        })
        self.assertIn(spool.status_code, (200, 201))
        return spool.json()["id"]

    def _assert_probe(self, client, version):
        result = client.probe()
        self.assertTrue(result["info"]["version"].lstrip("v").startswith(version))

    def test_standard_and_ng_open(self):
        for url, version in ((UPSTREAM, "0.27.1"), (NG_OPEN, "2026.12.1")):
            with self.subTest(version=version):
                client = fixture_client(url)
                self._assert_probe(client, version)
                spool_id = self._seed(client, f"CI open {version}")
                response = client.request("GET", "/spool", params={"allow_archived": "false"})
                self.assertIn(spool_id, {r["id"] for r in response.json()})

    def test_ng_machine_token_subpath_and_public_health_is_not_auth(self):
        self.assertEqual(requests.get(NG_AUTH + "/api/v1/health", timeout=5).status_code, 200)
        self._assert_probe(self.admin, "2026.12.1")
        for client in (
            fixture_client(NG_AUTH),
            fixture_client(NG_AUTH, "bearer", "wrong-disposable-token"),
        ):
            with self.assertRaises(SpoolmanError):
                client.probe()

    def test_native_password_expired_session_and_readonly(self):
        client = fixture_client(NG_AUTH, "password", self.password,
                                {"username": "mv-ci-admin"}, "actual-password")
        self._assert_probe(client, "2026.12.1")
        # Use the real server-issued user identity, alter only exp, and sign it with
        # this disposable NG's known test-only signing secret. Confirm that the
        # actual server rejects expiry, then that the production client relogs in.
        issued = client._token()
        encoded = issued.split(".")[0]
        payload = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
        payload["exp"] = int(time.time()) - 30
        encoded = base64url(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
        expired = encoded + "." + base64url(hmac.new(
            self.signing_secret.encode(), encoded.encode(), hashlib.sha256,
        ).digest())
        reject = requests.get(NG_AUTH + "/api/v1/spool", timeout=5,
                              headers={"Authorization": "Bearer " + expired})
        self.assertEqual(reject.status_code, 401)
        cache.set(client.key, encrypt_secret(expired), timeout=60)
        self._assert_probe(client, "2026.12.1")
        self.assertNotEqual(client._token(), expired)
        self.assertEqual(self.admin.request("GET", "/auth/me").json()["role"], "admin")

        wrong = fixture_client(NG_AUTH, "password", self.password + "-wrong",
                               {"username": "mv-ci-admin"}, "actual-password-wrong")
        with self.assertRaises(SpoolmanError):
            wrong.probe()
        reader = fixture_client(NG_AUTH, "password", self.password,
                                {"username": "mv-ci-reader"}, "actual-reader")
        self._assert_probe(reader, "2026.12.1")
        self.assertEqual(reader.request("GET", "/auth/me").json()["role"], "readonly")
        spool_id = self._seed(self.admin, "CI readonly")
        with self.assertRaises(SpoolmanError):
            reader.request("PATCH", f"/spool/{spool_id}", json={"remaining_weight": 1})
        self.assertEqual(self.admin.request("GET", f"/spool/{spool_id}").json()["remaining_weight"], 700)

    def test_actual_background_sync_auth_failure_and_archived_records(self):
        active = self._seed(self.admin, "CI active")
        archived = self._seed(self.admin, "CI archived", archived=True)
        owner = get_user_model().objects.create_superuser(
            username="mv-ci-owner", email="mv-ci@example.invalid", password=self.password,
        )
        setting, _ = PrintingIntegrationSetting.objects.update_or_create(
            owner=owner, provider="spoolman", defaults={
                "enabled": True, "endpoint_url": NG_AUTH, "sync_direction": "import",
                "auth_method": "bearer", "auth_secret": encrypt_secret(self.machine_token),
                "auto_sync": True,
            },
        )
        # Direct invocation of the exact Celery task entry point (no broker
        # scheduling simulated). This exercises actual PostgreSQL, Redis, NG.
        result = printing_integration_sync_task(setting.pk, triggered_by="schedule")
        self.assertEqual(result["status"], "connected", result)
        link = ExternalSpoolLink.objects.get(
            spool__owner=owner, provider="spoolman", external_id=str(active),
        )
        self.assertEqual(link.spool.remaining_weight_g, Decimal("700"))
        self.assertFalse(ExternalSpoolLink.objects.filter(
            spool__owner=owner, provider="spoolman", external_id=str(archived),
        ).exists())
        setting.refresh_from_db()
        self.assertEqual(setting.last_sync_triggered_by, "schedule")
        self.assertIsNotNone(setting.next_sync_at)
        setting.sync_direction = "export"
        setting.save(update_fields=["sync_direction"])
        spool = link.spool
        spool.remaining_weight_g = Decimal("650")
        spool.save(update_fields=["remaining_weight_g"])
        result = printing_integration_sync_task(setting.pk, triggered_by="schedule")
        self.assertEqual(result["status"], "connected", result)
        self.assertEqual(self.admin.request("GET", f"/spool/{active}").json()["remaining_weight"], 650)
        self.assertTrue(self.admin.request("GET", f"/spool/{archived}").json()["archived"])

        setting.sync_direction = "bidirectional"
        setting.auth_secret = encrypt_secret("incorrect-machine-token")
        setting.save(update_fields=["sync_direction", "auth_secret"])
        prior_count = Spool.objects.filter(owner=owner).count()
        result = printing_integration_sync_task(setting.pk, triggered_by="schedule")
        self.assertEqual(result["status"], "error", result)
        self.assertEqual(Spool.objects.filter(owner=owner).count(), prior_count)
        spool.refresh_from_db()
        self.assertEqual(spool.remaining_weight_g, Decimal("650"))
        self.assertEqual(self.admin.request("GET", f"/spool/{active}").json()["remaining_weight"], 650)
        self.assertNotIn("incorrect-machine-token", str(result))

        # Restore the valid credential and delete the linked local record through
        # the actual MakerVault API: the next two-way sync must respect its
        # tombstone and must not resurrect or recreate the remote inventory.
        setting.auth_secret = encrypt_secret(self.machine_token)
        setting.save(update_fields=["auth_secret"])
        self.client.force_login(owner)
        deleted = self.client.delete(f"/api/printing/spools/{spool.pk}/")
        self.assertEqual(deleted.status_code, 200)
        setting.refresh_from_db()
        self.assertIn(str(active), setting.config["ignored_external_ids"])
        result = printing_integration_sync_task(setting.pk, triggered_by="schedule")
        self.assertEqual(result["status"], "connected", result)
        self.assertFalse(ExternalSpoolLink.objects.filter(
            spool__owner=owner, provider="spoolman", external_id=str(active),
        ).exists())
        self.assertEqual(self.admin.request("GET", f"/spool/{active}").json()["remaining_weight"], 650)

    def test_actual_keycloak_client_credentials_through_tls_gateway(self):
        self.assertEqual(requests.get(OIDC_RESOURCE + "/api/v1/spool", timeout=5).status_code, 401)
        options = {"issuer_url": OIDC_ISSUER, "client_id": "makervault-test"}
        client = fixture_client(OIDC_RESOURCE, "oauth", self.oauth_secret, options, "actual-keycloak")
        self._assert_probe(client, "2026.12.1")
        self.assertEqual(client.request("GET", "/spool").status_code, 200)
        bad = fixture_client(OIDC_RESOURCE, "oauth", self.oauth_secret + "-wrong", options, "actual-keycloak-wrong")
        with self.assertRaises(SpoolmanError):
            bad.probe()
