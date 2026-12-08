"""Standard Cura SliceJob, private Library and printer admission regressions."""
import json
import os
from pathlib import Path
from unittest import skipUnless
from unittest.mock import MagicMock, patch
import uuid

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import TestCase

from core.models import FileAsset, Printer, PrinterGcodeSubmission, SliceJob
from core.printer_gcode_submission import GcodeSubmissionError, submit
from core.slicer_execution import process_queued_job

SELECTION = {
    "version": "5.14.0", "machine": "creality_ender3",
    "quality": "quality/creality/base/base_global_super.inst.cfg",
    "material": "materials/eryone_pla.xml.fdm_material",
}
BED = {"size_mm": [235, 235], "height_mm": 250, "center_origin": False}
RECEIPT = "a" * 64
JOBS = "/api/printing/slicer/jobs/"
ENABLE = {"MAKERVAULT_CURA_PREVIEW_SLICING": "1", "MAKERVAULT_CURA_OFFLINE_JOBS": "1"}
GCODE = b";FLAVOR:Marlin\n;LAYER:0\nG0 X10 Y10 Z0.2\n;TYPE:WALL-OUTER\nG1 X18 Y10 E0.5\nG1 X18 Y18 E1\n"


@patch.dict(os.environ, ENABLE)
class CuraJobTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.owner = User.objects.create_superuser(username="cura-owner")
        self.other = User.objects.create_superuser(username="other-cura-admin")
        self.printer = Printer.objects.create(owner=self.owner, name="Owned record", model="Ender-3")
        self.other_printer = Printer.objects.create(owner=self.other, name="Foreign", model="Ender-3")
        source = Path(__file__).resolve().parents[3] / "slicer_worker/fixtures/tetrahedron.stl"
        self.raw = source.read_bytes()
        self.asset = self.make_asset(self.owner, "model.stl")
        self.other_asset = self.make_asset(self.other, "foreign.stl")
        self.client.force_login(self.owner)

    def make_asset(self, owner, name):
        row = FileAsset(owner=owner, name=name, category="mesh", metadata={"extension": ".stl"})
        row.file.save(name, ContentFile(self.raw), save=True)
        return row

    def payload(self, **changes):
        return dict({"engine": "cura", "printer_id": str(self.printer.pk), "cura_selection": SELECTION,
                     "plate_objects": [self.item(self.asset, 0)]}, **changes)

    def item(self, asset, x):
        return {"asset_id": str(asset.pk), "instance_id": str(uuid.uuid4()), "x_mm": x, "y_mm": 0,
                "rotation_deg": 0, "scale_percent": 100, "color": "#77aa99"}

    def create_and_start(self, **changes):
        result = self.client.post(JOBS, self.payload(**changes), content_type="application/json")
        self.assertEqual(result.status_code, 201, result.content)
        job = result.json()["job"]
        with patch("core.tasks.execute_slice_job_task.apply_async") as enqueue:
            response = self.client.post(JOBS + job["id"] + "/start/", {}, content_type="application/json")
        self.assertEqual(response.status_code, 202, response.content)
        enqueue.assert_called_once()
        self.assertEqual(enqueue.call_args.kwargs["args"], [job["id"]])
        return job["id"]

    def assert_library_roundtrip(self, job_id):
        row = SliceJob.objects.get(pk=job_id)
        asset = row.output_asset
        self.assertEqual(row.status, "completed")
        self.assertEqual((asset.category, asset.owner_id), ("gcode", self.owner.pk))
        self.assertIs(asset.metadata["printer_submission_verified"], False)
        with asset.file.storage.open(asset.file.name, "rb") as stored:
            self.assertIn(b";FLAVOR:", stored.read())
        detail = self.client.get(JOBS + job_id + "/")
        self.assertTrue(detail.json()["job"]["gcode_in_library"])
        preview_url = f"/api/files/{asset.pk}/gcode/inspect/"
        result = self.client.get(preview_url)
        self.assertEqual(result.status_code, 200, result.content)
        self.assertIn("slicer_preview", json.dumps(result.json()))
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(JOBS + job_id + "/").status_code, 404)
        self.assertEqual(self.client.get(preview_url).status_code, 404)
        self.client.force_login(self.owner)
        return asset

    @patch("core.slicer_cura_preview_api._approved_plate", return_value=(RECEIPT, BED))
    @patch("core.slicer_cura_preview_api._preview_on_worker", return_value=GCODE)
    @patch("core.tasks.warm_gcode_preview_task.delay")
    def test_normal_queue_private_library_preview_and_no_printer_submission(self, warm, worker, plate):
        job_id = self.create_and_start()
        self.assertEqual(process_queued_job(job_id)["status"], "completed")
        self.assertTrue(worker.call_args.kwargs["_return_gcode"])
        warm.assert_called_once()
        self.assertEqual(process_queued_job(job_id)["status"], "skipped")
        asset = self.assert_library_roundtrip(job_id)
        for metadata in (asset.metadata, {"extension": ".gcode"}):
            FileAsset.objects.filter(pk=asset.pk).update(metadata=metadata)
            for action in ("upload", "print"):
                with self.assertRaisesRegex(GcodeSubmissionError, "not been qualified"):
                    submit(MagicMock(), self.owner, {"confirmed": True, "request_id": str(uuid.uuid4()),
                           "source": "makervault", "action": action, "file_asset_id": str(asset.pk)})
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    @patch("core.slicer_cura_preview_api._approved_plate", return_value=(RECEIPT, BED))
    def test_wrong_owner_or_edits_cannot_create_job(self, plate):
        transformed = dict(self.item(self.asset, 0), process_overrides={"wall_loops": 3})
        for changes in ({"printer_id": str(self.other_printer.pk)},
                        {"plate_objects": [self.item(self.other_asset, 0)]},
                        {"plate_objects": [transformed]}, {"brush": {"mode": "colour"}},
                        {"cura_selection": dict(SELECTION, machine="ultimaker_s5")}):
            with self.subTest(changes=changes):
                response = self.client.post(JOBS, self.payload(**changes), content_type="application/json")
                self.assertEqual(response.status_code, 400, response.content)
        with patch.dict(os.environ, {"MAKERVAULT_CURA_OFFLINE_JOBS": "0"}):
            response = self.client.post(JOBS, self.payload(), content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(SliceJob.objects.exists())

    @patch("core.slicer_cura_preview_api._approved_plate", return_value=(RECEIPT, BED))
    @patch("core.slicer_cura_preview_api._preview_on_worker")
    def test_changed_receipt_fails_without_library_output(self, worker, plate):
        job_id = self.create_and_start()
        plate.return_value = ("b" * 64, BED)
        self.assertEqual(process_queued_job(job_id)["status"], "failed")
        self.assertIsNone(SliceJob.objects.get(pk=job_id).output_asset_id)
        worker.assert_not_called()

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_queue_and_library_with_in_process_worker_transport(self):
        from slicer_worker import combined_service, cura_preview_service as worker
        from slicer_worker.cura_placed_plate import signed_cura_plate
        from slicer_worker.cura_version_store import read_qualified_cura_version

        store = Path(os.environ["MAKERVAULT_CURA_TEST_STORE"])
        runtime, qualification = read_qualified_cura_version(store, SELECTION["version"])
        receipt = qualification["source_receipt_sha256"]
        plate = signed_cura_plate(runtime, SELECTION["version"], SELECTION["machine"], receipt=receipt)

        def native_post(_url, *, json, **kwargs):
            selection, digest, models = worker._decode(__import__("json").dumps(json).encode(), worker.MAX_MODEL_BYTES)
            reply = worker._slice(selection, digest, models)
            response = MagicMock(status_code=200)
            response.__enter__.return_value = response
            response.iter_content.return_value = [__import__("json").dumps(reply).encode()]
            return response

        session = MagicMock()
        session.__enter__.return_value.post.side_effect = native_post
        digest = "sha256:" + "c" * 64
        with (patch("core.slicer_cura_preview_api._approved_plate", return_value=(receipt, plate.public())),
              patch("core.slicer_cura_preview_api.approved_worker_image", return_value=(digest, digest)),
              patch("core.slicer_cura_preview_api.worker_settings", return_value=("http://local-worker", "test-only")),
              patch("core.slicer_cura_preview_api._session", return_value=session),
              patch.object(combined_service, "INSTALLER_UID", os.geteuid()),
              patch.object(worker, "ENGINE_STORE", store.parent),
              patch("core.tasks.warm_gcode_preview_task.delay")):
            parts = [self.item(self.asset, -45), self.item(self.make_asset(self.owner, "second.stl"), 45)]
            job_id = self.create_and_start(plate_objects=parts)
            self.assertEqual(process_queued_job(job_id)["status"], "completed")
        asset = self.assert_library_roundtrip(job_id)
        self.assertEqual(asset.metadata["cura_source_receipt"], receipt)
        with asset.file.storage.open(asset.file.name, "rb") as saved:
            generated = saved.read()
            self.assertIn(b";MESH:input", generated)
            self.assertIn(b";MESH:model_1", generated)
