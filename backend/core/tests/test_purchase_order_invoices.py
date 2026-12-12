from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from core.models import FileAsset, InventoryItem, Project
from core.private_storage import private_storage_key
from core.purchase_order_models import PurchaseOrder
from core.storage_usage import StorageQuotaExceeded

from .test_purchase_orders import BASE, order_payload


class PurchaseOrderInvoiceTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.enterContext(override_settings(MEDIA_ROOT=directory.name, MAKERVAULT_STORAGE_KEY="ab" * 32))
        private_storage_key.cache_clear()
        self.addCleanup(private_storage_key.cache_clear)
        users = get_user_model().objects
        self.owner = users.create_superuser("invoice-owner")
        self.other = users.create_superuser("invoice-other")
        self.client.force_login(self.owner)
        self.project = Project.objects.create(owner=self.owner, name="Workshop")
        response = self.client.post(BASE, order_payload(project_id=str(self.project.pk)), content_type="application/json")
        self.assertEqual(response.status_code, 201, response.content)
        self.order = response.json()["order"]
        self.url = f"{BASE}{self.order['id']}/invoice/"

    def upload(self, name="invoice.pdf", contents=b"%PDF-1.4\nfixture", **fields):
        return self.client.post(self.url, {"file": SimpleUploadedFile(name, contents), **fields})

    def test_upload_is_private_and_saved_once_in_files(self):
        response = self.upload()
        self.assertEqual(response.status_code, 201, response.content)
        shown = response.json()["order"]["invoice"]
        asset = FileAsset.objects.get(pk=shown["id"])
        self.assertIsNone(asset.project_id)
        self.assertEqual(asset.category, "document")
        self.assertTrue(asset.file.name.startswith("private/"))
        self.assertNotIn(b"fixture", Path(asset.file.path).read_bytes())
        self.assertEqual(self.upload().status_code, 200)
        self.assertEqual(FileAsset.objects.count(), 1)
        self.assertIn(shown["id"], [x["id"] for x in self.client.get("/api/files/").json()["rows"]])
        downloaded = self.client.get(shown["url"])
        self.assertEqual(downloaded.status_code, 200)
        self.assertEqual(b"".join(downloaded.streaming_content), b"%PDF-1.4\nfixture")
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(shown["url"]).status_code, 404)
        self.assertEqual(self.upload().status_code, 404)
        self.assertEqual(self.client.delete(self.url).status_code, 404)
        self.assertFalse(InventoryItem.objects.exists())

    def test_project_storage_is_opt_in_and_relink_or_unlink_preserves_files(self):
        first = self.upload()
        self.assertEqual(first.status_code, 201, first.content)
        second = self.upload(name="amended.pdf", contents=b"%PDF-1.4\namended", attach_to_project="1")
        self.assertEqual(second.status_code, 201, second.content)
        invoice = second.json()["order"]["invoice"]
        self.assertEqual(invoice["project_id"], str(self.project.pk))
        self.assertEqual(self.project.files.get().pk, FileAsset.objects.get(pk=invoice["id"]).pk)
        self.assertEqual(self.client.delete(self.url).status_code, 200)
        self.assertIsNone(PurchaseOrder.objects.get(pk=self.order["id"]).invoice_id)
        self.assertEqual(FileAsset.objects.count(), 2)

        third = self.upload(attach_to_project="1")
        self.assertEqual(third.status_code, 201, third.content)
        FileAsset.objects.get(pk=third.json()["order"]["invoice"]["id"]).delete()
        self.assertIsNone(PurchaseOrder.objects.get(pk=self.order["id"]).invoice_id)

    def test_requires_file_and_project_permissions_and_valid_upload(self):
        self.assertEqual(self.upload(name="invoice.svg").status_code, 400)
        with patch("core.purchase_order_invoices.ensure_storage_capacity",
                   side_effect=StorageQuotaExceeded(used_bytes=1, quota_bytes=1, requested_bytes=20, projected_bytes=21)):
            self.assertEqual(self.upload().status_code, 413)
        self.assertFalse(FileAsset.objects.exists())

        limited = get_user_model().objects.create_user("invoice-limited")
        limited.user_permissions.add(Permission.objects.get(codename="change_inventoryitem"))
        project = Project.objects.create(owner=limited, name="Limited project")
        PurchaseOrder.objects.filter(pk=self.order["id"]).update(owner=limited, project=project)
        self.client.force_login(limited)
        self.assertEqual(self.upload().status_code, 403)
        limited.user_permissions.add(Permission.objects.get(codename="add_fileasset"))
        self.assertEqual(self.upload(attach_to_project="1").status_code, 403)
        self.assertEqual(self.upload().status_code, 201)
