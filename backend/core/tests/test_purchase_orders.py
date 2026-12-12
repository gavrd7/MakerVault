from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import threading
import uuid
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import IntegrityError, connection, connections
from django.test import Client, TestCase, TransactionTestCase
from django.utils import timezone

from core.models import BOMAllocation, BOMItem, InventoryItem, Project
from core.purchase_order_models import PurchaseMovement, PurchaseOrder, PurchaseOrderLine
from core.user_admin import purge_user_private_data


BASE = "/api/inventory/orders/"


def order_payload(**kwargs):
    today = timezone.localdate()
    return {
        "supplier": "Workshop supply", "reference": "PO-M3",
        "ordered_on": today.isoformat(), "expected_on": (today + timedelta(days=2)).isoformat(),
        "currency": "GBP", "shipping": "2.20", "fees": "1.20",
        "lines": [{"item_type": "other", "name": "M3 Screws", "quantity": 4, "unit_price": "0.1245"}],
        **kwargs,
    }


class PurchaseOrderTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.owner = user_model.objects.create_superuser("purchase-owner")
        self.other = user_model.objects.create_superuser("purchase-other")
        self.client.force_login(self.owner)

    def make(self, **kwargs):
        response = self.client.post(BASE, order_payload(**kwargs), content_type="application/json")
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["order"]

    def move(self, order, **data):
        defaults = {"action": "receive", "line_id": order["lines"][0]["id"], "quantity": 1, "request_id": str(uuid.uuid4())}
        if data.get("action", "receive") == "receive" and not data.get("inventory_id"):
            defaults["location"] = "Workshop drawer"
        return self.client.post(f"{BASE}{order['id']}/move/", {**defaults, **data}, content_type="application/json")

    def test_receipt_and_replay_use_only_actual_stock(self):
        order = self.make()
        self.assertEqual(order["state"], "ordered")
        self.assertEqual(order["incoming_quantity"], 4)
        self.assertEqual(order["total"], "3.8980")
        self.assertFalse(InventoryItem.objects.exists())
        key = str(uuid.uuid4())
        once = self.move(order, quantity=2, request_id=key)
        self.assertEqual(once.status_code, 201, once.content)
        row = once.json()["order"]
        self.assertEqual(row["state"], "partially_received")
        self.assertEqual(row["incoming_quantity"], 2)
        self.assertEqual(InventoryItem.objects.count(), 2)
        self.assertEqual(list(InventoryItem.objects.values_list("quantity", flat=True)), [1, 1])
        replay = self.move(order, quantity=2, request_id=key)
        self.assertEqual(replay.status_code, 200, replay.content)
        self.assertTrue(replay.json()["replayed"])
        conflicting = self.move(order, quantity=1, request_id=key)
        self.assertEqual(conflicting.status_code, 409)
        self.assertEqual(self.move(order, quantity=3).status_code, 409)
        done = self.move(order, quantity=2)
        self.assertEqual(done.status_code, 201, done.content)
        self.assertEqual(done.json()["order"]["state"], "received")
        self.assertFalse(BOMAllocation.objects.exists())

    def test_receipt_can_create_available_inventory_without_location(self):
        order = self.make()
        body = {"action": "receive", "line_id": order["lines"][0]["id"], "quantity": 1,
                "request_id": str(uuid.uuid4())}
        url = f"{BASE}{order['id']}/move/"
        result = self.client.post(url, body, content_type="application/json")
        self.assertEqual(result.status_code, 201, result.content)
        self.assertEqual(result.json()["order"]["incoming_quantity"], 3)
        stock = InventoryItem.objects.get(owner=self.owner)
        self.assertEqual(stock.location, "")
        self.assertEqual(stock.status, "available")
        self.assertEqual(stock.quantity, 1)
        self.assertIsNone(stock.project_id)
        self.assertFalse(BOMAllocation.objects.exists())

        replay = self.client.post(url, {**body, "location": ""}, content_type="application/json")
        self.assertEqual(replay.status_code, 200, replay.content)
        self.assertTrue(replay.json()["replayed"])
        self.assertEqual(InventoryItem.objects.count(), 1)

    def test_receipt_and_return_to_grouped_stock_preserves_other_allocations(self):
        order = self.make()
        owned = InventoryItem.objects.create(owner=self.owner, inventory_id="OTH-LEGACY", item_type="other",
                                             custom_name="M3 Screws", quantity=3)
        result = self.move(order, inventory_id=str(owned.pk), quantity=3)
        self.assertEqual(result.status_code, 201, result.content)
        owned.refresh_from_db()
        self.assertEqual(owned.quantity, 6)
        receipt = result.json()["movement"]["inventory"][0]["id"]
        project = Project.objects.create(owner=self.owner, name="Fixture")
        bom = BOMItem.objects.create(project=project, custom_name="M3 Screws", quantity=5)
        BOMAllocation.objects.create(bom_item=bom, inventory_item=owned, quantity=5)
        self.assertEqual(self.move(order, action="return", receipt_delta_id=receipt, quantity=2).status_code, 409)
        ok = self.move(order, action="return", receipt_delta_id=receipt, quantity=1)
        self.assertEqual(ok.status_code, 201, ok.content)
        self.assertEqual(ok.json()["order"]["incoming_quantity"], 1)
        owned.refresh_from_db()
        self.assertEqual(owned.quantity, 5)
        self.assertEqual(owned.bom_allocations.get().quantity, 5)

    def test_cancel_partial_order_preserves_receipts_and_permits_explicit_return(self):
        order = self.make()
        result = self.move(order)
        self.assertEqual(result.status_code, 201, result.content)
        cancel = self.client.post(f"{BASE}{order['id']}/cancel/", {}, content_type="application/json")
        self.assertEqual(cancel.json()["order"]["state"], "cancelled")
        self.assertEqual(cancel.json()["order"]["incoming_quantity"], 0)
        self.assertEqual(self.move(order).status_code, 409)
        receipt = result.json()["movement"]["inventory"][0]["id"]
        returned = self.move(order, action="return", receipt_delta_id=receipt)
        self.assertEqual(returned.status_code, 201, returned.content)
        self.assertEqual(returned.json()["order"]["returned_quantity"], 1)
        self.assertEqual(returned.json()["order"]["state"], "cancelled")
        stock = InventoryItem.objects.get()
        self.assertEqual(stock.quantity, 0)
        self.assertEqual(stock.status, "retired")
        self.assertEqual(self.move(order, action="return", receipt_delta_id=receipt).status_code, 409)
        self.assertEqual(PurchaseMovement.objects.count(), 2)

    def test_cancel_one_line_preserves_received_stock_and_other_incoming_lines(self):
        line = order_payload()["lines"][0]
        order = self.make(lines=[line, {**line, "name": "M3 Washers", "quantity": 2}])
        first, second = (row["id"] for row in order["lines"])
        cancel = f"{BASE}{order['id']}/cancel/"
        original_receipt = self.move(order, line_id=first)
        self.assertEqual(original_receipt.status_code, 201)
        for _ in range(2):
            response = self.client.post(cancel, {"line_id": first}, content_type="application/json")
            self.assertEqual(response.status_code, 200, response.content)
            row = response.json()["order"]
            self.assertEqual((row["state"], row["incoming_quantity"], row["cancelled_quantity"]), ("partially_received", 2, 3))
            self.assertEqual(row["lines"][0]["received_quantity"], 1)
            self.assertEqual(row["lines"][1]["incoming_quantity"], 2)
        self.assertEqual(InventoryItem.objects.count(), 1)
        self.assertEqual(PurchaseMovement.objects.count(), 1)
        self.assertEqual(self.move(order, line_id=first).status_code, 409)
        self.assertEqual(self.client.patch(f"{BASE}{order['id']}/", {"lines": [line]}, content_type="application/json").status_code, 409)
        receipt = self.move(order, line_id=second, quantity=2)
        self.assertEqual(receipt.status_code, 201, receipt.content)
        self.assertEqual(receipt.json()["order"]["incoming_quantity"], 0)
        self.assertEqual(receipt.json()["order"]["cancelled_quantity"], 3)
        self.assertEqual(InventoryItem.objects.count(), 3)

    def test_line_cancellation_validates_owner_permissions_and_positive_balance(self):
        order = self.make()
        line_id = order["lines"][0]["id"]
        cancel = f"{BASE}{order['id']}/cancel/"
        outsider = self.make()
        self.assertEqual(self.client.post(cancel, {"line_id": outsider["lines"][0]["id"]}, content_type="application/json").status_code, 404)
        self.assertEqual(self.client.post(cancel, {"line_id": None}, content_type="application/json").status_code, 400)
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(cancel, {"line_id": line_id}, content_type="application/json").status_code, 404)
        viewer = get_user_model().objects.create_user("cancel-viewer")
        self.client.force_login(viewer)
        self.assertEqual(self.client.post(cancel, {"line_id": line_id}, content_type="application/json").status_code, 403)
        self.client.force_login(self.owner)
        self.assertEqual(self.move(order, quantity=4).status_code, 201)
        self.assertEqual(self.client.post(cancel, {"line_id": line_id}, content_type="application/json").status_code, 409)

    def test_ownership_scope_permissions_and_invalid_input(self):
        order = self.make()
        foreign = InventoryItem.objects.create(owner=self.other, inventory_id="OTH-F", item_type="other",
                                               custom_name="M3 Screws", quantity=3)
        self.assertEqual(self.move(order, inventory_id=str(foreign.pk)).status_code, 400)
        self.assertEqual(self.move(order, quantity="NaN").status_code, 400)
        self.assertEqual(self.move(order, request_id="invalid").status_code, 400)
        self.assertEqual(self.client.post(BASE, order_payload(project_id="invalid"), content_type="application/json").status_code, 400)
        foreign_project = Project.objects.create(owner=self.other, name="Foreign")
        self.assertEqual(self.client.post(BASE, order_payload(project_id=str(foreign_project.pk)), content_type="application/json").status_code, 400)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(BASE).json()["rows"], [])
        self.assertEqual(self.client.get(f"{BASE}{order['id']}/").status_code, 404)
        self.assertEqual(self.move(order).status_code, 404)
        viewer = get_user_model().objects.create_user("purchase-viewer")
        self.client.force_login(viewer)
        self.assertEqual(self.client.post(BASE, order_payload(), content_type="application/json").status_code, 403)
        self.assertEqual(self.client.get(BASE).status_code, 200)

    def test_receiving_individual_stock_and_receiving_failure_cannot_leak_updates(self):
        order = self.make()
        item = InventoryItem.objects.create(owner=self.owner, inventory_id="OTH-X", item_type="other",
                                            custom_name="M3 Screws", quantity=1)
        result = self.move(order, inventory_id=str(item.pk), quantity=2)
        self.assertEqual(result.status_code, 400, result.content)
        self.assertEqual(PurchaseMovement.objects.count(), 0)
        self.assertEqual(InventoryItem.objects.count(), 1)

    def test_partial_write_failure_rolls_back_stock_and_idempotency_key(self):
        order = self.make()
        key = str(uuid.uuid4())
        with patch("core.purchase_order_api._record_inventory_history", side_effect=[None, IntegrityError]):
            result = self.move(order, quantity=2, request_id=key)
        self.assertEqual(result.status_code, 409)
        self.assertFalse(PurchaseMovement.objects.exists())
        self.assertFalse(InventoryItem.objects.exists())
        self.assertEqual(self.move(order, quantity=2, request_id=key).status_code, 201)
        self.assertEqual(InventoryItem.objects.count(), 2)

    def test_purchase_permission_and_owner_purge_are_scoped(self):
        order = self.make()
        self.client.force_login(self.other)
        self.make()
        self.client.force_login(self.owner)
        self.assertEqual(self.move(order).status_code, 201)
        output = purge_user_private_data(self.owner)
        self.assertEqual(output["counts_removed"]["purchase_orders"], 1)
        self.assertEqual(PurchaseOrder.objects.get().owner_id, self.other.pk)
        self.assertFalse(PurchaseMovement.objects.exists())

    def test_post_receipt_order_edits_cannot_rewrite_history(self):
        order = self.make()
        self.assertEqual(self.move(order).status_code, 201)
        path = f"{BASE}{order['id']}/"
        self.assertEqual(self.client.patch(path, {"supplier": "Another company"}, content_type="application/json").status_code, 409)
        scheduled = self.client.patch(path, {"expected_on": None}, content_type="application/json")
        self.assertEqual(scheduled.status_code, 200, scheduled.content)
        self.assertIsNone(scheduled.json()["order"]["expected_on"])

    def test_linked_bom_never_allocates(self):
        project = Project.objects.create(owner=self.owner, name="Fixture")
        bom = BOMItem.objects.create(project=project, custom_name="M3 Screws", quantity=5)
        line = dict(order_payload()["lines"][0], bom_item_id=bom.pk)
        order = self.make(project_id=str(project.pk), lines=[line])
        self.assertEqual(order["lines"][0]["bom_item_id"], bom.pk)
        self.assertEqual(self.move(order).status_code, 201)
        self.assertFalse(BOMAllocation.objects.exists())
        self.assertIsNone(InventoryItem.objects.get().project_id)


