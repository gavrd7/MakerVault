from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.db import close_old_connections
from django.test import Client, TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.utils import timezone

from core.device_api_keys import generate_token
from core.models import ConnectedDevice, DeviceWeighRequest, DeviceWeightMeasurement, FilamentProduct, Spool, UserApiKey


APP = "/api/account/weigh-requests/"
PENDING = "/api/device/v1/pending-work/"
DEVICE = "/api/device/v1/weigh-requests/"


class BrowserWeighRequestFixture:
    def setUp(self):
        cache.clear()
        users = get_user_model().objects
        self.owner = users.create_user(username="request-owner")
        self.other = users.create_user(username="request-other")
        perms = Permission.objects.filter(content_type__app_label="core", codename__in=("view_spool", "change_spool"))
        self.owner.user_permissions.add(*perms)
        self.other.user_permissions.add(*perms)
        product = FilamentProduct.objects.create(name="Workshop PLA", material="PLA")
        self.spool = Spool.objects.create(owner=self.owner, spool_id="PLA-01", filament=product,
                                          initial_weight_g=1000, remaining_weight_g=800)
        product2 = FilamentProduct.objects.create(name="Private PETG", material="PETG")
        self.foreign_spool = Spool.objects.create(owner=self.other, spool_id="PETG-01", filament=product2)
        self.station, self.token = self.station_for(self.owner)
        self.browser = Client()
        self.browser.force_login(self.owner)
        self.id = str(uuid4())
        self.sample = {"gross_weight_g": "784.00", "tare_weight_g": "224.00"}

    def station_for(self, owner, *, kind="filament_scale", scopes=None):
        issued = generate_token()
        key = UserApiKey.objects.create(owner=owner, name="Bench station", identifier=issued.identifier,
                                        secret_digest=issued.digest, scopes=scopes or ["spools:weight"])
        station = ConnectedDevice.objects.create(owner=owner, name=key.name, device_uid=str(uuid4()), api_key=key,
                                                  device_type=kind, capabilities=["weigh_requests"],
                                                  last_seen_at=timezone.now())
        return station, issued.plaintext

    def post(self, url, body, *, client=None, token=None):
        client = client or (self.client if token else self.browser)
        return client.post(url, body, content_type="application/json",
                           **({"HTTP_AUTHORIZATION": "Bearer " + token} if token else {}))

    def begin(self, **overrides):
        return self.post(APP, {"device_id": str(self.station.pk), "spool_id": str(self.spool.pk),
                               "request_id": self.id, **overrides})

    def app(self, action, **kwargs):
        return self.post(APP + self.id + "/", {"action": action, **kwargs})

    def device(self, action, *, token=None, **kwargs):
        return self.post(DEVICE + self.id + "/", {"action": action, **kwargs}, token=token or self.token)

    def poll(self, token=None):
        return self.client.get(PENDING, HTTP_AUTHORIZATION="Bearer " + (token or self.token))

    def ready(self, measurement=None):
        response = self.begin()
        self.assertEqual(response.status_code, 201, response.content)
        response = self.device("accept")
        self.assertEqual(response.status_code, 200, response.content)
        response = self.device("submit", measurement=measurement or self.sample)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["request"]



TEST_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}


