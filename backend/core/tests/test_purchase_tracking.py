from django.contrib.auth import get_user_model
from django.test import TestCase

from core.tests.test_purchase_orders import BASE, order_payload


class PurchaseTrackingTests(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser("tracking-owner"))

    def order(self, **tracking):
        response = self.client.post(BASE, order_payload(**tracking), content_type="application/json")
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["order"]

    def test_known_courier_link_is_fixed_and_tracking_optional(self):
        details = self.order(tracking_courier=" royal mail ", tracking_number=" AA123456789GB ")
        self.assertEqual(details["tracking_courier"], "Royal Mail")
        self.assertEqual(details["tracking_number"], "AA123456789GB")
        self.assertEqual(details["tracking_url"], "https://www.royalmail.com/track-your-item")
        summary = self.client.get(BASE).json()
        self.assertIn("Royal Mail", summary["tracking_couriers"])
        self.assertNotIn("tracking_number", summary["rows"][0])
        self.assertEqual(self.order()["tracking_url"], "")

    def test_unknown_courier_and_number_are_saved_without_link(self):
        details = self.order(tracking_courier="Workshop courier", tracking_number="ITEM-3")
        self.assertEqual((details["tracking_courier"], details["tracking_number"], details["tracking_url"]),
                         ("Workshop courier", "ITEM-3", ""))
        details = self.order(tracking_number="998877")
        patch = self.client.patch(f"{BASE}{details['id']}/", {"tracking_courier": "Evri"}, content_type="application/json")
        self.assertEqual(patch.json()["order"]["tracking_url"], "https://www.evri.com/track-a-parcel/")

    def test_number_is_not_a_link_and_courier_length_is_validated(self):
        for fields in (
            {"tracking_number": "https://example.invalid/pkg"},
            {"tracking_number": "AA123\nBB456"},
            {"tracking_courier": "X" * 81},
            {"tracking_url": "https://example.invalid/pkg"},
        ):
            response = self.client.post(BASE, order_payload(**fields), content_type="application/json")
            self.assertEqual(response.status_code, 400, fields)