class ConcurrentPurchaseReceiptTests(TransactionTestCase):
    def test_only_one_concurrent_request_can_receive_last_unit(self):
        if connection.vendor != "postgresql":
            self.skipTest("PostgreSQL transactional row lock check")
        owner = get_user_model().objects.create_user("receiving-race")
        owner.user_permissions.add(Permission.objects.get(content_type__app_label="core", codename="add_inventoryitem"))
        order = PurchaseOrder.objects.create(
            owner=owner, supplier="Supply", currency="GBP", ordered_on=timezone.localdate())
        line = PurchaseOrderLine.objects.create(order=order, item_type="other", name="Item", quantity=1, unit_price="1.00")
        before = threading.Barrier(2)

        def receive():
            try:
                client = Client()
                client.force_login(owner)
                before.wait(10)
                response = client.post(f"{BASE}{order.pk}/move/", {
                    "action": "receive", "line_id": line.pk, "quantity": 1, "request_id": str(uuid.uuid4()),
                    "location": "Drawer",
                }, content_type="application/json")
                return response.status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = pool.submit(receive), pool.submit(receive)
            self.assertCountEqual([first.result(15), second.result(15)], [201, 409])
        self.assertEqual(InventoryItem.objects.filter(owner=owner).count(), 1)
        self.assertEqual(PurchaseMovement.objects.filter(order=order).count(), 1)

    def test_line_cancel_and_receipt_cannot_both_take_the_last_unit(self):
        if connection.vendor != "postgresql":
            self.skipTest("PostgreSQL transactional row lock check")
        owner = get_user_model().objects.create_superuser("cancel-race")
        order = PurchaseOrder.objects.create(
            owner=owner, supplier="Supply", currency="GBP", ordered_on=timezone.localdate())
        line = PurchaseOrderLine.objects.create(order=order, item_type="other", name="Item", quantity=1, unit_price="1.00")
        before = threading.Barrier(2)

        def submit(endpoint, body):
            try:
                client = Client()
                client.force_login(owner)
                before.wait(10)
                return client.post(f"{BASE}{order.pk}/{endpoint}/", body, content_type="application/json").status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            receive = pool.submit(submit, "move", {"action": "receive", "line_id": line.pk, "quantity": 1,
                                                   "request_id": str(uuid.uuid4()), "location": "Drawer"})
            cancel = pool.submit(submit, "cancel", {"line_id": line.pk})
            results = (receive.result(15), cancel.result(15))
        self.assertIn(results, {(201, 409), (409, 200)})
        line.refresh_from_db()
        self.assertEqual(PurchaseMovement.objects.filter(order=order).count(), int(results[0] == 201))
        self.assertEqual(InventoryItem.objects.filter(owner=owner).count(), int(results[0] == 201))
        self.assertEqual(bool(line.cancelled_at), results[1] == 200)
