from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection, connections
from django.test import Client, TestCase, TransactionTestCase

from core.models import (
    BOMAllocation, BOMItem, BOMSubstitution, BoardModel, ComponentCategory,
    ComponentModel, InventoryItem, Project,
)


class BomSubstitutionTests(TestCase):
    def setUp(self):
        users = get_user_model()
        self.owner = users.objects.create_user(username="maker")
        self.owner.user_permissions.add(Permission.objects.get(codename="change_project", content_type__app_label="core"))
        self.foreign = users.objects.create_superuser(username="foreign", email="foreign@example.com", password="not-used")
        self.client.force_login(self.owner)
        self.project = Project.objects.create(owner=self.owner, name="Build")
        category = ComponentCategory.objects.create(name="Resistor", slug="resistor")
        self.specs = {"package": "0603", "footprint": "R0603", "value": "100 Ohm",
                      "voltage_rating": "25 V", "current_rating": "15 mA"}
        self.original = ComponentModel.objects.create(name="Original", category=category, specifications=self.specs)
        self.alternative = ComponentModel.objects.create(name="Alternative", category=category, specifications=self.specs)
        self.item = BOMItem.objects.create(project=self.project, component=self.original, custom_name="Existing label",
                                           quantity=3, unit_cost="0.1250", notes="Original notes")
        self.stock = self.inventory("CMP-1", self.alternative)
        self.endpoint = self.url(self.project, self.item)

    def inventory(self, code, component, **overrides):
        return InventoryItem.objects.create(inventory_id=code, component=component,
            **{"owner": self.owner, "item_type": "component", "quantity": 5, "location": "Box A", **overrides})

    @staticmethod
    def url(project, item):
        return f"/api/projects/{project.pk}/bom/{item.pk}/substitutions/"

    def find(self):
        result = self.client.get(self.endpoint)
        self.assertEqual(result.status_code, 200, result.content)
        return result.json()

    def apply(self, token, **overrides):
        return self.client.post(self.endpoint, {"confirmation": token, "confirmed": True, **overrides},
                                content_type="application/json")

    def test_owner_location_available_stock_and_known_mismatches(self):
        self.inventory("CMP-2", self.alternative, owner=self.foreign)
        self.inventory("CMP-3", self.alternative, status="reserved")
        other_project = Project.objects.create(owner=self.owner, name="Other build")
        allocation_line = BOMItem.objects.create(project=other_project, component=self.alternative, quantity=2)
        BOMAllocation.objects.create(bom_item=allocation_line, inventory_item=self.stock, quantity=2)
        self.inventory("CMP-4", self.alternative, project=other_project)
        mismatch = ComponentModel.objects.create(name="Wrong", category=self.original.category,
                      specifications={**self.specs, "current_rating": "15 MA"})
        self.inventory("CMP-5", mismatch)
        [suggestion] = self.find()["candidates"]
        self.assertEqual(suggestion["inventory_id"], "CMP-1")
        self.assertEqual(suggestion["location"], "Box A")
        self.assertEqual(suggestion["available"], "3.000")
        self.assertEqual(suggestion["classification"], "catalogue_match")

    def test_explicit_apply_preserves_history_never_allocates_and_cannot_replay(self):
        [suggestion] = self.find()["candidates"]
        self.assertEqual(self.apply(suggestion["confirmation"], confirmed=False).status_code, 400)
        response = self.apply(suggestion["confirmation"])
        self.assertEqual(response.status_code, 200, response.content)
        self.item.refresh_from_db()
        self.assertEqual(self.item.component, self.alternative)
        self.assertEqual(self.item.quantity, 3)
        self.assertEqual(self.item.notes, "Original notes")
        self.assertIsNone(self.item.unit_cost)
        self.assertFalse(self.item.allocations.exists())
        history = BOMSubstitution.objects.get()
        self.assertEqual(history.original["catalogue_id"], str(self.original.pk))
        self.assertEqual(history.original["unit_cost"], "0.1250")
        self.assertEqual(history.changed_by, self.owner)
        self.stock.delete()
        self.assertEqual(self.find()["history"][0]["original"]["custom_name"], "Existing label")
        self.assertEqual(self.apply(suggestion["confirmation"]).status_code, 409)

    def test_uncertain_board_needs_acknowledgement(self):
        board = BoardModel.objects.create(name="Required", mcu="ESP32-S3", family="Module", specifications={"voltage": "3.3 V"})
        candidate = BoardModel.objects.create(name="Similar", mcu="ESP32-S3", family="Module", specifications={"voltage": "3.3 V"})
        different = BoardModel.objects.create(name="Different voltage", mcu="ESP32-S3", family="Module", specifications={"voltage": "5 V"})
        self.item.component = None
        self.item.board = board
        self.item.save()
        for idx, model in enumerate((candidate, different)):
            InventoryItem.objects.create(owner=self.owner, inventory_id=f"BRD-{idx}", item_type="board",
                                         board=model, quantity=10)
        [suggestion] = self.find()["candidates"]
        self.assertEqual(suggestion["catalogue_id"], str(candidate.pk))
        self.assertIn("footprint", suggestion["unverified_fields"])
        self.assertEqual(self.apply(suggestion["confirmation"]).status_code, 400)
        self.assertEqual(self.apply(suggestion["confirmation"], reviewed=True).status_code, 200)

    def test_revalidate_and_reject_active_allocations(self):
        [suggestion] = self.find()["candidates"]
        self.stock.location = "Moved"
        self.stock.save()
        self.assertEqual(self.apply(suggestion["confirmation"]).status_code, 409)
        [suggestion] = self.find()["candidates"]
        original = self.inventory("CMP-9", self.original)
        allocation = BOMAllocation.objects.create(bom_item=self.item, inventory_item=original, quantity=1)
        self.assertTrue(self.find()["has_allocations"])
        self.assertEqual(self.apply(suggestion["confirmation"]).status_code, 409)
        self.assertTrue(BOMAllocation.objects.filter(pk=allocation.pk).exists())

    def test_foreign_owner_cannot_list_or_use_confirmation(self):
        [suggestion] = self.find()["candidates"]
        self.client.force_login(self.foreign)
        self.assertEqual(self.client.get(self.endpoint).status_code, 404)
        self.assertEqual(self.apply(suggestion["confirmation"]).status_code, 403)

    def test_units_and_permission_are_checked(self):
        self.item.unit = "metres"
        self.item.save()
        self.assertEqual(self.find()["candidates"], [])
        self.owner.user_permissions.clear()
        self.assertEqual(self.client.get(self.endpoint).status_code, 403)


