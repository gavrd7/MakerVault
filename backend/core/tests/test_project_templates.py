from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from PIL import Image

from core.models import BOMAllocation, BOMItem, FileAsset, InventoryItem, Project, ProjectTemplate, UserStorageProfile


class ProjectTemplateTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser(
            username="template-admin", email="template@example.com", password="test-password")
        self.other = get_user_model().objects.create_superuser(
            username="other-template-admin", email="other@example.com", password="test-password")
        self.client.force_login(self.user)
        media = TemporaryDirectory()
        self.addCleanup(media.cleanup)
        media_setting = override_settings(MEDIA_ROOT=media.name)
        media_setting.enable()
        self.addCleanup(media_setting.disable)
        self.media = Path(media.name)
        self.source = Project.objects.create(owner=self.user, name="Original", status="complete", priority=2,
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
        self.assertEqual(project.priority, 2)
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

    def requirement(self, **changes):
        return {"board_id": None, "component_id": None, "custom_name": "Taps",
                "quantity": "2.125", "unit": "item", "unit_cost": "1.2345",
                "currency": "GBP", "notes": "Keep separate", **changes}

    def test_standalone_bom_template_snapshot_can_be_edited_and_applied(self):
        response = self.post("/api/project-templates/", {
            "name": "Bench tools", "kind": "bom", "snapshot": {"bom": [self.requirement()]}})
        self.assertEqual(response.status_code, 201, response.content)
        saved = response.json()["template"]
        self.assertNotIn("snapshot", self.client.get("/api/project-templates/").json()["rows"][0])
        path = f"/api/project-templates/{saved['id']}/"
        body = {"snapshot": {"bom": [self.requirement(quantity="4.875")]},
                "expected_updated_at": saved["updated_at"]}
        update = self.client.patch(path, body, content_type="application/json")
        self.assertEqual(update.status_code, 200, update.content)
        stale = self.client.patch(path, body, content_type="application/json")
        self.assertEqual(stale.status_code, 409, stale.content)
        self.assertEqual(self.post(path + "apply/", {"project_id": str(self.source.id),
                         "expected_updated_at": saved["updated_at"]}).status_code, 409)
        valid = self.post(path + "apply/", {"project_id": str(self.source.id),
                          "expected_updated_at": update.json()["template"]["updated_at"]})
        self.assertEqual(valid.status_code, 201, valid.content)
        self.assertEqual(str(self.source.bom_items.get(custom_name="Taps").quantity), "4.875")
        self.assertEqual(BOMAllocation.objects.count(), 1)

    def test_malformed_template_input_is_a_validation_error(self):
        for body in [
            {"name": "Bad", "kind": "bom", "project_id": "not-a-uuid"},
            {"name": "Bad", "kind": "bom", "snapshot": {"bom": [self.requirement(quantity="NaN")]}},
            {"name": "Bad", "kind": "bom", "snapshot": {"bom": [self.requirement(unit_cost="-2")]}},
            {"name": "Bad", "kind": "bom", "snapshot": {"bom": [self.requirement(board_id="bad")]}},
            {"name": "Bad", "kind": "bom", "snapshot": {"bom": [self.requirement(board_id="00000000-0000-0000-0000-000000000001")]}},
            {"name": "Bad", "kind": "project", "snapshot": {"bom": [], "project": {"completed_on": "2026-12-01"}}},
        ]:
            with self.subTest(body=body):
                self.assertEqual(self.post("/api/project-templates/", body).status_code, 400)
        self.assertFalse(ProjectTemplate.objects.exists())

    def test_clone_attachment_copy_is_opt_in_and_independent(self):
        asset = self.attachment()
        self.source.cover_image.save("cover.png", ContentFile(b"fixture-cover"))
        endpoint = f"/api/projects/{self.source.pk}/clone/"
        implicit = self.post(endpoint, {"name": "No files"})
        self.assertEqual(implicit.status_code, 201)
        implicit_project = Project.objects.get(pk=implicit.json()["project"]["id"])
        self.assertFalse(implicit_project.files.exists())
        self.assertFalse(implicit_project.cover_image)
        explicit = self.post(endpoint, {"name": "With files", "attachment_ids": [str(asset.pk)], "copy_cover": True})
        self.assertEqual(explicit.status_code, 201, explicit.content)
        project = Project.objects.get(pk=explicit.json()["project"]["id"])
        saved = project.files.get()
        self.assertNotEqual(saved.file.name, asset.file.name)
        self.assertNotEqual(project.cover_image.name, self.source.cover_image.name)
        with saved.file.open() as contents:
            self.assertEqual(contents.read(), b"test asset")
        self.assertIsNone(saved.supersedes_id)
        self.assertNotIn("test_private_metadata", saved.metadata)
        self.assertEqual(BOMAllocation.objects.count(), 1)

    def test_clone_validates_attachment_ownership_permissions_and_removes_rolled_back_files(self):
        asset = self.attachment()
        foreign = Project.objects.create(owner=self.other, name="Other")
        foreign_asset = self.attachment(project=foreign, owner=self.other)
        endpoint = f"/api/projects/{self.source.pk}/clone/"
        denied = self.post(endpoint, {"name": "Foreign attachment", "attachment_ids": [str(foreign_asset.pk)]})
        self.assertEqual(denied.status_code, 400, denied.content)
        baseline = set(self.media.rglob("*.blob"))
        before = Project.objects.count()
        with patch("core.api_views._serialise_project", side_effect=OSError):
            response = self.post(endpoint, {"name": "Storage error", "attachment_ids": [str(asset.pk)]})
        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(set(self.media.rglob("*.blob")), baseline)
        self.assertEqual(Project.objects.count(), before)
        limited = get_user_model().objects.create_user(username="can-clone")
        limited.user_permissions.add(Permission.objects.get(content_type__app_label="core", codename="add_project"))
        owned = Project.objects.create(owner=limited, name="Limited")
        owned_asset = self.attachment(project=owned, owner=limited)
        self.client.force_login(limited)
        self.assertEqual(self.post(f"/api/projects/{owned.pk}/clone/", {
            "name": "Blocked", "attachment_ids": [str(owned_asset.pk)]}).status_code, 403)
        self.assertEqual(self.post(f"/api/projects/{owned.pk}/clone/", {"name": "Allowed"}).status_code, 201)

    def attachment(self, *, project=None, owner=None):
        asset = FileAsset(owner=owner or self.user, project=project or self.source, name="Notes", category="document",
                          metadata={"original_name": "notes.txt", "test_private_metadata": "not copied"})
        asset.file.save("notes.txt", ContentFile(b"test asset"))
        return asset

    def test_clone_copies_existing_sanitised_gallery_photo_without_original_filename(self):
        buffer = BytesIO()
        Image.new("RGB", (8, 8), (40, 90, 150)).save(buffer, format="PNG")
        uploaded = SimpleUploadedFile("reference.png", buffer.getvalue(), content_type="image/png")
        response = self.client.post(f"/api/projects/{self.source.pk}/gallery/", {"image": uploaded})
        self.assertEqual(response.status_code, 201, response.content)
        original = self.source.files.get(category="image")
        self.assertNotIn("original_name", original.metadata)
        cloned = self.post(f"/api/projects/{self.source.pk}/clone/", {
            "name": "Gallery copy", "attachment_ids": [str(original.pk)]})
        self.assertEqual(cloned.status_code, 201, cloned.content)
        duplicate = FileAsset.objects.get(project_id=cloned.json()["project"]["id"])
        self.assertNotEqual(duplicate.file.name, original.file.name)
        self.assertEqual(duplicate.metadata["extension"], ".webp")
        with original.file.open() as old, duplicate.file.open() as new:
            self.assertEqual(new.read(), old.read())

    def test_clone_refuses_attachment_when_owner_quota_cannot_fit_copy(self):
        asset = self.attachment()
        UserStorageProfile.objects.update_or_create(
            user=self.user, defaults={"quota_override_bytes": asset.file.size, "quota_unlimited": False})
        before = set(self.media.rglob("*.blob"))
        response = self.post(f"/api/projects/{self.source.pk}/clone/", {
            "name": "Over quota", "attachment_ids": [str(asset.pk)]})
        self.assertEqual(response.status_code, 413, response.content)
        self.assertFalse(Project.objects.filter(name="Over quota").exists())
        self.assertEqual(set(self.media.rglob("*.blob")), before)

    def test_clone_refuses_stale_project_preview(self):
        reviewed = self.source.updated_at.isoformat()
        self.source.summary = "Updated after preview"
        self.source.save(update_fields=["summary", "updated_at"])
        response = self.post(f"/api/projects/{self.source.pk}/clone/", {
            "name": "Stale preview", "expected_updated_at": reviewed})
        self.assertEqual(response.status_code, 409, response.content)
        self.assertFalse(Project.objects.filter(name="Stale preview").exists())
