from django.contrib.auth import get_user_model
from django.test import TestCase

from core.models import BOMAllocation, BOMItem, InventoryItem, Project, ProjectTemplate


class ProjectTemplateTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser(
            username="template-admin", email="template@example.com", password="test-password")
        self.other = get_user_model().objects.create_superuser(
            username="other-template-admin", email="other@example.com", password="test-password")
        self.client.force_login(self.user)
        self.source = Project.objects.create(owner=self.user, name="Original", status="complete",
                                             due_date="2026-12-01", completed_on="2026-12-01")
        self.line = BOMItem.objects.create(project=self.source, custom_name="Screws", quantity="3.125",
                                           unit_cost="0.1234")
        self.stock = InventoryItem.objects.create(owner=self.user, inventory_id="OTH-1",
                                                   item_type="other", quantity=5)
        BOMAllocation.objects.create(bom_item=self.line, inventory_item=self.stock, quantity=1)

    def post(self, url, payload):
        return self.client.post(url, payload, content_type="application/json")

    def save_template(self, kind="project"):
        response = self.post("/api/project-templates/", {
            "project_id": str(self.source.pk), "name": "Reusable", "kind": kind})
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["template"]["id"]

    def assert_fresh(self, response):
        self.assertEqual(response.status_code, 201, response.content)
        project = Project.objects.get(pk=response.json()["project"]["id"])
        self.assertEqual(project.status, "planning")
        self.assertIsNone(project.due_date)
        self.assertIsNone(project.completed_on)
        self.assertEqual(str(project.bom_items.get().quantity), "3.125")
        self.assertEqual(str(project.bom_items.get().unit_cost), "0.1234")
        self.assertFalse(project.inventory_items.exists())
        self.assertEqual(BOMAllocation.objects.count(), 1)

    def test_clone_preserves_requirements_not_allocations(self):
        self.assert_fresh(self.post(f"/api/projects/{self.source.pk}/clone/", {"name": "Original"}))

    def test_template_survives_source_changes(self):
        template = self.save_template()
        self.line.quantity = 4
        self.line.save()
        self.assert_fresh(self.post(f"/api/project-templates/{template}/apply/", {"name": "New"}))

    def test_bom_template_appends_without_allocating(self):
        template = self.save_template("bom")
        target = Project.objects.create(owner=self.user, name="Target")
        response = self.post(f"/api/project-templates/{template}/apply/", {"project_id": str(target.pk)})
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(str(target.bom_items.get().quantity), "3.125")
        self.assertEqual(BOMAllocation.objects.count(), 1)

    def test_cross_owner_access_denied(self):
        template = self.save_template()
        self.client.force_login(self.other)
        self.assertEqual(self.client.get("/api/project-templates/").json()["rows"], [])
        self.assertEqual(self.client.get(f"/api/project-templates/{template}/").status_code, 404)
        self.assertEqual(self.post(f"/api/project-templates/{template}/apply/", {"name": "Stolen"}).status_code, 404)
        self.assertEqual(self.post(f"/api/projects/{self.source.pk}/clone/", {"name": "Stolen"}).status_code, 404)

    def test_invalid_template_rolls_back_project_creation(self):
        template = ProjectTemplate.objects.get(pk=self.save_template())
        template.snapshot["bom"].append(dict(template.snapshot["bom"][0], quantity="0"))
        template.save()
        before = Project.objects.count()
        response = self.post(f"/api/project-templates/{template.pk}/apply/", {"name": "Invalid"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Project.objects.count(), before)
        self.assertEqual(BOMItem.objects.count(), 1)