@skipUnless(connection.vendor == "postgresql", "PostgreSQL row locking required")
class BomSubstitutionConcurrencyTests(TransactionTestCase):
    def test_two_confirmations_record_only_one_replacement(self):
        owner = get_user_model().objects.create_superuser(username="owner", email="owner@example.com", password="not-used")
        project = Project.objects.create(owner=owner, name="Build")
        category = ComponentCategory.objects.create(name="Diodes", slug="diodes")
        specs = {"package": "SOD123", "voltage_rating": "20 V", "current_rating": "1 A"}
        original = ComponentModel.objects.create(name="Diode one", category=category, specifications=specs)
        replacement = ComponentModel.objects.create(name="Diode two", category=category, specifications=specs)
        requirement = BOMItem.objects.create(project=project, component=original, quantity=2)
        stock = InventoryItem.objects.create(owner=owner, inventory_id="CMP-1", component=replacement,
                                             item_type="component", quantity=3)
        endpoint = BomSubstitutionTests.url(project, requirement)
        self.client.force_login(owner)
        [suggestion] = self.client.get(endpoint).json()["candidates"]
        barrier = Barrier(2, timeout=10)

        def apply():
            try:
                client = Client()
                client.force_login(owner)
                barrier.wait()
                return client.post(endpoint, {"confirmation": suggestion["confirmation"],
                    "confirmed": True, "reviewed": True}, content_type="application/json").status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(apply) for _ in range(2)]
            self.assertCountEqual([future.result(timeout=20) for future in futures], [200, 409])
        stock.refresh_from_db()
        self.assertEqual(stock.quantity, 3)
        self.assertEqual(BOMSubstitution.objects.count(), 1)
        self.assertFalse(BOMAllocation.objects.exists())
