"""Bulk slicer cleanup preserves saved library G-code and source models."""
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase

from core.models import FileAsset, Printer, SliceJob
from core.slicer_job_bulk import REMOVED_GCODE_HISTORY_MESSAGE


class BulkSlicerCleanupTests(TestCase):
    def setUp(self):
        users = get_user_model()
        self.owner = users.objects.create_user(username="bulk-owner", password="unused")
        self.other = users.objects.create_user(username="bulk-other", password="unused")
        for user in (self.owner, self.other):
            user.user_permissions.add(Permission.objects.get(codename="add_fileasset"))
            user.user_permissions.add(Permission.objects.get(codename="delete_slicejob"))
        self.printer = Printer.objects.create(owner=self.owner, name="K2", model="Creality K2")
        self.mesh = FileAsset.objects.create(owner=self.owner, name="cube.stl",
            category="mesh", metadata={"extension": ".stl"})
        self.bulk = "/api/printing/slicer/jobs/bulk-delete/"
        self.clean = "/api/printing/slicer/jobs/remove-unsaved-gcode/"
        self.client.force_login(self.owner)

    def job(self, status="draft", owner=None):
        owner = owner or self.owner
        printer = self.printer if owner == self.owner else Printer.objects.create(
            owner=owner, name="Other printer", model="Generic")
        source = self.mesh if owner == self.owner else FileAsset.objects.create(
            owner=owner, name="other.stl", category="mesh", metadata={"extension": ".stl"})
        return SliceJob.objects.create(owner=owner, input_asset=source, printer=printer,
            engine="crealityprint", engine_version="7.3.1",
            printer_preset="K2", filament_preset="PLA", process_preset="0.20mm",
            nozzle_mm="0.4", status=status)

    def output(self, job, category="other", metadata=None):
        detail = {"generated_by": "makervault-slicer", "extension": ".gcode",
                  "slice_job_id": str(job.pk), "slicer_library_status": "pending"}
        detail.update(metadata or {})
        asset = FileAsset.objects.create(owner=self.owner, name="private.gcode",
            category=category, file="files/private-output.gcode", metadata=detail)
        job.output_asset = asset
        job.save(update_fields=["output_asset"])
        return asset

    def send(self, url, data):
        return self.client.post(url, data=json.dumps(data), content_type="application/json")

    def test_remove_all_drafts_only_and_preserve_sources(self):
        old = [self.job() for _ in range(3)]
        done = self.job("completed")
        other = self.job(owner=self.other)
        result = self.send(self.bulk, {"mode": "drafts", "ids": None})
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(result.json()["deleted"], 3)
        self.assertFalse(SliceJob.objects.filter(pk__in=[j.pk for j in old]).exists())
        self.assertTrue(SliceJob.objects.filter(pk=done.pk).exists())
        self.assertTrue(SliceJob.objects.filter(pk=other.pk).exists())
        self.assertTrue(FileAsset.objects.filter(pk=self.mesh.pk).exists())

    def test_remove_all_completed_slices_preserves_all_gcode(self):
        done = self.job("completed")
        private = self.output(done)
        draft = self.job()
        saved = self.job("completed")
        library = self.output(saved, category="gcode")
        result = self.send(self.bulk, {"mode": "slices", "ids": None})
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(result.json()["deleted"], 2)
        self.assertTrue(SliceJob.objects.filter(pk=draft.pk).exists())
        self.assertTrue(FileAsset.objects.filter(pk__in=[private.pk, library.pk]).count() == 2)

    def test_bulk_cleanup_includes_jobs_older_than_the_list_window(self):
        old_failed = self.job("failed")
        old_completed = self.job("completed")
        old_draft = self.job("draft")
        old_library = self.output(old_completed, category="gcode")
        old_private = self.output(old_failed)
        other_failed = self.job("failed", owner=self.other)
        retained = [self.job(status) for status in ("queued", "running", "cancelled", "stale")]
        # Guaranteed outside the most recent 100, even if created_at
        # timestamp precision differs between databases.
        from datetime import timedelta
        from django.utils import timezone
        SliceJob.objects.filter(pk__in=[old_failed.pk, old_completed.pk, old_draft.pk]).update(
            created_at=timezone.now() - timedelta(days=2))
        for _ in range(100):
            self.job("completed")
        recent_failed = self.job("failed")
        listing = self.client.get("/api/printing/slicer/jobs/")
        self.assertIn("no-store", listing.headers["Cache-Control"])
        newest = listing.json()["jobs"]
        self.assertNotIn(str(old_failed.pk), {row["id"] for row in newest})
        self.assertNotIn(str(old_completed.pk), {row["id"] for row in newest})
        self.assertNotIn(str(old_draft.pk), {row["id"] for row in newest})

        failed = self.send(self.bulk, {"mode": "failed", "ids": None})
        self.assertEqual(failed.status_code, 200, failed.content)
        self.assertCountEqual(failed.json()["deleted_ids"], [str(old_failed.pk), str(recent_failed.pk)])
        self.assertTrue(failed.json()["files_preserved"])
        self.assertTrue(SliceJob.objects.filter(pk=old_completed.pk).exists())
        self.assertTrue(SliceJob.objects.filter(pk=old_draft.pk).exists())
        self.assertTrue(SliceJob.objects.filter(pk=other_failed.pk).exists())

        completed = self.send(self.bulk, {"mode": "slices", "ids": None})
        self.assertEqual(completed.status_code, 200, completed.content)
        self.assertIn(str(old_completed.pk), completed.json()["deleted_ids"])
        self.assertEqual(completed.json()["deleted"], 101)
        drafts = self.send(self.bulk, {"mode": "drafts", "ids": None})
        self.assertEqual(drafts.status_code, 200, drafts.content)
        self.assertEqual(drafts.json()["deleted_ids"], [str(old_draft.pk)])
        self.assertEqual(SliceJob.objects.filter(pk__in=[j.pk for j in retained]).count(), len(retained))
        self.assertEqual(FileAsset.objects.filter(pk__in=[self.mesh.pk, old_library.pk, old_private.pk]).count(), 3)

    def test_clear_removed_gcode_history_only_including_older_jobs(self):
        from datetime import timedelta
        from django.utils import timezone

        def history(owner=None):
            row = self.job("stale", owner=owner)
            row.message = REMOVED_GCODE_HISTORY_MESSAGE
            row.save(update_fields=["message"])
            return row

        old = history()
        SliceJob.objects.filter(pk=old.pk).update(created_at=timezone.now()-timedelta(days=2))
        for _ in range(100):
            self.job("completed")
        recent = history()
        foreign = history(self.other)
        unrelated_stale = self.job("stale")
        linked_stale = history()
        linked_gcode = self.output(linked_stale, category="gcode")
        linked_gcode.file = ""
        linked_gcode.save(update_fields=["file"])
        retained = [foreign, unrelated_stale, linked_stale,
                    *(self.job(status) for status in ("draft", "failed", "cancelled", "queued", "running"))]
        newest = self.client.get("/api/printing/slicer/jobs/").json()["jobs"]
        self.assertNotIn(str(old.pk), {row["id"] for row in newest})
        self.assertTrue(next(row for row in newest if row["id"] == str(recent.pk))["removed_gcode_history"])
        self.assertFalse(next(row for row in newest if row["id"] == str(linked_stale.pk))["removed_gcode_history"])

        response = self.send(self.bulk, {"mode": "removed_gcode_history", "ids": None})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertCountEqual(response.json()["deleted_ids"], [str(old.pk), str(recent.pk)])
        self.assertTrue(response.json()["files_preserved"])
        self.assertEqual(SliceJob.objects.filter(pk__in=[row.pk for row in retained]).count(), len(retained))
        self.assertEqual(SliceJob.objects.filter(owner=self.owner, status="completed").count(), 100)
        self.assertTrue(FileAsset.objects.filter(pk=linked_gcode.pk).exists())
        self.assertTrue(FileAsset.objects.filter(pk=self.mesh.pk).exists())

    def test_remove_failed_cannot_use_ids_to_change_scope(self):
        failed = self.job("failed")
        completed = self.job("completed")
        response = self.send(self.bulk, {"mode": "failed", "ids": [str(completed.pk)]})
        self.assertEqual(response.status_code, 400, response.content)
        self.assertTrue(SliceJob.objects.filter(pk=failed.pk).exists())
        self.assertTrue(SliceJob.objects.filter(pk=completed.pk).exists())

    def test_selected_is_atomic_and_active_job_is_never_deleted(self):
        draft = self.job()
        active = self.job("running")
        result = self.send(self.bulk, {
            "mode": "selected", "ids": [str(draft.pk), str(active.pk)]})
        self.assertEqual(result.status_code, 409, result.content)
        self.assertTrue(SliceJob.objects.filter(pk=draft.pk).exists())
        self.assertTrue(SliceJob.objects.filter(pk=active.pk).exists())
        missing = self.send(self.bulk, {
            "mode": "selected", "ids": [str(draft.pk), str(self.job(owner=self.other).pk)]})
        self.assertEqual(missing.status_code, 409, missing.content)
        self.assertTrue(SliceJob.objects.filter(pk=draft.pk).exists())

    def test_unsaved_private_gcode_only_and_preserve_history(self):
        done = self.job("completed")
        private = self.output(done)
        saved = self.job("completed")
        library = self.output(saved, category="gcode",
            metadata={"slicer_library_status": "saved"})
        bad = self.job("completed")
        malformed = self.output(bad, metadata={"slice_job_id": "not-the-job"})
        with patch("core.slicer_job_bulk.transaction.on_commit") as on_commit:
            result = self.send(self.clean, {})
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(result.json()["removed"], 1)
        self.assertFalse(FileAsset.objects.filter(pk=private.pk).exists())
        self.assertTrue(FileAsset.objects.filter(pk__in=[library.pk, malformed.pk]).count() == 2)
        done.refresh_from_db()
        saved.refresh_from_db()
        self.assertEqual(done.status, "stale")
        self.assertIsNone(done.output_asset_id)
        self.assertEqual(saved.status, "completed")
        self.assertEqual(saved.output_asset_id, library.pk)
        self.assertTrue(on_commit.called)

    def test_thumbnail_parser_uses_embedded_png_and_rejects_invalid_blocks(self):
        import base64
        from core.slicer_job_bulk import _embedded_thumbnail
        png = b"\x89PNG\r\n\x1a\n" + b"dummy"
        data = base64.b64encode(png)
        header = (b"; HEADER_BLOCK_START\n"
            + b"; thumbnail begin 96x96 " + str(len(data)).encode() + b"\n"
            + b"; " + data + b"\n; thumbnail end\n; HEADER_BLOCK_END\n")
        self.assertEqual(_embedded_thumbnail(header), png)
        self.assertIsNone(_embedded_thumbnail(header.replace(b"; thumbnail end", b"; bad end")))
        self.assertIsNone(_embedded_thumbnail(header.replace(
            str(len(data)).encode(), b"999", 1)))
        self.assertIsNone(_embedded_thumbnail(b"; thumbnail begin 96x96 500001\n"))

    def test_saved_slice_preview_prefers_full_resolution_thumbnail(self):
        import base64
        from core.slicer_job_bulk import _embedded_thumbnail
        small = b"\x89PNG\r\n\x1a\nsmall"
        large = b"\x89PNG\r\n\x1a\nlarge"
        def block(size, image):
            payload = base64.b64encode(image)
            return (b"; thumbnail begin " + size
                    + b" " + str(len(payload)).encode() + b"\n"
                    + b"; " + payload + b"\n; thumbnail end\n")
        # Existing printer G-code commonly places the 96px icon before
        # the larger 300px thumbnail. The UI should use the larger asset.
        header = block(b"96x96", small) + block(b"300x300", large)
        self.assertEqual(_embedded_thumbnail(header), large)
        self.assertEqual(_embedded_thumbnail(block(b"96x96", small)), small)

    def test_thumbnail_url_is_private_and_serves_existing_embedded_png(self):
        import base64
        from django.core.files.base import ContentFile
        job = self.job("completed")
        png = b"\x89PNG\r\n\x1a\n" + b"generated-thumbnail"
        encoded = base64.b64encode(png)
        gcode = (b"; thumbnail begin 96x96 " + str(len(encoded)).encode()
            + b"\n; " + encoded + b"\n; thumbnail end\nG1 X0 Y1\n")
        asset = FileAsset(owner=self.owner, name="slice.gcode", category="other",
            metadata={"generated_by": "makervault-slicer", "extension": ".gcode",
                      "slice_job_id": str(job.pk)})
        asset.file.save("slicer-thumbnail-test.gcode", ContentFile(gcode), save=False)
        asset.save()
        self.addCleanup(lambda item=asset: item.file.delete(save=False))
        job.output_asset = asset
        job.save(update_fields=["output_asset"])
        url = "/api/printing/slicer/jobs/" + str(job.pk) + "/thumbnail/"
        image = self.client.get(url)
        self.assertEqual(image.status_code, 200, image.content)
        self.assertEqual(image["Content-Type"], "image/png")
        self.assertEqual(image.content, png)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_bulk_methods_enforce_permission_and_scope(self):
        draft = self.job()
        self.client.force_login(self.other)
        result = self.send(self.bulk, {"mode": "selected", "ids": [str(draft.pk)]})
        self.assertEqual(result.status_code, 409)
        self.assertTrue(SliceJob.objects.filter(pk=draft.pk).exists())
        user = get_user_model().objects.create_user(username="no-bulk-perm")
        self.client.force_login(user)
        self.assertEqual(self.send(self.bulk, {"mode": "drafts", "ids": None}).status_code, 403)
        self.assertEqual(self.send(self.clean, {}).status_code, 403)