@override_settings(DEBUG=True, CACHES=TEST_CACHE)
class BrowserWeighRequestTests(BrowserWeighRequestFixture, TestCase):
    def test_app_weighs_untagged_spool_with_one_confirmed_history_row(self):
        self.assertFalse(self.spool.rfid_uid)
        self.assertEqual(self.begin().status_code, 201)
        self.assertEqual(self.begin().status_code, 200)
        self.assertEqual(DeviceWeighRequest.objects.count(), 1)
        pending = self.poll().json()["weigh_request"]
        self.assertEqual(pending["id"], self.id)
        self.assertEqual(pending["spool"]["spool_id"], "PLA-01")
        self.assertEqual(self.device("submit", measurement=self.sample).json()["code"], "accept_required")
        self.assertEqual(self.device("accept").json()["request"]["status"], "accepted")
        self.assertEqual(self.device("accept").json()["request"]["status"], "accepted")
        response = self.device("submit", measurement=self.sample)
        self.assertEqual(response.status_code, 200, response.content)
        ready = response.json()["request"]
        self.assertNotIn("preview_receipt", response.content.decode())
        self.assertNotIn("request_id", ready["preview"])
        self.assertEqual(ready["preview"]["net_weight_g"], "560.00")
        self.assertEqual(self.device("submit", measurement=self.sample).json()["request"]["preview_id"],
                         ready["preview_id"])
        self.assertEqual(self.device("submit", measurement={**self.sample, "gross_weight_g": "785.00"})
                         .json()["code"], "preview_locked")
        self.spool.refresh_from_db()
        self.assertEqual(self.spool.remaining_weight_g, 800)
        self.assertFalse(DeviceWeightMeasurement.objects.exists())
        confirm = self.app("confirm", preview_id=ready["preview_id"])
        self.assertEqual(confirm.status_code, 201, confirm.content)
        self.assertEqual(confirm.json()["request"]["status"], "confirmed")
        self.assertEqual(self.app("confirm", preview_id=ready["preview_id"]).status_code, 200)
        self.assertEqual(self.app("cancel").status_code, 409)
        self.assertIsNone(self.poll().json()["weigh_request"])
        recovered = self.client.get(DEVICE + self.id + "/", HTTP_AUTHORIZATION="Bearer " + self.token)
        self.assertEqual(recovered.json()["request"]["status"], "confirmed")
        row = DeviceWeightMeasurement.objects.get()
        self.assertEqual(row.confirmed_by, self.owner)
        self.assertEqual(row.api_key, self.station.api_key)
        self.assertEqual(row.previous_spool_weight_g, Decimal("800"))
        self.spool.refresh_from_db()
        self.assertEqual(self.spool.remaining_weight_g, 560)

    def test_token_cannot_bypass_browser_confirmation(self):
        self.ready()
        item = DeviceWeighRequest.objects.get()
        payload = {"request_id": str(item.measurement_request_id), "target_type": "spool",
                   "target_id": str(self.spool.pk), "update_inventory": True,
                   "preview_receipt": item.receipt, **self.sample}
        response = self.post("/api/device/v1/measurements/confirm/", payload, token=self.token)
        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(response.json()["code"], "app_confirmation_required")
        self.assertFalse(DeviceWeightMeasurement.objects.exists())

    def test_distinct_stations_and_owners_cannot_access_request(self):
        self.assertEqual(self.begin(spool_id=str(self.foreign_spool.pk)).status_code, 404)
        foreign, foreign_token = self.station_for(self.other)
        self.assertEqual(self.begin(device_id=str(foreign.pk)).status_code, 404)
        second, second_token = self.station_for(self.owner)
        self.assertEqual(self.begin().status_code, 201)
        self.assertIsNone(self.poll(second_token).json()["weigh_request"])
        self.assertEqual(self.device("accept", token=second_token).status_code, 404)
        self.assertEqual(self.device("accept", token=foreign_token).status_code, 404)
        self.assertEqual(self.begin(device_id=str(second.pk), request_id=str(uuid4())).json()["code"], "spool_busy")
        impersonating = Client()
        impersonating.force_login(self.other)
        self.assertEqual(impersonating.get(APP + self.id + "/").status_code, 404)
        self.assertEqual(self.post(APP + self.id + "/", {"action": "cancel"},
                                   client=impersonating).status_code, 404)

    def test_missing_tare_offline_expiry_and_cancellation(self):
        self.station.last_seen_at = timezone.now() - timedelta(minutes=4)
        self.station.save(update_fields=("last_seen_at",))
        response = self.begin()
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "station_offline")
        self.station.last_seen_at = timezone.now()
        self.station.save(update_fields=("last_seen_at",))
        self.assertEqual(self.begin().status_code, 201)
        self.assertEqual(self.device("accept").status_code, 200)
        bad = self.device("submit", measurement={**self.sample, "tare_weight_g": "0"})
        self.assertEqual(bad.status_code, 422, bad.content)
        self.assertEqual(bad.json()["code"], "tare_required")
        reading = self.device("submit", measurement={"gross_weight_g": "560.00", "tare_weight_g": "0",
                                                     "weighing_mode": "session_tared"})
        self.assertEqual(reading.status_code, 200, reading.content)
        self.assertEqual(reading.json()["request"]["preview"]["net_weight_g"], "560.00")
        self.assertEqual(self.app("cancel").json()["request"]["status"], "cancelled")
        self.assertEqual(self.app("cancel").status_code, 200)
        self.assertFalse(DeviceWeightMeasurement.objects.exists())
        self.id = str(uuid4())
        self.assertEqual(self.begin().status_code, 201)
        DeviceWeighRequest.objects.filter(request_id=self.id).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.browser.get(APP + self.id + "/").json()["request"]["status"], "expired")
        self.assertEqual(self.device("accept").status_code, 410)
        self.assertTrue(self.poll().json()["weigh_request"] is None)

    def test_inventory_change_requires_fresh_preview_and_confirmation(self):
        prior = self.ready()
        Spool.objects.filter(pk=self.spool.pk).update(remaining_weight_g=750)
        stale = self.app("confirm", preview_id=prior["preview_id"])
        self.assertEqual(stale.status_code, 409, stale.content)
        self.assertEqual(stale.json()["code"], "stale_inventory")
        self.assertFalse(DeviceWeightMeasurement.objects.exists())
        self.assertEqual(self.poll().json()["weigh_request"]["status"], "accepted")
        latest = self.device("submit", measurement=self.sample).json()["request"]
        self.assertNotEqual(latest["preview_id"], prior["preview_id"])
        self.assertEqual(self.app("confirm", preview_id=prior["preview_id"]).status_code, 409)
        self.assertEqual(self.app("confirm", preview_id=latest["preview_id"]).status_code, 201)

    def test_revoked_or_replaced_key_cannot_finish_queued_work(self):
        prior = self.ready()
        key = self.station.api_key
        key.revoked_at = timezone.now()
        key.save(update_fields=("revoked_at",))
        self.assertEqual(self.app("confirm", preview_id=prior["preview_id"]).json()["code"], "station_unavailable")
        self.assertEqual(self.device("cancel").status_code, 401)
        replacement, replacement_token = self.station_for(self.owner)
        replacement_key = replacement.api_key
        replacement.delete()
        self.station.api_key = replacement_key
        self.station.save(update_fields=("api_key",))
        self.assertIsNone(self.poll(replacement_token).json()["weigh_request"])
        self.assertEqual(self.device("accept", token=replacement_token).status_code, 404)
        self.assertFalse(DeviceWeightMeasurement.objects.exists())

    def test_session_and_bearer_are_not_interchangeable_and_terminal_format_is_preserved(self):
        self.assertEqual(self.begin().status_code, 201)
        self.assertEqual(self.browser.get(PENDING).status_code, 401)
        response = self.client.get(APP + self.id + "/", HTTP_AUTHORIZATION="Bearer " + self.token)
        self.assertEqual(response.status_code, 302)
        terminal, token = self.station_for(self.owner, kind="rfid_terminal", scopes=["tags:read"])
        self.assertEqual(self.poll(token).json(), {"registration": None, "ndef_write": None,
                                                  "lookup": None, "operation": None})
        self.assertEqual(self.begin(device_id=str(terminal.pk), request_id=str(uuid4())).status_code, 409)


@override_settings(DEBUG=True, CACHES=TEST_CACHE)
class ConcurrentWeighRequestTests(BrowserWeighRequestFixture, TransactionTestCase):
    @skipUnlessDBFeature("has_select_for_update")
    def test_two_browser_confirmations_create_one_measurement(self):
        reading = self.ready()
        barrier = Barrier(2)

        def confirm():
            close_old_connections()
            try:
                browser = Client()
                browser.force_login(get_user_model().objects.get(pk=self.owner.pk))
                barrier.wait(timeout=10)
                response = self.post(APP + self.id + "/", {"action": "confirm", "preview_id": reading["preview_id"]},
                                     client=browser)
                return response.status_code, response.json()
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: confirm(), range(2)))
        self.assertEqual(sorted(code for code, _ in results), [200, 201], results)
        self.assertEqual({data["request"]["measurement"]["measurement_id"] for _, data in results},
                         {str(DeviceWeightMeasurement.objects.get().pk)})
        self.spool.refresh_from_db()
        self.assertEqual(self.spool.remaining_weight_g, 560)
