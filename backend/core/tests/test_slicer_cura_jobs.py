"""Standard Cura SliceJob, private Library and printer admission regressions."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
from unittest import skipUnless
from unittest.mock import MagicMock, patch
import uuid
import zipfile

import requests

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, tag

from core.slicer_cura_preview_api import CuraQueuedGcode
from core.models import CuraRuntimeGate, FileAsset, Printer, PrinterConnection, PrinterGcodeSubmission, SliceJob
from core.printer_gcode_submission import GcodeSubmissionError, submit
from core.slicer_execution import process_queued_job

from .cura_test_transport import native_transport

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
    @tag("signed_cura_workbench_controls", "signed_cura_workbench_motion")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_s5_standby_is_independent_and_receipt_bound(self):
        from collections import Counter, defaultdict
        from math import dist
        from tempfile import TemporaryDirectory

        from scripts.check_cura_brush_preview import _cube, _stl
        from slicer_worker.cura_toolpath_audit import inspect_cura_gcode_tools

        recipe = self.colour_selection()

        def shapes(scale):
            return [[(x * scale, y * scale, z) for x, y, z in row] for row in _cube()]

        self.raw = _stl(shapes(3.5))
        model = self.make_asset(self.owner, "two-long-standby-models.stl")
        rows = [self.item(model, x) for x in (-50, 50)]
        assignments = [{"instance_id": row["instance_id"], "tool": index} for index, row in enumerate(rows)]
        stand = [None, 165]
        options = {"plate_objects": rows, "tool_assignments": assignments, "prime_tower": {"x": 55, "y": 195}}
        with native_transport(recipe) as (receipt, plate, native), TemporaryDirectory() as tmp:
            path = Path(tmp) / "slice.gcode"
            self.assertIs(plate.public()["tool_standby"], True)

            def preview(values, extra=None, expected=200):
                r = self.client.post("/api/printing/slicer/cura-preview/", {**recipe, **values, **(extra or {})},
                                     content_type="application/json")
                self.assertEqual(r.status_code, expected, r.content[:500])
                return r.json()

            def audit(raw):
                commands, selects, length, flow = Counter(), Counter(), Counter(), Counter()
                active, body = 0, False
                for row in raw.decode().splitlines():
                    if row == ";LAYER:0":
                        body = True
                    parts = row.split(";", 1)[0].split()
                    if not parts:
                        continue
                    command, *args = parts
                    if command in ("T0", "T1"):
                        active = int(command[1:])
                        selects[active] += 1
                    if body and command in ("M104", "M109", "M190"):
                        params = {arg[0]: arg[1:] for arg in args if len(arg) > 1}
                        if "S" in params:
                            commands[command, -1 if command == "M190" else int(params.get("T", active)),
                                     float(params["S"])] += 1
                path.write_bytes(raw)
                bounds, layers = {}, defaultdict(set)

                def observe(tool, a, b, z, feature, amount):
                    length[tool, feature] += dist(a, b)
                    flow[tool, feature] += amount
                    if feature == b"WALL-OUTER":
                        layers[tool].add(z)
                        box = bounds.setdefault(tool, [float("inf"), float("inf"), -float("inf"), -float("inf")])
                        for x, y in (a, b):
                            box[:] = min(box[0], x), min(box[1], y), max(box[2], x), max(box[3], y)

                inspect_cura_gcode_tools(path, _observe_flow=observe)
                return commands, selects, length, flow, bounds, layers

            def compare(before, after, tool, *, long_dwell=True):
                self.assertEqual(before[1], after[1])
                self.assertGreater(min(after[1].values()), 20)
                if long_dwell:
                    self.assertGreater(after[0]["M104", tool, 165], 20)
                self.assertFalse(after[0]["M104", 1-tool, 165])
                self.assertFalse(before[0]["M104", tool, 165])
                controls = lambda x: {key: count for key, count in x.items() if key[0] != "M104"}
                self.assertEqual(controls(before[0]), controls(after[0]))
                parked = lambda x: sorted(temp for (command, index, temp), count in x.items()
                                           if command == "M104" and index == 1-tool for _ in range(count))
                if long_dwell:
                    self.assertEqual(parked(before[0]), parked(after[0]))
                else:
                    # On the small plate Cura interpolates parked commands
                    # around the same default target. Signed repeats vary by
                    # 0.1 °C without changing active waits or command counts.
                    old, new = parked(before[0]), parked(after[0])
                    self.assertEqual(len(old), len(new))
                    for a, b in zip(old, new, strict=True):
                        self.assertAlmostEqual(a, b, delta=.5)
                self.assertEqual(set(before[4]), {0, 1})
                self.assertEqual(set(after[4]), {0, 1})
                self.assertEqual(before[5], after[5])
                for tool_index in (0, 1):
                    for a, b in zip(before[4][tool_index], after[4][tool_index], strict=True):
                        self.assertAlmostEqual(a, b, delta=.02)
                if long_dwell:
                    for old, new in zip(before[2:4], after[2:4], strict=True):
                        self.assertEqual(old.keys(), new.keys())
                        for key in old:
                            self.assertAlmostEqual(new[key], old[key], delta=max(abs(old[key]) * .002, .001))

            before = preview(options)
            self.assertNotIn("cura_tool_standby", before["preview"])
            baseline = audit(native[-1])
            self.assertGreater(min(baseline[3][tool, b"PRIME-TOWER"] for tool in (0, 1)), 5)
            for change, expected in (({"tool_standby": stand}, 400),
                                     ({"tool_standby": stand, "source_receipt": "a" * 64}, 422),
                                     ({"tool_standby": [True, None], "source_receipt": receipt}, 422),
                                     ({"tool_standby": [250, None], "source_receipt": receipt}, 422)):
                preview(options, change, expected)
            preview(dict(options, tool_assignments=[dict(slot, tool=0) for slot in assignments]),
                    {"tool_standby": stand, "source_receipt": receipt}, 422)

            result = preview(options, {"tool_standby": stand, "source_receipt": receipt})
            self.assertEqual(result["source_receipt"], receipt)
            self.assertEqual(result["preview"]["cura_tool_standby"], stand)
            compare(baseline, audit(native[-1]), 1)
            result = preview(options, {"tool_standby": [165, None], "source_receipt": receipt})
            self.assertEqual(result["preview"]["cura_tool_standby"], [165, None])
            compare(baseline, audit(native[-1]), 0)
            job = self.create_and_start(cura_selection=recipe, source_receipt=receipt, tool_standby=stand, **options)
            self.assertEqual(process_queued_job(job)["status"], "completed")
            asset = self.assert_library_roundtrip(job)
            self.assertEqual(asset.metadata["cura_tool_standby"], stand)
            self.assertEqual(asset.metadata["cura_source_receipt"], receipt)
            self.assertEqual(asset.metadata["cura_native_gcode_sha256"], hashlib.sha256(native[-1]).hexdigest())
            with asset.file.storage.open(asset.file.name, "rb") as file:
                self.assertIn(native[-1], file.read())
            compare(baseline, audit(native[-1]), 1)

            project_plates = [{"id": "plate-standby", "name": "Dual", "objects": rows, "volumes": []}]
            project_options = {"plate-standby": {"tools": {row["instance_id"]: i for i, row in enumerate(rows)},
                                                  "tool_standby": stand}}
            package = self.project_archive(project_plates, recipe, receipt, project_options)
            self.assertEqual(package.status_code, 200, package.content[:500])
            imported = self.import_archive(package.content)
            self.assertEqual(imported.status_code, 201, imported.content)
            restored = imported.json()["configuration"]["cura_project"]
            self.assertEqual(restored["plate_options"]["plate-standby"]["tool_standby"], stand)
            self.assertEqual(restored["receipt"], receipt)

            # The smaller signed paint witness stays within the normal
            # preview budget. A short idle interval may not reach the target;
            # verify exact binding, both tools' native wall footprints and
            # layers, and absence of misrouted heat. Do not assume identical
            # path segmentation from Cura's short painted-planner runs.
            colour = {"plate_objects": [self.colour_fixture()],
                      "brush": {"mode": "colour", "auto_supports": False, "swatches": [{"slot": 0, "tool": 1}]}}
            preview(colour)
            baseline = audit(native[-1])
            result = preview(colour, {"tool_standby": [165, None], "source_receipt": receipt})
            self.assertEqual(result["preview"]["cura_tool_standby"], [165, None])
            compare(baseline, audit(native[-1]), 0, long_dwell=False)
            job = self.create_and_start(cura_selection=recipe, source_receipt=receipt, tool_standby=[165, None], **colour)
            self.assertEqual(process_queued_job(job)["status"], "completed")
            asset = self.assert_library_roundtrip(job)
            self.assertEqual(asset.metadata["cura_tool_standby"], [165, None])
            compare(baseline, audit(native[-1]), 0, long_dwell=False)
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    def test_library_visualisation_rejects_oversized_and_nonfinite_coordinates(self):
        from core.slicer_cura_library_preview import validate_visualisation

        for invalid in (10 ** 400, -(10 ** 400), float("inf"), float("nan"), True):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    validate_visualisation({
                        "bed_size_mm": [220, 220],
                        "tool_offsets": [[0, 0], [invalid, 0]],
                    })
                with self.assertRaises(ValueError):
                    validate_visualisation({
                        "bed_size_mm": [invalid, 220],
                        "tool_offsets": [[0, 0], [22, 0]],
                    })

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
        if asset.metadata.get("cura_material_estimates", {}).get("filament_g") == 12.34:
            self.assertEqual(result.json()["analysis"]["slicer_preview"]["filament_g"], 12.34)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(JOBS + job_id + "/").status_code, 404)
        self.assertEqual(self.client.get(preview_url).status_code, 404)
        self.client.force_login(self.owner)
        return asset

    @patch("core.slicer_cura_preview_api._approved_plate", return_value=(RECEIPT, BED))
    @patch("core.slicer_cura_preview_api._preview_on_worker", return_value=CuraQueuedGcode(GCODE, None, {"filament_g": 12.34}))
    @patch("core.tasks.warm_gcode_preview_task.delay")
    def test_normal_queue_private_library_preview_and_matching_printer_submission(self, warm, worker, plate):
        job_id = self.create_and_start()
        self.assertEqual(process_queued_job(job_id)["status"], "completed")
        self.assertTrue(worker.call_args.kwargs["_return_gcode"])
        warm.assert_called_once()
        self.assertEqual(process_queued_job(job_id)["status"], "skipped")
        # Library reopens even when the originating installer runtime is gone.
        plate.side_effect = ValueError("Removed")
        plate.reset_mock()
        asset = self.assert_library_roundtrip(job_id)
        plate.assert_not_called()
        good = MagicMock(printer=self.printer, printer_id=self.printer.pk)
        wrong = MagicMock(printer=self.other_printer, printer_id=self.other_printer.pk)
        for action in ("upload", "print"):
            def payload():
                return {"confirmed": True, "request_id": str(uuid.uuid4()),
                        "source": "makervault", "action": action, "file_asset_id": str(asset.pk)}
            with self.assertRaisesRegex(GcodeSubmissionError, "printer selected when slicing"):
                submit(wrong, self.owner, payload())
            with patch("core.printer_gcode_submission.Printer.objects.select_for_update") as lock:
                lock.return_value.get.side_effect = RuntimeError("reached normal printer locking")
                with self.assertRaisesRegex(RuntimeError, "reached normal printer locking"):
                    submit(good, self.owner, payload())
                lock.return_value.get.assert_called_once_with(pk=self.printer.pk)
            FileAsset.objects.filter(pk=asset.pk).update(metadata={"extension": ".gcode"})
            with self.assertRaisesRegex(GcodeSubmissionError, "verified provenance"):
                submit(good, self.owner, payload())
            FileAsset.objects.filter(pk=asset.pk).update(metadata=asset.metadata)
        from core.slicer_cura_submission import cura_target_review
        self.printer.model = "K1 Max"
        self.assertTrue(cura_target_review(asset, self.printer)["blocking"])
        self.printer.model = "Ender-3"
        self.assertFalse(cura_target_review(asset, self.printer)["blocking"])
        asset.metadata["cura_nozzle"] = {"diameter_mm": .6}
        self.assertIn("nozzle size", cura_target_review(asset, self.printer)["reason"])
        asset.metadata.pop("cura_nozzle")
        asset.metadata["cura_visualisation"] = {"bed_size_mm": [235, 235], "tool_offsets": [[0, 0], [27, 0]]}
        self.assertIn("multiple tools", cura_target_review(asset, self.printer)["reason"])
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    @patch("core.slicer_cura_preview_api._approved_plate", return_value=(RECEIPT, BED))
    @patch("core.slicer_cura_preview_api._preview_on_worker", return_value=CuraQueuedGcode(GCODE, None, {}))
    @patch("core.tasks.warm_gcode_preview_task.delay")
    def test_cura_matching_slice_uses_shared_upload_and_confirmed_start(self, warm, worker, plate):
        job_id = self.create_and_start()
        self.assertEqual(process_queued_job(job_id)["status"], "completed")
        asset = SliceJob.objects.get(pk=job_id).output_asset
        connection = PrinterConnection.objects.create(printer=self.printer, adapter="octoprint")

        def fake_post(url, **kwargs):
            response = MagicMock()
            if url.endswith("/api/files/local"):
                name, handle, _ = kwargs["files"]["file"]
                self.assertEqual(hashlib.sha256(handle.read()).hexdigest(), asset.sha256)
                self.assertEqual(kwargs["data"]["print"], "false")
                response.status_code = 201
                response.json.return_value = {"files": {"local": {"path": name}}, "done": True}
            else:
                self.assertEqual(kwargs["json"], {"command": "select", "print": True})
                response.status_code = 204
            return response

        with patch("core.printer_gcode_submission._require_action_ready") as ready, \
                patch("core.printer_connectivity.poll_connection") as refresh, \
                patch("core.printer_gcode_submission._printer_endpoint", return_value=("https://printer.invalid", {})), \
                patch("core.printer_gcode_submission.requests.post", side_effect=fake_post) as post:
            base = {"source": "makervault", "confirmed": True, "file_asset_id": str(asset.pk)}
            for action, status, calls in (("upload", "uploaded", 1), ("print", "started", 2)):
                request = {**base, "action": action, "request_id": str(uuid.uuid4())}
                self.assertEqual(submit(connection, self.owner, request)["status"], status)
                self.assertEqual(post.call_count, calls)
                self.assertEqual(submit(connection, self.owner, request)["status"], status)
                self.assertEqual(post.call_count, calls)  # Replay never sends again.
                post.reset_mock()
            self.assertGreaterEqual(ready.call_count, 5)
            self.assertGreaterEqual(refresh.call_count, 3)

    @patch("core.slicer_cura_preview_api._approved_plate", return_value=(RECEIPT, BED))
    @patch("core.tasks.execute_slice_job_task.apply_async")
    def test_named_active_draft_binds_browser_receipt_without_slicing(self, dispatch, plate):
        for edits in ({"source_receipt": "b" * 64}, {"source_receipt": None},
                      {"plate_label": " "}, {"plate_label": "bad\nlabel"}, {"plate_label": "x" * 65}):
            with self.subTest(edits=edits):
                response = self.client.post(JOBS, self.payload(**edits), content_type="application/json")
                self.assertEqual(response.status_code, 400, response.content)
        self.assertFalse(SliceJob.objects.exists())
        response = self.client.post(JOBS, self.payload(plate_label="  Working plate  ", source_receipt=RECEIPT),
                                    content_type="application/json")
        self.assertEqual(response.status_code, 201, response.content)
        saved = response.json()["job"]
        self.assertEqual(saved["status"], "draft")
        self.assertEqual(saved["settings"]["plate_label"], "Working plate")
        self.assertEqual(saved["settings"]["cura_offline"]["receipt"], RECEIPT)
        row = SliceJob.objects.get(pk=saved["id"])
        self.assertIsNone(row.output_asset_id)
        dispatch.assert_not_called()

    def batch_payload(self, *plates, start=True):
        return dict(engine="cura", printer_id=str(self.printer.pk), cura_selection=SELECTION,
                    source_receipt=RECEIPT, plates=list(plates), start=start)

    @patch("core.slicer_cura_preview_api._approved_plate", return_value=(RECEIPT, BED))
    @patch("core.tasks.execute_slice_job_task.apply_async")
    def test_cura_batch_validates_every_plate_before_writing_or_dispatching(self, dispatch, plate):
        first = {"plate_label": "Left", "plate_objects": [self.item(self.asset, -25)]}
        second = {"plate_label": "Right", "plate_objects": [self.item(self.asset, 25)]}
        for invalid in (
                dict(second, plate_objects=[self.item(self.other_asset, 25)]),
                dict(second, plate_objects=[self.item(self.asset, 0), self.item(self.asset, 0)]),
                dict(second, plate_objects=[]),
                dict(second, printer_id=str(self.other_printer.pk))):
            result = self.client.post(JOBS, self.batch_payload(first, invalid), content_type="application/json")
            self.assertEqual(result.status_code, 400, result.content)
            self.assertFalse(SliceJob.objects.exists())
        payload = dict(self.batch_payload(first, second), source_receipt="b" * 64)
        result = self.client.post(JOBS, payload, content_type="application/json")
        self.assertEqual(result.status_code, 400, result.content)
        self.assertFalse(SliceJob.objects.exists())
        dispatch.assert_not_called()

        with patch("core.slicer_cura_runtime.admit_cura_job", side_effect=ValueError("Removal pending")):
            result = self.client.post(JOBS, self.batch_payload(first, second), content_type="application/json")
        self.assertEqual(result.status_code, 400, result.content)
        self.assertFalse(SliceJob.objects.exists())
        dispatch.assert_not_called()

        saved = self.client.post(JOBS, self.batch_payload(first, second, start=False), content_type="application/json")
        self.assertEqual(saved.status_code, 201, saved.content)
        self.assertEqual([job["status"] for job in saved.json()["jobs"]], ["draft", "draft"])
        self.assertEqual([job["settings"]["plate_label"] for job in saved.json()["jobs"]], ["Left", "Right"])
        dispatch.assert_not_called()

    @patch("core.slicer_cura_preview_api._approved_plate", return_value=(RECEIPT, BED))
    @patch("core.tasks.execute_slice_job_task.apply_async")
    def test_cura_batch_broker_fault_preserves_unpublished_plates_as_drafts(self, dispatch, plate):
        plates = [{"plate_label": f"Plate {index}", "plate_objects": [self.item(self.asset, x)]}
                  for index, x in enumerate((-35, 0, 35), 1)]
        observed = []

        def publish(*, args, **limits):
            observed.append(args[0])
            # Every sibling has passed admission before the first broker call.
            self.assertEqual(SliceJob.objects.filter(status="queued").count(), 3)
            if len(observed) == 2:
                raise OSError("Test broker outage")

        dispatch.side_effect = publish
        result = self.client.post(JOBS, self.batch_payload(*plates), content_type="application/json")
        self.assertEqual(result.status_code, 202, result.content)
        data = result.json()
        self.assertEqual(data["dispatched"], 1)
        self.assertEqual([job["status"] for job in data["jobs"]], ["queued", "draft", "draft"])
        self.assertEqual(observed, [row["id"] for row in data["jobs"][:2]])

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_cura_batch_slices_each_plate_to_its_own_private_output(self):
        cube = self.seam_cube(self.owner)
        infill = self.seam_infill_volume(80)
        plates = [{"plate_label": "Plain component", "plate_objects": [self.item(self.asset, -32)]},
                  {"plate_label": "Painted shell", "plate_objects": [cube], "plate_volumes": [infill],
                   "brush": {"mode": "seam", "auto_supports": False}}]
        with native_transport(SELECTION) as (receipt, _plate, native), patch(
                "core.tasks.execute_slice_job_task.apply_async") as broker:
            payload = dict(self.batch_payload(*plates), source_receipt=receipt)
            response = self.client.post(JOBS, payload, content_type="application/json")
            self.assertEqual(response.status_code, 202, response.content)
            result = response.json()
            self.assertEqual(result["dispatched"], 2)
            self.assertEqual([row["settings"]["plate_label"] for row in result["jobs"]],
                             ["Plain component", "Painted shell"])
            jobs = [row["id"] for row in result["jobs"]]
            self.assertEqual([call.kwargs["args"][0] for call in broker.call_args_list], jobs)
            assets = []
            for job_id in jobs:
                self.assertEqual(process_queued_job(job_id)["status"], "completed")
                assets.append(self.assert_library_roundtrip(job_id))
            self.assertNotEqual(assets[0].pk, assets[1].pk)
            self.assertNotEqual(native[0], native[1])
            self.assertNotIn("cura_brush_recipe", assets[0].metadata)
            self.assertEqual(assets[1].metadata["cura_brush_recipe"], plates[1]["brush"])
            self.assertEqual(assets[1].metadata["cura_plate_volumes"][0]["id"], infill["id"])

    def project_archive(self, plates, selection=SELECTION, receipt=RECEIPT, options=None):
        return self.client.post("/api/printing/slicer/projects/export-cura/", {
            "project_name": "Test Cura project", "active_plate_id": plates[-1]["id"],
            "build_volume_mm": [235, 235], "plates": plates,
            "cura_project": {"selection": selection, "receipt": receipt, "plate_options": options or {}},
        }, content_type="application/json")

    def import_archive(self, blob):
        return self.client.post("/api/printing/slicer/projects/import/", {
            "file": SimpleUploadedFile("project.3mf", blob, content_type="model/3mf"),
        })

    @patch("core.slicer_cura_preview_api._approved_plate")
    @patch("core.tasks.execute_slice_job_task.apply_async")
    def test_cura_archive_portable_options_and_owner_boundary_without_an_installed_runtime(self, dispatch, placement):
        first, second = self.item(self.asset, -32), self.item(self.asset, 32)
        first["material_slot"] = {"printer_id": str(self.printer.pk), "slot_id": "local-bay", "slot_index": 0}
        plates = [{"id": "plate-pair", "name": "Dual", "objects": [first, second], "volumes": []},
                  {"id": "plate-empty", "name": "Empty", "objects": [], "volumes": []}]
        selection = dict(SELECTION, machine="ultimaker_s5", material_2=SELECTION["material"])
        options = {"plate-pair": {"tools": {first["instance_id"]: 0, second["instance_id"]: 1},
                                  "prime_tower": {"x": 100, "y": 150}}}
        result = self.project_archive(plates, selection, options=options)
        self.assertEqual(result.status_code, 200, result.content[:500])
        self.assertEqual(result["Cache-Control"], "private, no-store")
        self.assertEqual(result["Content-Type"], "model/3mf")
        with zipfile.ZipFile(io.BytesIO(result.content)) as package:
            manifest = package.read("Metadata/makervault-project.json")
            self.assertNotIn(str(self.asset.pk).encode(), manifest)
            self.assertNotIn(str(self.printer.pk).encode(), manifest)
            self.assertEqual(len([name for name in package.namelist() if name.startswith("Metadata/sources/")]), 1)
        self.client.force_login(self.other)
        self.assertEqual(self.project_archive(plates, selection, options=options).status_code, 422)
        restored = self.import_archive(result.content)
        self.assertEqual(restored.status_code, 201, restored.content)
        config = restored.json()["configuration"]
        self.assertNotIn("printer", config)
        self.assertEqual(restored.json()["active_plate_id"], "plate-empty")
        self.assertEqual(config["cura_project"]["selection"], selection)
        saved = config["cura_project"]["plate_options"]["plate-pair"]
        self.assertEqual(saved["tools"], options["plate-pair"]["tools"])
        self.assertEqual(saved["prime_tower"], options["plate-pair"]["prime_tower"])
        objects = restored.json()["plates"][0]["objects"]
        self.assertEqual([row["instance_id"] for row in objects], [first["instance_id"], second["instance_id"]])
        self.assertEqual(objects[0]["asset_id"], objects[1]["asset_id"])
        self.assertEqual(FileAsset.objects.get(pk=objects[0]["asset_id"]).owner_id, self.other.pk)
        self.assertNotEqual(objects[0]["asset_id"], str(self.asset.pk))
        self.assertFalse(SliceJob.objects.exists())
        dispatch.assert_not_called()
        placement.assert_not_called()

    @patch("core.slicer_cura_preview_api._approved_nozzle")
    @patch("core.tasks.execute_slice_job_task.apply_async")
    def test_cura_archive_keeps_both_advisory_nozzle_selectors_without_install_or_slicing(self, dispatch, approve):
        recipe = dict(SELECTION, variant_path="variants/vendor/nozzle.inst.cfg",
                      variant_quality_path="quality/vendor/pla.inst.cfg")
        item = dict(self.item(self.asset, 12), process_overrides={"top_shell_layers": 0, "bottom_shell_layers": 2})
        plates = [{"id": "plate-a", "name": "Shell", "objects": [item], "volumes": []}]
        options = {"plate-a": {"auto_supports": True, "adhesion": "raft", "adaptive_layers": True,
                               "support_structure": "tree", "support_placement": "buildplate",
                               "ironing_type": "topmost", "seam_position": "rear", "sparse_infill_pattern": "gyroid",
                               "top_surface_pattern": "monotonic_lines", "bottom_surface_pattern": "concentric",
                               "sparse_infill_density": 0, "wall_loops": 4, "top_shell_layers": 0, "bottom_shell_layers": 7,
                               "support_bottom_z_distance": .4, "support_interface_top_layers": 0,
                               "support_interface_bottom_layers": 0, "initial_layer_width_percent": 125,
                               "sparse_infill_width_percent": 125, "support_interface_top_density": 65,
                               "support_interface_bottom_density": 55,
                               "outer_wall_width_percent": 125,
                               "inner_wall_width_percent": 105, "skin_width_percent": 95}}
        exported = self.project_archive(plates, recipe, options=options)
        self.assertEqual(exported.status_code, 200, exported.content[:200])
        imported = self.import_archive(exported.content)
        self.assertEqual(imported.status_code, 201, imported.content)
        self.assertEqual(imported.json()["configuration"]["cura_project"]["selection"], recipe)
        self.assertEqual(imported.json()["configuration"]["cura_project"]["receipt"], RECEIPT)
        [restored] = imported.json()["plates"][0]["objects"]
        self.assertEqual(restored["instance_id"], item["instance_id"])
        self.assertEqual(restored["process_overrides"], item["process_overrides"])
        self.assertEqual(self.project_archive(plates, dict(recipe, variant_quality_path=None)).status_code, 422)
        self.assertEqual(self.project_archive(plates, dict(recipe, material_2=recipe["material"])).status_code, 422)
        saved = imported.json()["configuration"]["cura_project"]["plate_options"]["plate-a"]
        self.assertEqual((saved["adhesion"], saved["auto_supports"]), ("raft", True))
        self.assertIs(saved["adaptive_layers"], True)
        self.assertEqual(saved["support_structure"], "tree")
        self.assertEqual(saved["support_placement"], "buildplate")
        self.assertEqual(saved["ironing_type"], "topmost")
        self.assertEqual(saved["seam_position"], "rear")
        self.assertEqual(saved["sparse_infill_pattern"], "gyroid")
        self.assertEqual([saved[key] for key in ("sparse_infill_density", "wall_loops", "top_shell_layers", "bottom_shell_layers")], [0, 4, 0, 7])
        self.assertEqual((saved["top_surface_pattern"], saved["bottom_surface_pattern"]), ("monotonic_lines", "concentric"))
        self.assertEqual((saved["support_bottom_z_distance"], saved["support_interface_top_layers"]), (.4, 0))
        self.assertEqual((saved["support_interface_bottom_layers"], saved["initial_layer_width_percent"]), (0, 125))
        self.assertEqual(saved["sparse_infill_width_percent"], 125)
        self.assertEqual([saved[k] for k in ("outer_wall_width_percent", "inner_wall_width_percent", "skin_width_percent")],
                         [125, 105, 95])
        self.assertEqual((saved["support_interface_top_density"], saved["support_interface_bottom_density"]), (65, 55))
        self.assertEqual(self.project_archive(plates, recipe, options={"plate-a": {"bottom_surface_pattern": "monotonic_lines"}}).status_code, 422)
        self.assertEqual(self.project_archive(plates, recipe, options={"plate-a": {"sparse_infill_pattern": "adaptivecubic"}}).status_code, 422)
        self.assertEqual(self.project_archive(plates, recipe, options={"plate-a": {"seam_position": "aligned"}}).status_code, 422)
        self.assertEqual(self.project_archive(plates, recipe, options={"plate-a": {"ironing_type": "solid"}}).status_code, 422)
        self.assertEqual(self.project_archive(plates, recipe, options={"plate-a": {"support_placement": "none"}}).status_code, 422)
        self.assertEqual(self.project_archive(plates, recipe, options={"plate-a": {"support_structure": "custom"}}).status_code, 422)
        self.assertEqual(self.project_archive(plates, recipe, options={"plate-a": {"adaptive_layers": 1}}).status_code, 422)
        self.assertEqual(self.project_archive(plates, options=options).status_code, 422)
        self.assertEqual(self.project_archive(plates, recipe, options={"plate-a": {"adhesion": "unknown"}}).status_code, 422)
        self.assertFalse(SliceJob.objects.exists())
        dispatch.assert_not_called()
        approve.assert_not_called()

    @patch("core.tasks.execute_slice_job_task.apply_async")
    def test_cura_archive_rejects_unbound_sidecar_and_invalid_tool_references(self, dispatch):
        model = self.item(self.asset, 0)
        plates = [{"id": "plate-a", "name": "Shell", "objects": [model], "volumes": []}]
        for options in ({"plate-missing": {}}, {"plate-a": {"tools": {"missing": 1}}},
                        {"plate-a": {"tools": {model["instance_id"]: True}}},
                        {"plate-a": {"swatches": {model["instance_id"]: {"0": 1}}}}):
            self.assertEqual(self.project_archive(plates, options=options).status_code, 422)
        result = self.project_archive(plates)
        self.assertEqual(result.status_code, 200, result.content[:500])
        original = FileAsset.objects.count()
        with zipfile.ZipFile(io.BytesIO(result.content)) as package:
            manifest = json.loads(package.read("Metadata/makervault-project.json"))
            manifest["plates"][0]["objects"][0]["paint_asset_id"] = str(self.other_asset.pk)
            rewritten = io.BytesIO()
            with zipfile.ZipFile(rewritten, "w") as copy:
                for name in package.namelist():
                    data = json.dumps(manifest) if name == "Metadata/makervault-project.json" else package.read(name)
                    copy.writestr(name, data)
        self.assertEqual(self.import_archive(rewritten.getvalue()).status_code, 422)
        self.assertEqual(FileAsset.objects.count(), original)
        self.assertFalse(SliceJob.objects.exists())
        dispatch.assert_not_called()

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_cura_project_archive_restores_painted_and_modifier_plate(self):
        from core.slicer_api import _validate_independent_plate_volumes
        from core.slicer_paint_assets import store_paint

        cube = self.seam_cube(self.owner)
        infill = self.seam_infill_volume(80)
        plates = [
            {"id": "plate-plain", "name": "Plain", "objects": [self.item(self.asset, -32)], "volumes": []},
            {"id": "plate-edited", "name": "Edited", "objects": [cube], "volumes": [infill]},
        ]
        with native_transport(SELECTION) as (receipt, _bed, native), patch(
                "core.tasks.execute_slice_job_task.apply_async") as broker:
            exported = self.project_archive(plates, receipt=receipt)
            self.assertEqual(exported.status_code, 200, exported.content[:500])
            self.assertNotIn(cube["paint_asset_id"].encode(), exported.content)
            result = self.import_archive(exported.content)
            self.assertEqual(result.status_code, 201, result.content)
            saved = result.json()["plates"]
            self.assertFalse(SliceJob.objects.exists())
            self.assertEqual(native, [])
            broker.assert_not_called()
            self.assertEqual(saved[1]["volumes"], _validate_independent_plate_volumes([infill]))
            painted = dict(saved[1]["objects"][0])
            paint = painted.pop("seam_paint")
            painted["paint_asset_id"] = str(store_paint(
                self.owner, painted["asset_id"], {"seam_paint": paint}).pk)
            self.assertEqual(painted["instance_id"], cube["instance_id"])
            self.assertNotEqual(painted["asset_id"], cube["asset_id"])
            intent = {"mode": "seam", "auto_supports": False}
            batch = [
                {"plate_label": "Plain", "plate_objects": saved[0]["objects"]},
                {"plate_label": "Edited", "plate_objects": [painted], "plate_volumes": saved[1]["volumes"], "brush": intent},
            ]
            response = self.client.post(JOBS, dict(self.batch_payload(*batch), source_receipt=receipt),
                                        content_type="application/json")
            self.assertEqual(response.status_code, 202, response.content)
            assets = []
            for job in response.json()["jobs"]:
                self.assertEqual(process_queued_job(job["id"])["status"], "completed")
                assets.append(self.assert_library_roundtrip(job["id"]))
            self.assertEqual(assets[1].metadata["cura_brush_recipe"], intent)
            effective_volume = assets[1].metadata["cura_plate_volumes"][0]
            for key in ("id", "kind", "x_mm", "y_mm", "z_mm", "settings"):
                self.assertEqual(effective_volume[key], infill[key])
            self.assertNotEqual(native[0], native[1])

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_s5_project_archive_preserves_model_tools_and_tower(self):
        material = "materials/generic_pla.xml.fdm_material"
        selection = dict(SELECTION, machine="ultimaker_s5",
                         quality="quality/ultimaker_s5/um_s5_global_Normal_Quality.inst.cfg",
                         material=material, material_2=material)
        parts = [self.item(self.asset, -45), self.item(self.asset, 45)]
        tower = {"x": 55, "y": 60, "tools": [{"min_volume_mm3": 12}, {"wipe_inactive_nozzle": False}]}
        options = {"plate-colour": {"tools": {part["instance_id"]: index for index, part in enumerate(parts)},
                                    "prime_tower": tower}}
        plates = [{"id": "plate-colour", "name": "Dual", "objects": parts, "volumes": []}]
        with native_transport(selection) as (receipt, _bed, native):
            package = self.project_archive(plates, selection, receipt, options)
            self.assertEqual(package.status_code, 200, package.content[:500])
            imported = self.import_archive(package.content)
            self.assertEqual(imported.status_code, 201, imported.content)
            self.assertFalse(SliceJob.objects.exists())
            self.assertEqual(native, [])
            data = imported.json()
            edited = data["plates"][0]["objects"]
            restored = data["configuration"]["cura_project"]
            options = restored["plate_options"]["plate-colour"]
            queued = self.create_and_start(
                cura_selection=restored["selection"], source_receipt=restored["receipt"],
                plate_objects=edited,
                tool_assignments=[{"instance_id": key, "tool": tool}
                                  for key, tool in reversed(list(options["tools"].items()))],
                prime_tower=options["prime_tower"],
            )
            self.assertEqual(process_queued_job(queued)["status"], "completed")
            self.assertIn(b";TYPE:PRIME-TOWER", native[0])
        asset = self.assert_library_roundtrip(queued)
        self.assertEqual(asset.metadata["cura_recipe"]["prime_tower"], tower)
        self.assertEqual(SliceJob.objects.get(pk=queued).settings["cura_offline"]["tools"], [0, 1])
        with asset.file.storage.open(asset.file.name, "rb") as source:
            self.assertEqual(source.read(), native[0])

    @patch("core.slicer_cura_preview_api._approved_plate", return_value=(RECEIPT, BED))
    def test_wrong_owner_or_edits_cannot_create_job(self, plate):
        transformed = dict(self.item(self.asset, 0), process_overrides={"wall_loops": 3})
        for changes in ({"printer_id": str(self.other_printer.pk)},
                        {"plate_objects": [self.item(self.other_asset, 0)]},
                        {"plate_objects": [transformed]}, {"brush": {"mode": "colour"}},
                        {"cura_selection": dict(SELECTION, material_2=SELECTION["material"])}):
            with self.subTest(changes=changes):
                response = self.client.post(JOBS, self.payload(**changes), content_type="application/json")
                self.assertEqual(response.status_code, 400, response.content)
        with patch.dict(os.environ, {"MAKERVAULT_CURA_OFFLINE_JOBS": "0"}):
            response = self.client.post(JOBS, self.payload(), content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(SliceJob.objects.exists())

    @patch("core.slicer_cura_preview_api._approved_plate", return_value=(RECEIPT, BED))
    def test_standard_user_can_prepare_owner_bound_cura_job_without_test_flags(self, plate):
        from django.contrib.auth.models import Permission
        owner = get_user_model().objects.create_user(username="cura-standard-owner")
        asset = self.make_asset(owner, "standard.stl")
        printer = Printer.objects.create(owner=owner, name="Own printer", model="Ender-3")
        self.client.force_login(owner)
        payload = self.payload(printer_id=str(printer.pk), plate_objects=[self.item(asset, 0)])
        with patch.dict(os.environ):
            for name in ENABLE:
                os.environ.pop(name, None)
            self.assertEqual(self.client.post(JOBS, payload, content_type="application/json").status_code, 403)
            owner.user_permissions.add(Permission.objects.get(content_type__app_label="core", codename="add_fileasset"))
            self.assertEqual(self.client.post(JOBS, dict(payload, plate_objects=[self.item(self.asset, 0)]),
                                              content_type="application/json").status_code, 400)
            response = self.client.post(JOBS, payload, content_type="application/json")
        self.assertEqual(response.status_code, 201, response.content)
        job = SliceJob.objects.get(pk=response.json()["job"]["id"])
        self.assertEqual(job.owner_id, owner.pk)
        self.assertEqual(job.input_asset_id, asset.pk)
        self.assertFalse(owner.is_superuser)

    @patch("core.slicer_cura_preview_api._approved_plate", return_value=(RECEIPT, BED))
    def test_standard_draft_uses_signed_placement_not_manufacturer_allowlist(self, plate):
        for machine in ("anycubic_kobra", "snapmaker2_A250", "gmax15plus"):
            with self.subTest(machine=machine):
                recipe = dict(SELECTION, machine=machine)
                response = self.client.post(JOBS, self.payload(cura_selection=recipe),
                                            content_type="application/json")
                self.assertEqual(response.status_code, 201, response.content)
                self.assertTrue(SliceJob.objects.filter(printer_preset=machine).exists())
                plate.assert_called_with({"version": recipe["version"], "machine": machine})
        plate.side_effect = ValueError("Unsupported signed placement")
        response = self.client.post(JOBS, self.payload(cura_selection=dict(
            SELECTION, machine="unsupported_machine")), content_type="application/json")
        self.assertEqual(response.status_code, 400, response.content)
        self.assertFalse(SliceJob.objects.filter(printer_preset="unsupported_machine").exists())

    @patch("core.slicer_cura_preview_api._approved_plate", return_value=(RECEIPT, BED))
    @patch("core.slicer_cura_preview_api._preview_on_worker")
    def test_changed_receipt_fails_without_library_output(self, worker, plate):
        job_id = self.create_and_start()
        plate.return_value = ("b" * 64, BED)
        self.assertEqual(process_queued_job(job_id)["status"], "failed")
        self.assertIsNone(SliceJob.objects.get(pk=job_id).output_asset_id)
        worker.assert_not_called()

    @patch("core.slicer_cura_preview_api._approved_plate", return_value=(RECEIPT, BED))
    def test_draft_never_queues_against_a_removed_changed_or_fenced_runtime(self, plate):
        result = self.client.post(JOBS, self.payload(), content_type="application/json")
        self.assertEqual(result.status_code, 201, result.content)
        job_id = result.json()["job"]["id"]
        gate = CuraRuntimeGate.objects.create(version=SELECTION["version"], removal_token=uuid.uuid4())
        with patch("core.tasks.execute_slice_job_task.apply_async") as enqueue:
            start = JOBS + job_id + "/start/"
            response = self.client.post(start, {}, content_type="application/json")
            self.assertEqual(response.status_code, 409)
            self.assertIn("removal", response.content.decode().lower())
            gate.removal_token = None
            gate.save()
            plate.return_value = ("b" * 64, BED)
            response = self.client.post(start, {}, content_type="application/json")
            self.assertEqual(response.status_code, 409)
            self.assertIn("qualification changed", response.content.decode())
            plate.side_effect = ValueError("Removed")
            response = self.client.post(start, {}, content_type="application/json")
            self.assertEqual(response.status_code, 409)
            self.assertIn("Reinstall", response.content.decode())
            enqueue.assert_not_called()
        row = SliceJob.objects.get(pk=job_id)
        self.assertEqual(row.status, "draft")
        self.assertEqual(row.settings["cura_offline"]["receipt"], RECEIPT)
        self.assertEqual(self.client.get(JOBS + job_id + "/").status_code, 200)

    @patch("core.slicer_cura_preview_api._approved_plate", return_value=(RECEIPT, BED))
    def test_saved_draft_readiness_tracks_fence_and_exact_installed_receipt(self, plate):
        for _ in range(2):
            self.assertEqual(self.client.post(JOBS, self.payload(), content_type="application/json").status_code, 201)

        def readiness():
            return [job["can_slice"] for job in self.client.get(JOBS).json()["jobs"]]

        plate.reset_mock()
        self.assertEqual(readiness(), [True, True])
        plate.assert_called_once()
        gate = CuraRuntimeGate.objects.create(version=SELECTION["version"], removal_token=uuid.uuid4())
        plate.reset_mock()
        self.assertEqual(readiness(), [False, False])
        plate.assert_not_called()
        gate.delete()
        plate.return_value = ("b" * 64, BED)
        self.assertEqual(readiness(), [False, False])
        draft = SliceJob.objects.first()
        self.assertFalse(self.client.get(JOBS + str(draft.pk) + "/").json()["job"]["can_slice"])
        plate.side_effect = ValueError("Removed")
        self.assertEqual(readiness(), [False, False])
        plate.side_effect = None
        plate.return_value = (RECEIPT, BED)
        self.assertEqual(readiness(), [True, True])

    @patch("core.slicer_cura_preview_api._approved_plate", return_value=(RECEIPT, dict(BED, tools=2)))
    def test_dual_job_does_not_guess_tools_or_materials(self, plate):
        selection = dict(SELECTION, machine="ultimaker_s5", material_2=SELECTION["material"])
        parts = [self.item(self.asset, -45), self.item(self.make_asset(self.owner, "second.stl"), 45)]
        assignments = [{"tool": index, "instance_id": part["instance_id"]} for index, part in enumerate(parts)]
        cases = [
            {"tool_assignments": assignments[:1]},
            {"tool_assignments": [dict(assignments[0], tool=True), assignments[1]]},
            {"tool_assignments": [assignments[0], dict(assignments[1], instance_id=str(uuid.uuid4()))]},
            {"tool_assignments": assignments, "cura_selection": dict(selection, material_2=None)},
        ]
        for change in cases:
            response = self.client.post(JOBS, self.payload(**{
                "cura_selection": selection, "plate_objects": parts, **change,
            }), content_type="application/json")
            self.assertEqual(response.status_code, 400, response.content)
        self.assertFalse(SliceJob.objects.exists())

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_s5_library_preview_retains_native_bytes_and_restores_coordinates(self):
        material = "materials/generic_pla.xml.fdm_material"
        selection = dict(SELECTION, machine="ultimaker_s5",
                         quality="quality/ultimaker_s5/um_s5_global_Normal_Quality.inst.cfg",
                         material=material, material_2=material)
        self.native_roundtrip(selection, dual=True)
        self.native_roundtrip(selection, dual=True, tower={"x": 55, "y": 60})

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_dual_family_standard_queue_and_library(self):
        material = "materials/generic_pla.xml.fdm_material"
        for machine, family, tag in (
            ("ultimaker_s3", "ultimaker_s3", "um_s3"),
            ("ultimaker_s7", "ultimaker_s5", "um_s5"),
            ("ultimaker_s8", "ultimaker_s8", "um_s8"),
            ("ultimaker3", "ultimaker3", "um3"),
            ("ultimaker3_extended", "ultimaker3", "um3"),
        ):
            with self.subTest(machine=machine):
                recipe = dict(SELECTION, machine=machine,
                              quality=f"quality/{family}/{tag}_global_Normal_Quality.inst.cfg",
                              material=material, material_2=material)
                self.native_roundtrip(recipe, dual=True)

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_queue_and_library_over_authenticated_loopback_http(self):
        self.native_roundtrip(SELECTION)

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_queue_accepts_stl_above_interactive_preview_limit(self):
        from struct import pack
        from scripts.check_cura_brush_preview import _cube

        def midpoint(a, b):
            return tuple((x + y) / 2 for x, y in zip(a, b))

        # Closed, flat 20 mm block, split into 196,608 real facets. This crosses
        # the old source and triangle caps without duplicate/degenerate facets.
        def facets(triangle, depth):
            a, b, c = triangle
            if not depth:
                yield triangle
                return
            ab, bc, ca = midpoint(a, b), midpoint(b, c), midpoint(c, a)
            for child in ((a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca)):
                yield from facets(child, depth - 1)

        vertices = _cube()
        count = len(vertices) * 4**7
        raw = bytearray(b"MakerVault dense cube".ljust(80, b"\x00") + pack("<I", count))
        for triangle in vertices:
            for a, b, c in facets(triangle, 7):
                raw.extend(pack("<12fH", 0, 0, 0, *a, *b, *c, 0))
        self.raw = bytes(raw)
        self.assertGreater(len(self.raw), 8 * 1024 * 1024)
        model = self.item(self.make_asset(self.owner, "dense-plate.stl"), 0)
        with native_transport(SELECTION) as (receipt, _plate, native_output):
            preview = self.client.post("/api/printing/slicer/cura-preview/", dict(
                SELECTION, plate_objects=[model]), content_type="application/json")
            self.assertEqual(preview.status_code, 422, preview.content[:400])
            self.assertIn(b"8 MiB", preview.content)
            job_id = self.create_and_start(plate_objects=[model], source_receipt=receipt)
            result = process_queued_job(job_id)
            self.assertEqual(result["status"], "completed", result)
            asset = self.assert_library_roundtrip(job_id)
            self.assertEqual(asset.metadata["cura_source_receipt"], receipt)
            self.assertIn(b";MESH:input", native_output[-1])
            with asset.file.open("rb") as saved:
                self.assertIn(b";MESH:input", saved.read())
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    @tag("signed_cura_nozzle_plate_controls")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_signed_nozzle_plate_controls_preview_and_private_reopen(self):
        self._signed_nozzle_plate_controls_roundtrip(pair=False)

    @tag("signed_cura_nozzle_pair_controls")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_signed_nozzle_pair_controls_preview_and_private_reopen(self):
        self._signed_nozzle_plate_controls_roundtrip(pair=True)

    def _signed_nozzle_plate_controls_roundtrip(self, *, pair):
        from scripts.check_cura_brush_preview import _cantilever, _stl
        from scripts.check_cura_nozzle_plate_controls import PAIR_CUBE_POSE, verify_pair_paths, verify_paths
        from scripts.check_cura_nozzle_variant import (
            MATERIAL, QUALITY, STOCK_VARIANT, STOCK_VARIANT_QUALITY, VARIANT, VARIANT_QUALITY, _cube_fixture,
        )

        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL)
        self.raw = _stl(_cantilever())
        model = dict(self.item(self.make_asset(self.owner, "plain-cantilever.stl"), 10), y_mm=10)
        models = [model]
        if pair:
            self.raw = _cube_fixture()
            cube = self.make_asset(self.owner, "separated-cube.stl")
            models.append(dict(self.item(cube, PAIR_CUBE_POSE["x_mm"]), **PAIR_CUBE_POSE))
        completed = []
        with native_transport(recipe) as (receipt, _plate, native_output):
            for width, variant, tool in ((.4, STOCK_VARIANT, STOCK_VARIANT_QUALITY), (.6, VARIANT, VARIANT_QUALITY)):
                selection = dict(recipe, variant_path=variant, variant_quality_path=tool)
                cases = (("brim", True), ("skirt", True), ("none", True)) if pair else (
                    ("brim", False), ("none", True), ("none", False),
                )
                for adhesion, support in cases:
                    controls = {"adhesion": adhesion, "auto_supports": support}
                    result = self.client.post("/api/printing/slicer/cura-preview/", dict(
                        selection, source_receipt=receipt, plate_objects=models, plate_controls=controls,
                    ), content_type="application/json")
                    self.assertEqual(result.status_code, 200, result.content[:500])
                    preview = result.json()["preview"]
                    self.assertEqual(preview["cura_plate_controls"], controls)
                    self.assertEqual(preview["feature_counts"].get("SUPPORT", 0) > 0, support)
                    if pair:
                        self.assertEqual(len(preview["cura_nozzle_model_wall_moves"]), 2)
                        self.assertGreaterEqual(min(preview["cura_nozzle_model_wall_moves"]), 150)
                    job_id = self.create_and_start(cura_selection=selection, source_receipt=receipt,
                                                   plate_objects=models, plate_controls=controls)
                    self.assertEqual(process_queued_job(job_id)["status"], "completed")
                    completed.append((job_id, width, controls, native_output[-1]))
        for job_id, width, controls, raw in completed:
            saved = SliceJob.objects.get(pk=job_id).settings["cura_offline"]
            self.assertEqual(saved["scope"], "cura-offline-nozzle-plate-controls-job-v1")
            self.assertEqual(saved["plate_controls"], controls)
            asset = self.assert_library_roundtrip(job_id)
            self.assertEqual(asset.metadata["cura_plate_controls"], controls)
            self.assertEqual(asset.metadata["cura_native_gcode_sha256"], hashlib.sha256(raw).hexdigest())
            with asset.file.storage.open(asset.file.name, "rb") as file:
                verify = verify_pair_paths if pair else verify_paths
                report = verify(file.read(), width, controls["adhesion"], controls["auto_supports"])
            print(f"Signed plain Cura {width:g} mm {controls} reopened: {report}")
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    @tag("signed_cura_nozzle_support")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_signed_nozzle_support_paint_enforces_blocks_and_reopens_privately(self):
        self._signed_nozzle_support_roundtrip(combined=False)

    @tag("signed_cura_nozzle_support")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_signed_nozzle_combined_paint_enforces_blocks_and_reopens_privately(self):
        self._signed_nozzle_support_roundtrip(combined=True)

    def _signed_nozzle_support_roundtrip(self, *, combined):
        from core.slicer_paint_assets import store_paint
        from scripts.check_cura_brush_preview import _brush, _cantilever, _stl
        from scripts.check_cura_nozzle_support_paint import SEAM_LEFT, verify_support_paths
        from scripts.check_cura_nozzle_variant import (
            QUALITY, MATERIAL, STOCK_VARIANT, STOCK_VARIANT_QUALITY, VARIANT, VARIANT_QUALITY,
        )

        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL)
        triangles = _cantilever()
        self.raw = _stl(triangles)
        part = self.make_asset(self.owner, "signed-nozzle-support.stl")
        mode = "seam+support" if combined else "support"
        completed = []
        with native_transport(recipe) as (receipt, _plate, native_output):
            for width, variant, tool_quality in ((.4, STOCK_VARIANT, STOCK_VARIANT_QUALITY),
                                                 (.6, VARIANT, VARIANT_QUALITY)):
                selection = dict(recipe, variant_path=variant, variant_quality_path=tool_quality)
                for auto, enabled in ((False, True), (True, False)):
                    asset = store_paint(self.owner, part.pk, {
                        "support_paint": _brush(triangles, {int(auto): (12, 13)}),
                        **({"seam_paint": _brush(triangles, SEAM_LEFT)} if combined else {}),
                    })
                    item = dict(self.item(part, 10), y_mm=10, paint_asset_id=str(asset.pk))
                    brush = {"mode": mode, "auto_supports": auto}
                    request = dict(selection, source_receipt=receipt, brush=brush, plate_objects=[item])
                    result = self.client.post("/api/printing/slicer/cura-preview/", request, content_type="application/json")
                    self.assertEqual(result.status_code, 200, result.content[:400])
                    result = result.json()["preview"]
                    self.assertEqual(result["cura_brush_modes"], mode.split("+"))
                    if enabled:
                        self.assertGreater(result["feature_counts"].get("SUPPORT", 0), 100)
                    else:
                        self.assertEqual(result["feature_counts"].get("SUPPORT", 0), 0)
                    job = self.create_and_start(cura_selection=selection, source_receipt=receipt,
                                                plate_objects=[item], brush=brush)
                    self.assertEqual(process_queued_job(job)["status"], "completed")
                    completed.append((job, width, brush, enabled, native_output[-1]))
        for job, width, brush, enabled, native in completed:
            self.assertEqual(SliceJob.objects.get(pk=job).settings["cura_offline"]["scope"],
                             f"cura-offline-nozzle-{mode.replace('+', '-')}-job-v1")
            asset = self.assert_library_roundtrip(job)
            self.assertEqual(asset.metadata["cura_brush_recipe"], brush)
            self.assertEqual(asset.metadata["cura_native_gcode_sha256"], hashlib.sha256(native).hexdigest())
            with asset.file.storage.open(asset.file.name, "rb") as saved:
                evidence = verify_support_paths(saved.read(), width, enabled)
            if combined:
                self.assertGreaterEqual(evidence["seam_starts"].get("left", 0), 54)
            print(f"Signed Cura {width:g} nozzle {mode} paint reopened: {evidence['support']}, {evidence['seam_starts']}")
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    @tag("signed_cura_manual_support_adhesion")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_signed_manual_tree_paint_in_preview_queue_and_private_library(self):
        self._assert_signed_manual_support_paint_controls(raft=False)

    @tag("signed_cura_manual_support_adhesion")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_signed_manual_support_raft_in_preview_queue_and_private_library(self):
        self._assert_signed_manual_support_paint_controls(raft=True)

    @tag("signed_cura_dense_paint")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_signed_dense_painted_source_queues_and_reopens_at_benchy_scale(self):
        from collections import Counter
        from tempfile import TemporaryDirectory
        from core.slicer_paint_assets import store_paint
        from core.slicer_plate_3mf import _triangles
        from scripts.check_cura_brush_preview import _cantilever, _fingerprint, _stl
        from scripts.check_cura_nozzle_variant import QUALITY, MATERIAL, VARIANT, VARIANT_QUALITY
        from scripts.check_cura_support_paint_tree_raft import _partition
        from slicer_worker.cura_toolpath_audit import inspect_cura_gcode_tools

        # Subdivide both watertight overhangs without changing their size or
        # orientation. Paint only the underside of the first one.
        coarse = _cantilever()
        coarse += [[(x, y + 45, z) for x, y, z in triangle] for triangle in coarse]
        n = 76
        def subdivisions(triangle):
            a, b, c = triangle
            def point(i, j):
                return tuple((x * (n - i - j) + y * i + z * j) / n for x, y, z in zip(a, b, c))
            for i in range(n):
                for j in range(n - i):
                    v, w = point(i + 1, j), point(i, j + 1)
                    yield point(i, j), v, w
                    if i + j < n - 1:
                        yield v, point(i + 1, j + 1), w

        # Include an unpainted empty STL record ahead of the painted faces,
        # to exercise the staged rejection. Saved paint uses the original IDs.
        self.raw = _stl([[(0., 0., 0.)] * 3,
                         *(fine for triangle in coarse for fine in subdivisions(triangle))])
        self.assertGreater(len(self.raw), 8 * 1024 * 1024)
        self.assertGreater(len(coarse) * n * n, 225_706)
        local = [[(x - 10, y - 32.5, z) for x, y, z in tri]
                 for tri in _triangles(self.raw, inspected_format="binary")]
        asset = self.make_asset(self.owner, "dense-painted-overhang.stl")
        first = 1 + 12 * n * n
        patches = [
            {"face": i, "polygon": [list(p) for p in local[i]]}
            for i in range(first, 1 + 14 * n * n)
        ]
        # Repeat part of a stroke on already-painted facets, as can happen
        # in a saved dense mask. The enclosed overlap must not add geometry.
        for i in range(first, first + 24):
            a, b, c = local[i]
            patches.append({"face": i, "polygon": [
                list(a), [(x + y) / 2 for x, y in zip(a, b)],
                [(x + y) / 2 for x, y in zip(a, c)],
            ]})
        painted = store_paint(self.owner, asset.pk, {"support_paint": {
            "version": 2, "signature": _fingerprint(local), "regions": [{"slot": 0, "patches": patches}],
        }})
        del local
        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL,
                      variant_path=VARIANT, variant_quality_path=VARIANT_QUALITY)
        controls = {"adhesion": "none", "auto_supports": False, "support_structure": "tree"}
        item = dict(self.item(asset, 0), y_mm=0, paint_asset_id=str(painted.pk))
        with native_transport(recipe) as (receipt, plate, native):
            job = self.create_and_start(cura_selection=recipe, source_receipt=receipt,
                                        plate_controls=controls, plate_objects=[item],
                                        brush={"mode": "support", "auto_supports": False})
            result = process_queued_job(job)
            self.assertEqual(result["status"], "completed", result)
            output = self.assert_library_roundtrip(job)
            with output.file.storage.open(output.file.name, "rb") as saved, TemporaryDirectory() as tmp:
                path = Path(tmp) / "dense.gcode"
                raw = saved.read()
                self.assertEqual(output.metadata["cura_native_gcode_sha256"], hashlib.sha256(native[-1]).hexdigest())
                path.write_bytes(raw)
                support = Counter()

                def observe(tool, start, end, z, feature, delta):
                    if feature.startswith(b"SUPPORT"):
                        support[(z, feature, start, end)] += 1

                inspect_cura_gcode_tools(path, _observe_flow=observe)
            sides = _partition(support, (), plate.depth / 2)
            self.assertGreater(sides["painted"].total(), 100)
            self.assertFalse(sides["control"] or sides["crossing"])
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    def _assert_signed_manual_support_paint_controls(self, *, raft):
        from collections import Counter
        from tempfile import TemporaryDirectory
        from core.slicer_paint_assets import store_paint
        from scripts.check_cura_brush_preview import _fingerprint
        from scripts.check_cura_nozzle_variant import (
            QUALITY, MATERIAL, STOCK_VARIANT, STOCK_VARIANT_QUALITY, VARIANT, VARIANT_QUALITY,
        )
        from scripts.check_cura_support_paint_tree_raft import _model_fixture, _partition
        from slicer_worker.cura_toolpath_audit import inspect_cura_gcode_tools

        self.raw, local = _model_fixture()
        part = self.make_asset(self.owner, "manual-tree-paint.stl")

        def paint(slot):
            return {"version": 2, "signature": _fingerprint(local), "regions": [{
                "slot": slot, "patches": [{"face": i, "polygon": [list(p) for p in local[i]]} for i in (12, 13)],
            }]}

        controls = ({"adhesion": "raft", "auto_supports": False} if raft else
                    {"adhesion": "none", "auto_supports": False, "support_structure": "tree"})
        raft_levels = (.24, .54, .74, .94) if raft else ()
        brush = {"mode": "support", "auto_supports": False}
        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL)
        item = dict(self.item(part, 0), y_mm=0)
        annotated = dict(item, paint_asset_id=str(store_paint(self.owner, part.pk, {
            "support_paint": paint(0),
        }).pk))
        blocker = dict(item, paint_asset_id=str(store_paint(self.owner, part.pk, {
            "support_paint": paint(1),
        }).pk))

        def geometry(raw, split_y):
            model, support = Counter(), Counter()

            def observe(tool, start, end, z, feature, delta):
                self.assertEqual(tool, 0)
                key = (z, feature, *sorted((start, end)))
                if feature in {b"WALL-OUTER", b"WALL-INNER", b"SKIN", b"FILL"}:
                    model[key] += 1
                if feature.startswith(b"SUPPORT"):
                    support[key] += 1

            with TemporaryDirectory() as tmp:
                path = Path(tmp) / "output.gcode"
                path.write_bytes(raw)
                inspect_cura_gcode_tools(path, _observe_flow=observe)
            return model, _partition(support, raft_levels, split_y)

        with native_transport(recipe) as (receipt, plate, native_output):
            for width, variant, tool_quality in ((.4, STOCK_VARIANT, STOCK_VARIANT_QUALITY),
                                                  (.6, VARIANT, VARIANT_QUALITY)):
                selection = dict(recipe, variant_path=variant, variant_quality_path=tool_quality)
                params = dict(cura_selection=selection, source_receipt=receipt, plate_controls=controls)
                for extra in ({"brush": {**brush, "auto_supports": True}, "plate_objects": [annotated]},
                              {"brush": brush, "plate_objects": [blocker]}):
                    rejected = self.client.post("/api/printing/slicer/cura-preview/", {
                        **selection, "source_receipt": receipt, "plate_controls": controls, **extra,
                    }, content_type="application/json")
                    self.assertEqual(rejected.status_code, 422, rejected.content[:600])
                if raft and width == .4:
                    # The model itself fits. The native raft overhang does not.
                    near_edge = dict(annotated, x_mm=plate.width / 2 - 11)
                    denied = self.client.post("/api/printing/slicer/cura-preview/", {
                        **selection, "source_receipt": receipt, "plate_controls": controls,
                        "brush": brush, "plate_objects": [near_edge],
                    }, content_type="application/json")
                    self.assertEqual(denied.status_code, 422, denied.content[:600])
                    self.assertIn("exclusion zones", denied.json()["error"])
                    self.assertEqual(native_output, [])
                base = self.create_and_start(**params, plate_objects=[item])
                self.assertEqual(process_queued_job(base)["status"], "completed")
                base_gcode = native_output[-1]
                preview = self.client.post("/api/printing/slicer/cura-preview/", {
                    **selection, "source_receipt": receipt, "plate_controls": controls,
                    "brush": brush, "plate_objects": [annotated],
                }, content_type="application/json")
                self.assertEqual(preview.status_code, 200, preview.content[:600])
                self.assertEqual(preview.json()["preview"]["cura_plate_controls"], controls)
                job = self.create_and_start(**params, brush=brush, plate_objects=[annotated])
                self.assertEqual(process_queued_job(job)["status"], "completed")
                output = self.assert_library_roundtrip(job)
                self.assertEqual(output.metadata["cura_plate_controls"], controls)
                self.assertEqual(output.metadata["cura_native_gcode_sha256"],
                                 hashlib.sha256(native_output[-1]).hexdigest())
                with output.file.storage.open(output.file.name, "rb") as gcode:
                    actual_model, actual = geometry(gcode.read(), plate.depth / 2)
                base_model, before = geometry(base_gcode, plate.depth / 2)
                self.assertEqual(actual_model, base_model)
                self.assertTrue(actual_model)
                self.assertFalse(before["painted"] or before["control"] or before["crossing"])
                self.assertGreater(actual["painted"].total(), 100)
                self.assertFalse(actual["control"] or actual["crossing"])
                if raft:
                    for partition in (before, actual):
                        foundation = partition["foundation"]
                        self.assertEqual(tuple(sorted({r[0] for r in foundation})), raft_levels)
                        self.assertTrue(all(0 < x < plate.width and 0 < y < plate.depth
                                             for r in foundation for x, y in r[2:]))
                    self.assertGreater(actual["foundation"].total(), before["foundation"].total())
                    first_model = min(r[0] for r in actual_model)
                    self.assertAlmostEqual(first_model, 1.44)
                    self.assertTrue(any(raft_levels[-1] < r[0] < first_model for r in actual["painted"]))
                else:
                    self.assertFalse(before["foundation"] or actual["foundation"])
                print(f"Signed {width:g} mm manual {'raft' if raft else 'tree'}: "
                      f"{actual['painted'].total()} painted-side support moves")
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    @tag("signed_cura_nozzle_seam_adhesion")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_signed_support_paint_with_model_adhesion_in_preview_queue_and_library(self):
        from core.slicer_paint_assets import store_paint
        from scripts.check_cura_brush_preview import _brush, _cantilever, _stl
        from scripts.check_cura_nozzle_support_paint import SEAM_LEFT, verify_support_paths
        from scripts.check_cura_nozzle_variant import QUALITY, MATERIAL, STOCK_VARIANT, STOCK_VARIANT_QUALITY

        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL)
        selection = dict(recipe, variant_path=STOCK_VARIANT, variant_quality_path=STOCK_VARIANT_QUALITY)
        triangles = _cantilever()
        self.raw = _stl(triangles)
        part = self.make_asset(self.owner, "painted-adhesion.stl")
        completed = []
        with native_transport(recipe) as (receipt, _plate, native_output):
            for mode, adhesion, auto in (
                ("support", "brim", False), ("support", "none", False),
                ("seam+support", "brim", False), ("seam+support", "none", True),
            ):
                asset = store_paint(self.owner, part.pk, {
                    "support_paint": _brush(triangles, {int(auto): (12, 13)}),
                    **({"seam_paint": _brush(triangles, SEAM_LEFT)} if mode == "seam+support" else {}),
                })
                item = dict(self.item(part, 10), y_mm=10, paint_asset_id=str(asset.pk))
                brush = {"mode": mode, "auto_supports": auto}
                request = dict(selection, source_receipt=receipt, brush=brush,
                               model_adhesion=adhesion, plate_objects=[item])
                response = self.client.post("/api/printing/slicer/cura-preview/", request,
                                            content_type="application/json")
                self.assertEqual(response.status_code, 200, response.content[:600])
                self.assertEqual(response.json()["preview"]["cura_model_adhesion"], adhesion)
                job = self.create_and_start(cura_selection=selection, source_receipt=receipt,
                                            plate_objects=[item], brush=brush, model_adhesion=adhesion)
                self.assertEqual(process_queued_job(job)["status"], "completed")
                completed.append((job, mode, adhesion, not auto, native_output[-1]))
        for job, mode, adhesion, enabled, native in completed:
            asset = self.assert_library_roundtrip(job)
            self.assertEqual(asset.metadata["cura_model_adhesion"], adhesion)
            self.assertEqual(asset.metadata["cura_native_gcode_sha256"], hashlib.sha256(native).hexdigest())
            with asset.file.storage.open(asset.file.name, "rb") as saved:
                evidence = verify_support_paths(saved.read(), .4, enabled, adhesion=adhesion)
            if mode == "seam+support":
                self.assertGreaterEqual(evidence["seam_starts"].get("left", 0), 54)
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    @tag("signed_cura_nozzle_seam_adhesion")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_signed_nozzle_seam_and_adhesion_previews_and_reopens_privately(self):
        from core.slicer_paint_assets import store_paint
        from scripts.check_cura_brush_preview import _brush, _cube, _stl
        from scripts.check_cura_nozzle_seam_adhesion import POSE, SEAM_LEFT, verify_seam_adhesion
        from scripts.check_cura_nozzle_variant import (
            QUALITY, MATERIAL, STOCK_VARIANT, STOCK_VARIANT_QUALITY, VARIANT, VARIANT_QUALITY,
        )

        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL)
        triangles = _cube()
        self.raw = _stl(triangles)
        cube = self.make_asset(self.owner, "signed-nozzle-seam-adhesion.stl")
        paint = store_paint(self.owner, cube.pk, {"seam_paint": _brush(triangles, SEAM_LEFT)})
        model = dict(self.item(cube, POSE["x_mm"]), **POSE, paint_asset_id=str(paint.pk))
        brush = {"mode": "seam", "auto_supports": False}
        completed = []
        with native_transport(recipe) as (receipt, _plate, output):
            for width, variant, quality in ((.4, STOCK_VARIANT, STOCK_VARIANT_QUALITY), (.6, VARIANT, VARIANT_QUALITY)):
                selection = dict(recipe, variant_path=variant, variant_quality_path=quality)
                for adhesion in ("brim", "none"):
                    options = dict(source_receipt=receipt, brush=brush, plate_objects=[model], model_adhesion=adhesion)
                    preview = self.client.post("/api/printing/slicer/cura-preview/", dict(selection, **options),
                                               content_type="application/json")
                    self.assertEqual(preview.status_code, 200, preview.content[:450])
                    evidence = preview.json()["preview"]
                    self.assertEqual(evidence["cura_brush_modes"], ["seam"])
                    self.assertEqual(evidence["cura_model_adhesion"], adhesion)
                    self.assertFalse(any(feature.startswith("SUPPORT") for feature in evidence["feature_counts"]))
                    self.assertEqual(evidence["feature_counts"].get("SKIRT", 0) > 0, adhesion == "brim")
                    job = self.create_and_start(cura_selection=selection, **options)
                    self.assertEqual(process_queued_job(job)["status"], "completed")
                    completed.append((job, width, adhesion, output[-1]))
            for bad in (
                {"model_adhesion": "raft"},
                {"model_adhesion": None},
                {"brush": {"mode": "seam+support", "auto_supports": False}},
                {"brush": {"mode": "seam", "auto_supports": 1}},
                {"plate_objects": [model, self.item(cube, -40)]},
                {"plate_controls": {"adhesion": "none", "auto_supports": False}},
            ):
                response = self.client.post(JOBS, self.payload(**(dict(cura_selection=selection, **options) | bad)),
                                            content_type="application/json")
                self.assertEqual(response.status_code, 400, response.content)
        for job, width, adhesion, native in completed:
            settings = SliceJob.objects.get(pk=job).settings["cura_offline"]
            self.assertEqual(settings["scope"], "cura-offline-nozzle-seam-adhesion-job-v1")
            self.assertEqual(settings["model_adhesion"], adhesion)
            self.assertRegex(settings["brush_sha256"], r"^[0-9a-f]{64}$")
            asset = self.assert_library_roundtrip(job)
            self.assertEqual(asset.metadata["cura_model_adhesion"], adhesion)
            self.assertEqual(asset.metadata["cura_brush_recipe"], brush)
            self.assertEqual(asset.metadata["cura_native_gcode_sha256"], hashlib.sha256(native).hexdigest())
            with asset.file.storage.open(asset.file.name, "rb") as file:
                witness = verify_seam_adhesion(file.read(), width, adhesion)
            self.assertGreaterEqual(witness["seam_starts"]["left"], 48)
            print(f"Signed Cura {width:g} seam + {adhesion}: {witness['seam_starts']}, {witness['deposition']}")
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    @tag("signed_cura_nozzle_seam")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_signed_nozzle_seam_paint_previews_and_reopens_privately(self):
        from core.slicer_paint_assets import store_paint
        from core.slicer_preview import generated_preview
        from scripts.check_cura_brush_preview import _brush, _cube, _seam_starts, _stl
        from scripts.check_cura_nozzle_variant import (
            QUALITY, MATERIAL, STOCK_VARIANT, STOCK_VARIANT_QUALITY, VARIANT, VARIANT_QUALITY,
        )
        from scripts.check_cura_prepared_nozzle import _native_witness

        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL)
        triangles = _cube()
        self.raw = _stl(triangles)
        cube = self.make_asset(self.owner, "signed-nozzle-seam.stl")
        paint = store_paint(self.owner, cube.pk, {
            "seam_paint": _brush(triangles, {0: (4, 5, 10, 11), 1: (6, 7, 8, 9)}),
        })
        body = dict(self.item(cube, 38), y_mm=-34, paint_asset_id=str(paint.pk))
        brush = {"mode": "seam", "auto_supports": False}
        centre = (155.5, 83.5)
        cases = []
        with native_transport(recipe) as (receipt, _plate, output):
            for width, variant, quality in ((.4, STOCK_VARIANT, STOCK_VARIANT_QUALITY),
                                             (.6, VARIANT, VARIANT_QUALITY)):
                selection = dict(recipe, variant_path=variant, variant_quality_path=quality)
                request = dict(selection, source_receipt=receipt, brush=brush, plate_objects=[body])
                preview = self.client.post("/api/printing/slicer/cura-preview/", request, content_type="application/json")
                self.assertEqual(preview.status_code, 200, preview.content[:400])
                evidence = preview.json()["preview"]
                self.assertEqual(evidence["cura_brush_modes"], ["seam"])
                self.assertEqual(evidence["cura_nozzle"]["diameter_mm"], width)
                self.assertEqual(_seam_starts(evidence, centre, minimum=40)["left"], 49 if width == .4 else 48)
                job_id = self.create_and_start(cura_selection=selection, source_receipt=receipt,
                                               brush=brush, plate_objects=[body])
                self.assertEqual(process_queued_job(job_id)["status"], "completed")
                cases.append((job_id, width, output[-1]))
            for changed in (
                {"brush": {"mode": "seam+support", "auto_supports": False}},
                {"brush": {"mode": "seam", "auto_supports": 1}},
                {"plate_objects": [body, dict(self.item(cube, -42), y_mm=12)]},
                {"plate_volumes": [self.volume("negative", 38, -34)]},
            ):
                response = self.client.post(JOBS, self.payload(**({
                    "cura_selection": selection, "source_receipt": receipt, "brush": brush,
                    "plate_objects": [body],
                } | changed)), content_type="application/json")
                self.assertEqual(response.status_code, 400, response.content)
            self.assertEqual(len(output), 4)
        for job_id, width, raw in cases:
            asset = self.assert_library_roundtrip(job_id)
            self.assertEqual(asset.metadata["cura_brush_recipe"], brush)
            self.assertEqual(asset.metadata["cura_native_gcode_sha256"], hashlib.sha256(raw).hexdigest())
            self.assertEqual(asset.metadata["cura_nozzle"]["diameter_mm"], width)
            saved = SliceJob.objects.get(pk=job_id)
            self.assertEqual(saved.settings["cura_offline"]["scope"], "cura-offline-nozzle-seam-job-v1")
            with asset.file.storage.open(asset.file.name, "rb") as store:
                content = store.read()
            starts = _seam_starts(generated_preview(content.decode("utf-8")), centre, minimum=40)
            self.assertGreaterEqual(starts["left"], 48)
            _native_witness(content, width, centre)
            print(f"Signed Cura nozzle {width:g} seam-painted private output reopened: {dict(starts)}")
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    @tag("signed_cura_cross_brand_nozzles")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_material_bound_quality_catalogue_only_through_authenticated_app(self):
        recipe = dict(SELECTION, machine="dagoma_sigma_pro",
                      quality="quality/dagoma/dagoma_sigma_pro_global_h0.2.inst.cfg",
                      material="materials/generic_pla_175.xml.fdm_material")
        endpoint = "/api/printing/slicer/cura-preview/nozzles/"
        with native_transport(recipe, catalogue_only=True) as (receipt, _plate, output):
            source = dict(recipe, source_receipt=receipt)
            response = self.client.post(endpoint, source, content_type="application/json")
            self.assertEqual(response.status_code, 200, response.content[:400])
            row = response.json()
            self.assertEqual(row["source_receipt"], receipt)
            self.assertFalse(row["nozzle_options"])
            self.assertEqual([option["variant_name"] for option in row["catalogue_nozzle_options"]],
                             ["Brass 0.4mm", "Steel 0.4mm", "Brass 0.8mm", "Steel 0.8mm"])
            mismatched = self.client.post(endpoint, dict(source, material="materials/generic_petg_175.xml.fdm_material"),
                                          content_type="application/json")
            self.assertEqual(mismatched.status_code, 200, mismatched.content[:400])
            self.assertFalse(mismatched.json()["catalogue_nozzle_options"])
            self.assertFalse(output)
        self.assertFalse(SliceJob.objects.exists())

    @tag("signed_cura_cross_brand_nozzles")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_nested_quality_paths_survive_the_authenticated_catalogue_contract(self):
        base = "quality/elegoo/centauri_carbon"
        recipe = dict(SELECTION, machine="elegoo_centauri_carbon",
                      quality=f"{base}/elegoo_cc_layer_0.24.inst.cfg",
                      material="materials/generic_petg_175.xml.fdm_material")
        with native_transport(recipe, catalogue_only=True) as (receipt, _plate, output):
            response = self.client.post("/api/printing/slicer/cura-preview/nozzles/",
                                        dict(recipe, source_receipt=receipt), content_type="application/json")
            self.assertEqual(response.status_code, 200, response.content[:400])
            result = response.json()
            self.assertEqual(result["source_receipt"], receipt)
            self.assertFalse(result["nozzle_options"])
            self.assertEqual([option["variant_quality_path"] for option in result["catalogue_nozzle_options"]],
                             [f"{base}/petg/nozzle_0_{width}/elegoo_cc_petg_nozzle_0.{width}_layer_0.24.inst.cfg"
                              for width in ("40", "60")])
            self.assertFalse(output)
        self.assertFalse(SliceJob.objects.exists())
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    @tag("signed_cura_cross_brand_nozzles")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_cross_brand_nozzle_discovery_preview_and_private_library(self):
        from scripts.check_cura_cross_brand_nozzles import POSES, PROFILES, witness
        from scripts.check_cura_nozzle_variant import MATERIAL, _cube_fixture

        self.raw = _cube_fixture()
        cube = self.make_asset(self.owner, "cross-brand-nozzle-cube.stl")
        parts = [dict(self.item(cube, x), y_mm=y) for x, y in POSES]
        completed = []
        for machine in ("artillery_sidewinder_x1", "sovol_sv06"):
            quality = PROFILES[machine][0]
            recipe = dict(SELECTION, machine=machine, quality=quality, material=MATERIAL)
            with native_transport(recipe) as (receipt, _plate, output):
                source = dict(recipe, source_receipt=receipt)
                options = self.client.post("/api/printing/slicer/cura-preview/nozzles/", source,
                                           content_type="application/json")
                self.assertEqual(options.status_code, 200, options.content[:400])
                sizes = (.3, .6) if machine == "artillery_sidewinder_x1" else (.5, .6)
                choices = [row for row in options.json()["nozzle_options"] if row["nozzle"]["diameter_mm"] in sizes]
                self.assertEqual(tuple(choice["nozzle"]["diameter_mm"] for choice in choices), sizes)
                unexecuted_material = ("generic_petg_175" if machine == "artillery_sidewinder_x1" else "generic_abs_175")
                other = self.client.post("/api/printing/slicer/cura-preview/nozzles/",
                                         dict(source, material=f"materials/{unexecuted_material}.xml.fdm_material"),
                                         content_type="application/json")
                self.assertEqual(other.status_code, 200, other.content)
                self.assertFalse(other.json()["nozzle_options"])
                self.assertTrue(other.json()["catalogue_nozzle_options"])
                for choice in choices:
                    provenance = choice["nozzle"]
                    self.assertTrue(provenance["plain_only"])
                    width = provenance["diameter_mm"]
                    chosen = dict(recipe, variant_path=choice["variant_path"], variant_quality_path=choice["variant_quality_path"])
                    rows = parts if width == .6 else parts[:1]
                    data = dict(chosen, source_receipt=receipt, plate_objects=rows)
                    result = self.client.post("/api/printing/slicer/cura-preview/", data, content_type="application/json")
                    self.assertEqual(result.status_code, 200, result.content[:450])
                    self.assertEqual(result.json()["preview"]["cura_nozzle"], provenance)
                    witness(output[-1], machine, width, len(rows))
                    unsupported = dict(data, plate_controls={"adhesion": "brim", "auto_supports": False})
                    response = self.client.post("/api/printing/slicer/cura-preview/", unsupported, content_type="application/json")
                    self.assertEqual(response.status_code, 422, response.content)
                    response = self.client.post(JOBS, self.payload(cura_selection=chosen, source_receipt=receipt,
                        plate_objects=rows, plate_controls=unsupported["plate_controls"]), content_type="application/json")
                    self.assertEqual(response.status_code, 400, response.content)
                    job = self.create_and_start(cura_selection=chosen, source_receipt=receipt, plate_objects=rows)
                    self.assertEqual(process_queued_job(job)["status"], "completed")
                    completed.append((job, machine, width, provenance, output[-1], len(rows)))
        for job, machine, width, provenance, raw, count in completed:
            asset = self.assert_library_roundtrip(job)
            self.assertEqual(asset.metadata["cura_nozzle"], provenance)
            self.assertEqual(asset.metadata["cura_native_gcode_sha256"], hashlib.sha256(raw).hexdigest())
            with asset.file.storage.open(asset.file.name, "rb") as native:
                report = witness(native.read(), machine, width, count)
            print(f"Signed {machine} {width:g} mm reopened: {report['models']}")
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    @tag("signed_cura_nozzle_jobs")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_nozzle_options_and_transient_preview_share_the_same_installed_recipe(self):
        from scripts.check_cura_nozzle_variant import QUALITY, MATERIAL, _cube_fixture
        from scripts.check_cura_prepared_nozzle import _native_witness
        from slicer_worker.cura_resource_manifest import read_cura_resource_manifest
        from slicer_worker.cura_version_store import read_qualified_cura_version

        options_url = "/api/printing/slicer/cura-preview/nozzles/"
        preview_url = "/api/printing/slicer/cura-preview/"
        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL)
        store = Path(os.environ["MAKERVAULT_CURA_TEST_STORE"])
        runtime, _ = read_qualified_cura_version(store, SELECTION["version"])
        manifest = read_cura_resource_manifest(runtime, SELECTION["version"])
        self.raw = _cube_fixture()
        cube = self.make_asset(self.owner, "preview-nozzle-cube.stl")
        assets_before = FileAsset.objects.count()
        with native_transport(recipe) as (receipt, plate, native_output):
            selection = dict(recipe, source_receipt=receipt)
            options = self.client.post(options_url, selection, content_type="application/json")
            self.assertEqual(options.status_code, 200, options.content)
            self.assertEqual(options["Cache-Control"], "no-store")
            result = options.json()
            self.assertEqual((result["source_receipt"], result["selection"]), (receipt, recipe))
            choices = [row for row in result["nozzle_options"] if row["nozzle"]["diameter_mm"] in (.4, .6)]
            self.assertEqual([row["nozzle"]["diameter_mm"] for row in choices], [.4, .6])
            for override in ({"machine": "anycubic_kobra"},
                             {"material": "materials/generic_petg_175.xml.fdm_material"},
                             {"quality": SELECTION["quality"]}):
                mismatched = self.client.post(options_url, selection | override, content_type="application/json")
                self.assertEqual(mismatched.status_code, 200, mismatched.content)
                self.assertEqual(mismatched.json()["nozzle_options"], [])
            stale = self.client.post(options_url, dict(selection, source_receipt="0" * 64),
                                     content_type="application/json")
            self.assertEqual(stale.status_code, 422, stale.content)
            for choice in choices:
                source = choice["nozzle"]
                self.assertEqual(source["sha256"], manifest[choice["variant_path"]])
                self.assertEqual(source["tool_quality_sha256"], manifest[choice["variant_quality_path"]])
                # A discovery result also contains UI decoration. Replay only
                # the two signed selectors; the slicing envelope is strict.
                request = {**selection, **{k: choice[k] for k in ("variant_path", "variant_quality_path")},
                           "plate_objects": [dict(self.item(cube, 38), y_mm=-34)]}
                result = self.client.post(preview_url, request, content_type="application/json")
                self.assertEqual(result.status_code, 200, result.content[:400])
                self.assertEqual(result["Cache-Control"], "no-store")
                self.assertEqual(result.json()["source_receipt"], receipt)
                self.assertEqual(result.json()["preview"]["cura_nozzle"], source)
                self.assertNotIn("gcode", result.json())
                evidence = _native_witness(native_output[-1], source["diameter_mm"],
                                           (plate.width / 2 + 38, plate.depth / 2 - 34))
                print(f"Signed Cura Workbench preview {source['diameter_mm']:g} kept {evidence['wall_bounds_mm']}.")
                pair_xy = ((-44, -25), (47, 31))
                pair_request = dict(request, plate_objects=[dict(self.item(cube, x), y_mm=y) for x, y in pair_xy])
                pair = self.client.post(preview_url, pair_request, content_type="application/json")
                self.assertEqual(pair.status_code, 200, pair.content[:450])
                walls = pair.json()["preview"]["cura_nozzle_model_wall_moves"]
                self.assertEqual(len(walls), 2)
                self.assertGreaterEqual(min(walls), 100)
                for x, y in pair_xy:
                    _native_witness(native_output[-1], source["diameter_mm"],
                                    (plate.width / 2 + x, plate.depth / 2 + y), pair=True)
            for bad, expected in (
                (dict(request, variant_name=choice["variant_name"]), 400),
                (dict(request, source_receipt="0" * 64), 422),
                (dict(request, plate_objects=[self.item(self.other_asset, 0)]), 422),
                (dict(request, plate_objects=[self.item(cube, -40), self.item(cube, 0), self.item(cube, 32)]), 400),
                # The now-qualified combined scope still needs both stored masks.
                (dict(request, brush={"mode": "seam+support", "auto_supports": False}), 422),
                (dict(request, brush={"mode": "fuzzy", "auto_supports": False}), 400),
                (dict(request, plate_controls={"adhesion": "unknown", "auto_supports": False}), 422),
            ):
                self.assertEqual(self.client.post(preview_url, bad, content_type="application/json").status_code,
                                 expected)
            self.assertEqual(len(native_output), 4)
        self.assertEqual(FileAsset.objects.count(), assets_before)
        self.assertFalse(SliceJob.objects.exists())

    @tag("signed_cura_nozzle_jobs")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_nozzles_queue_and_reopen_with_exact_provenance(self):
        from decimal import Decimal
        from scripts.check_cura_nozzle_variant import (
            QUALITY, MATERIAL, STOCK_VARIANT, STOCK_VARIANT_QUALITY, VARIANT, VARIANT_QUALITY, _cube_fixture,
        )
        from scripts.check_cura_prepared_nozzle import _native_witness
        from slicer_worker.cura_runtime_lock import cura_runtime_lease
        from slicer_worker.cura_resource_manifest import read_cura_resource_manifest
        from slicer_worker.cura_version_store import read_qualified_cura_version

        store = Path(os.environ["MAKERVAULT_CURA_TEST_STORE"])
        runtime, _ = read_qualified_cura_version(store, SELECTION["version"])
        manifest = read_cura_resource_manifest(runtime, SELECTION["version"])
        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL)
        self.raw = _cube_fixture()
        cube = self.make_asset(self.owner, "nozzle-cube.stl")
        completed = []
        with native_transport(recipe) as (receipt, plate, native_output):
            for width, variant, tool_quality in ((.4, STOCK_VARIANT, STOCK_VARIANT_QUALITY),
                                                 (.6, VARIANT, VARIANT_QUALITY)):
                with self.subTest(nozzle=width):
                    selection = dict(recipe, variant_path=variant, variant_quality_path=tool_quality)
                    item = dict(self.item(cube, 38), y_mm=-34)
                    job_id = self.create_and_start(plate_objects=[item], cura_selection=selection,
                                                   source_receipt=receipt)
                    row = SliceJob.objects.get(pk=job_id)
                    self.assertEqual(row.nozzle_mm, Decimal(str(width)))
                    expected = {"resource": variant, "sha256": manifest[variant], "diameter_mm": width,
                                "tool_quality_resource": tool_quality, "tool_quality_sha256": manifest[tool_quality]}
                    self.assertEqual(row.settings["cura_offline"]["nozzle"], expected)
                    self.assertEqual(process_queued_job(job_id)["status"], "completed")
                    completed.append((job_id, width, selection, expected, native_output[-1]))
                    pair_items = [dict(self.item(cube, px), y_mm=py) for px, py in ((-44, -25), (47, 31))]
                    pair_job = self.create_and_start(plate_objects=pair_items, cura_selection=selection,
                                                     source_receipt=receipt)
                    self.assertEqual(process_queued_job(pair_job)["status"], "completed")
                    completed.append((pair_job, width, selection, expected, native_output[-1]))
            self.assertEqual(len(native_output), 4)
            unsafe = self.create_and_start(
                plate_objects=[self.item(cube, 10.5 - plate.width / 2)],
                cura_selection=selection, source_receipt=receipt,
            )
            self.assertEqual(process_queued_job(unsafe)["status"], "failed")
            bad = SliceJob.objects.get(pk=unsafe)
            self.assertIsNone(bad.output_asset_id)
            self.assertIn("Cura adhesion", bad.message)
            self.assertIn("inside the build volume", bad.message)
            self.assertIn("clear of exclusion zones", bad.message)
            for malformed in (
                {"cura_selection": dict(selection, variant_quality_path=STOCK_VARIANT_QUALITY)},
                {"source_receipt": "0" * 64},
                {"plate_objects": [self.item(self.other_asset, 0)]},
                {"plate_objects": [self.item(cube, -40), self.item(cube, 0), self.item(cube, 32)]},
            ):
                attempt = self.client.post(JOBS, self.payload(**({
                    "cura_selection": selection, "source_receipt": receipt, "plate_objects": [self.item(cube, 0)],
                } | malformed)), content_type="application/json")
                self.assertEqual(attempt.status_code, 400, attempt.content)
            with cura_runtime_lease(store, recipe["version"], exclusive=True):
                locked = self.client.post(JOBS, self.payload(cura_selection=selection, source_receipt=receipt,
                                          plate_objects=[self.item(cube, 0)]), content_type="application/json")
                self.assertEqual(locked.status_code, 400, locked.content)
        # This reopen is outside the live installer/worker context.
        for job_id, width, selection, expected, native in completed:
            with self.subTest(reopen=width):
                asset = self.assert_library_roundtrip(job_id)
                self.assertEqual(asset.metadata["cura_recipe"], selection)
                self.assertEqual(asset.metadata["cura_nozzle"], expected)
                self.assertEqual(asset.metadata["cura_source_receipt"], receipt)
                self.assertEqual(asset.metadata["cura_native_gcode_sha256"], hashlib.sha256(native).hexdigest())
                with asset.file.storage.open(asset.file.name, "rb") as saved:
                    output_bytes = saved.read()
                rows = SliceJob.objects.get(pk=job_id).settings["plate_objects"]
                pair = len(rows) == 2
                evidence = [_native_witness(output_bytes, width,
                                            (plate.width / 2 + row["x_mm"], plate.depth / 2 + row["y_mm"]), pair=pair)
                            for row in rows]
                for action in ("upload", "print"):
                    with self.assertRaisesRegex(GcodeSubmissionError, "printer selected when slicing"):
                        submit(MagicMock(), self.owner, {"confirmed": True, "request_id": str(uuid.uuid4()),
                               "source": "makervault", "action": action, "file_asset_id": str(asset.pk)})
                print(f"Signed private Cura {width:g} nozzle saved {[row['wall_bounds_mm'] for row in evidence]} at 0.20 mm layers.")
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    @patch("core.slicer_cura_preview_api._preview_on_worker")
    @patch("core.slicer_cura_preview_api._approved_plate", return_value=(RECEIPT, BED))
    @patch("core.slicer_cura_preview_api._approved_nozzle")
    def test_variant_jobs_do_not_fallback_when_selection_or_provenance_changes(self, approved, plate, worker):
        recipe = dict(SELECTION, variant_path="variants/nozzle.inst.cfg",
                      variant_quality_path="quality/tool.inst.cfg")
        source = {"resource": recipe["variant_path"], "sha256": "b" * 64, "diameter_mm": .6,
                  "tool_quality_resource": recipe["variant_quality_path"], "tool_quality_sha256": "c" * 64}
        approved.return_value = source
        attempt = self.client.post(JOBS, self.payload(cura_selection=recipe), content_type="application/json")
        self.assertEqual(attempt.status_code, 400)
        approved.assert_not_called()
        for change in ("selector", "stored_digest", "diameter", "installer_digest"):
            with self.subTest(change=change):
                approved.return_value = source
                job_id = self.create_and_start(cura_selection=recipe, source_receipt=RECEIPT)
                job = SliceJob.objects.get(pk=job_id)
                private = job.settings["cura_offline"]
                if change == "selector":
                    private["selection"]["variant_quality_path"] = "quality/wrong.inst.cfg"
                elif change == "stored_digest":
                    private["nozzle"]["sha256"] = "d" * 64
                elif change == "diameter":
                    job.nozzle_mm = "0.40"
                else:
                    approved.return_value = source | {"tool_quality_sha256": "d" * 64}
                job.save(update_fields=["settings", "nozzle_mm"])
                self.assertEqual(process_queued_job(job_id)["status"], "failed")
                job.refresh_from_db()
                self.assertIsNone(job.output_asset_id)
        worker.assert_not_called()

    @staticmethod
    def volume(kind, x, y, *, depth=10, height=6, width=10, settings=None):
        return {"id": str(uuid.uuid4()), "kind": kind, "shape": "box", "coordinate_space": "world",
                "x_mm": x, "y_mm": y, "z_mm": 6, "width_mm": width, "depth_mm": depth, "height_mm": height,
                "rotation_xyz_deg": [0, 0, 0], "scale_xyz_percent": [100, 100, 100],
                "settings": settings or {}}

    @patch("core.slicer_cura_preview_api._approved_plate", return_value=(
        RECEIPT, dict(BED, negative_cutter_limit=2, infill_modifier=True)))
    @patch("core.slicer_cura_preview_api._preview_on_worker")
    def test_modifier_changes_fail_closed_after_queueing(self, worker, plate):
        cutter = self.volume("negative", -10, 0)
        infill = self.volume("modifier", 8, 0, settings={"sparse_infill_density": 80})
        for volume_index, changes in ((0, {"x_mm": -9}), (1, {"settings": {"sparse_infill_density": 42}})):
            with self.subTest(volume_index=volume_index, changes=changes):
                job_id = self.create_and_start(plate_volumes=[cutter, infill])
                row = SliceJob.objects.get(pk=job_id)
                row.settings["plate_volumes"][volume_index].update(changes)
                row.save(update_fields=["settings"])
                self.assertEqual(process_queued_job(job_id)["status"], "failed")
                row.refresh_from_db()
                self.assertIsNone(row.output_asset_id)
        worker.assert_not_called()

    @patch("core.slicer_cura_preview_api._approved_plate", return_value=(
        RECEIPT, dict(BED, negative_cutter_limit=2, infill_modifier=True)))
    def test_invalid_modifier_draft_is_never_saved(self, plate):
        model = self.item(self.asset, 0)
        cutter = self.volume("negative", 0, 0)
        infill = self.volume("modifier", 8, 0, settings={"sparse_infill_density": 80})
        for volumes in ([], [cutter, cutter], [cutter, {**infill, "id": cutter["id"]}],
                        [dict(cutter, id=model["instance_id"])],
                        [dict(cutter, shape="sphere")],
                        [dict(infill, settings={"wall_loops": 2})],
                        [infill, self.volume("modifier", 8, 0, settings={"sparse_infill_density": 60})]):
            with self.subTest(volumes=volumes):
                result = self.client.post(JOBS, self.payload(plate_objects=[model], plate_volumes=volumes),
                                          content_type="application/json")
                self.assertEqual(result.status_code, 400, result.content)
        result = self.client.post(JOBS, self.payload(
            plate_objects=[model, self.item(self.asset, 45)], plate_volumes=[cutter]),
            content_type="application/json")
        self.assertEqual(result.status_code, 400, result.content)
        self.assertFalse(SliceJob.objects.exists())

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_modifier_job_and_private_reopen_keep_native_regional_effects(self):
        from core.slicer_preview import generated_preview
        from scripts.check_cura_positive_modifier import CENTER, VOLUME_WITNESS_SELECTIONS, _box_stl, _inside_length

        self.raw = _box_stl((0, 0, 6), (42, 32, 12))
        model = dict(self.item(self.make_asset(self.owner, "regional-box.stl"), CENTER[0]), y_mm=CENTER[1])
        cutter = self.volume("negative", CENTER[0] + 8, CENTER[1])
        infill = self.volume("modifier", CENTER[0] + 8, CENTER[1], width=18, depth=18, height=7,
                             settings={"sparse_infill_density": 80})
        for machine, (quality, material) in VOLUME_WITNESS_SELECTIONS.items():
            recipe = dict(SELECTION, machine=machine, quality=quality, material=material)
            with self.subTest(machine=machine), native_transport(recipe) as (receipt, plate, _native_output):
                results = []
                for volumes in ([cutter], [cutter, infill]):
                    job_id = self.create_and_start(plate_objects=[model], cura_selection=recipe,
                                                   plate_volumes=volumes)
                    self.assertEqual(process_queued_job(job_id)["status"], "completed")
                    asset = self.assert_library_roundtrip(job_id)
                    self.assertEqual(asset.metadata["cura_source_receipt"], receipt)
                    self.assertEqual([volume["id"] for volume in asset.metadata["cura_plate_volumes"]],
                                     [volume["id"] for volume in volumes])
                    self.assertIs(asset.metadata["printer_submission_verified"], False)
                    with asset.file.storage.open(asset.file.name, "rb") as saved:
                        paths = generated_preview(saved.read().decode())
                    self.assertTrue(paths["complete"])
                    self.assertFalse(paths["sampled"])
                    results.append(paths["segments"])

                x, y = CENTER[0] + plate.width / 2, CENTER[1] + plate.depth / 2

                def deposition(rows, dx, dy, radius, features):
                    box = (x + dx - radius, y + dy - radius, x + dx + radius, y + dy + radius)
                    return sum(_inside_length(row, box) for row in rows
                               if row[5] in features and 3.8 <= row[4] <= 8.2)

                both = results[1]
                self.assertLess(deposition(both, 8, 0, 2.4, {"WALL-OUTER", "WALL-INNER", "SKIN", "FILL"}), .01)
                baseline, modified = [deposition(rows, 14, 4, 1.8, {"FILL"}) for rows in results]
                self.assertGreater(modified, 1.5 * baseline)
                self.assertGreater(baseline, 100)
                untouched = [deposition(rows, -11, 10, 2.4, {"FILL"}) for rows in results]
                self.assertAlmostEqual(*untouched, delta=1)

    def test_cura_object_walls_flags_and_order_are_exact(self):
        from core.slicer_cura_preview_contract import object_process_settings

        rows = [{}, {"process_overrides": {"wall_loops": 5}}]
        self.assertEqual(object_process_settings(rows, walls=True), {"object_walls": [None, 5]})
        self.assertEqual(object_process_settings(list(reversed(rows)), walls=True), {"object_walls": [5, None]})
        with self.assertRaises(ValueError):
            object_process_settings(rows)
        for value in (0, 13, False, 5.0, "5", None, [5]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                object_process_settings([{"process_overrides": {"wall_loops": value}}], walls=True)
        with self.assertRaises(ValueError):
            object_process_settings([{"process_overrides": {"wall_loops": 5, "speed_print": 180}}], walls=True)

    def test_cura_object_infill_preserves_zero_inherit_order_and_bounds(self):
        from core.slicer_cura_preview_contract import object_process_settings

        rows = [{}, {"process_overrides": {"wall_loops": 4, "sparse_infill_density": 0}}]
        self.assertEqual(object_process_settings(rows, walls=True, infill=True),
                         {"object_walls": [None, 4], "object_infill": [None, 0]})
        with self.assertRaises(ValueError):
            object_process_settings(rows, walls=True)
        for value in (None, True, -1, .8, 101, float("inf"), float("nan"), "60"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                object_process_settings([{"process_overrides": {"sparse_infill_density": value}}], infill=True)

    def test_cura_plate_process_controls_validate_and_preserve_explicit_zero(self):
        from core.slicer_cura_preview_contract import validate_nozzle_plate_controls

        base = {"adhesion": "none", "auto_supports": False}
        self.assertEqual(validate_nozzle_plate_controls(base, 2), base)
        selected = dict(base, wall_loops=4, top_shell_layers=0, bottom_shell_layers=7, sparse_infill_density=0)
        self.assertEqual(validate_nozzle_plate_controls(selected, 2), selected)
        self.assertEqual(validate_nozzle_plate_controls(dict(base, sparse_infill_density=12.12346), 1)["sparse_infill_density"], 12.1235)
        for key, value in (("sparse_infill_density", float("nan")), ("sparse_infill_density", .2),
                           ("sparse_infill_density", True), ("wall_loops", 0), ("wall_loops", 4.0),
                           ("wall_loops", 13), ("top_shell_layers", -1), ("bottom_shell_layers", 21),
                           ("initial_bottom_layers", 7), ("infill_line_distance", 1),
                           ("layer_height", .01), ("initial_layer_print_height", True),
                           ("outer_wall_speed", float("inf")), ("travel_speed", 301),
                           ("initial_layer_speed", 0), ("initial_layer_travel_speed", float("nan")),
                           ("support_threshold_angle", 90), ("support_top_z_distance", -1),
                           ("skirt_loops", 0), ("skirt_distance", 31), ("brim_width", 0),
                           ("support_bottom_z_distance", -1), ("support_interface_top_layers", 11),
                           ("support_interface_top_layers", True), ("support_interface_top_layers", 1.5),
                           ("support_interface_bottom_layers", False), ("support_interface_bottom_layers", 11),
                           ("initial_layer_width_percent", 151), ("sparse_infill_width_percent", 74),
                           ("sparse_infill_width_percent", 151), ("sparse_infill_width_percent", True),
                           ("support_interface_top_density", 0), ("support_interface_bottom_density", True),
                           ("support_interface_top_density", 101), ("support_interface_bottom_density", float("nan")),
                           ("outer_wall_width_percent", 151), ("inner_wall_width_percent", False),
                           ("skin_width_percent", float("inf"))):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                validate_nozzle_plate_controls(dict(base, **{key: value}), 1)

    @tag("signed_cura_workbench_controls", "signed_cura_workbench_strength")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_plate_density_and_shell_counts_preserve_object_precedence(self):
        from scripts.check_cura_nozzle_plate_controls import (
            exterior_surface_paths, infill_pattern_fixture, infill_pattern_paths, sparse_line_witness,
        )
        from scripts.check_cura_nozzle_variant import MATERIAL, QUALITY, STOCK_VARIANT, STOCK_VARIANT_QUALITY

        self.raw = infill_pattern_fixture()
        model = self.make_asset(self.owner, "native-plate-process.stl")
        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL, variant_path=STOCK_VARIANT,
                      variant_quality_path=STOCK_VARIANT_QUALITY)
        single = [self.item(model, 0)]
        mid = ("right", 4.)
        with native_transport(recipe) as (receipt, plate, _):
            def native(rows=single, **settings):
                controls = {"adhesion": "none", "auto_supports": False, **settings}
                job = self.create_and_start(cura_selection=recipe, source_receipt=receipt,
                                            plate_objects=rows, plate_controls=controls)
                result = process_queued_job(job)
                self.assertEqual(result["status"], "completed", (controls, result))
                output = self.assert_library_roundtrip(job)
                self.assertEqual(output.metadata["cura_plate_controls"], controls)
                with output.file.storage.open(output.file.name, "rb") as stream:
                    raw = stream.read()
                if settings.get("sparse_infill_pattern") == "lines":
                    return sparse_line_witness(raw, z=4.), exterior_surface_paths(raw)
                return infill_pattern_paths(raw, plate.width / 2 if len(rows) == 2 else None), exterior_surface_paths(raw)

            (default_fill, default_directions, _), (default_skin, default_walls) = native()
            (zero_fill, _, _), (zero_skin, zero_walls) = native(sparse_infill_density=0)
            self.assertFalse(zero_fill)
            self.assertEqual(zero_skin.keys(), default_skin.keys())
            self.assertAlmostEqual(zero_walls[4., b"WALL-OUTER"], default_walls[4., b"WALL-OUTER"], delta=.03)
            (dense_fill, dense_directions, _), _ = native(sparse_infill_density=70)
            self.assertEqual(len(default_directions[mid]), 3)
            self.assertEqual(len(dense_directions[mid]), 1)
            self.assertGreater(dense_fill[mid], 2 * default_fill[mid])

            (spacing_before, flow_before), (skins_before, walls_before) = native(
                sparse_infill_density=20, sparse_infill_pattern="lines")
            (spacing_after, flow_after), (skins_after, walls_after) = native(
                sparse_infill_density=20, sparse_infill_pattern="lines", sparse_infill_width_percent=125)
            self.assertAlmostEqual(spacing_before, 2., delta=.02)
            self.assertAlmostEqual(spacing_after, 2.5, delta=.02)
            self.assertAlmostEqual(flow_after / flow_before, 1.25, delta=.002)
            self.assertEqual(skins_after.keys(), skins_before.keys())
            for z, paths in skins_after.items():
                self.assertEqual([(a, b) for a, b, _ in paths], [(a, b) for a, b, _ in skins_before[z]])
                for (_, _, observed), (_, _, reference) in zip(paths, skins_before[z], strict=True):
                    self.assertAlmostEqual(observed, reference, delta=.00004)  # G-code E rounding
            for feature in (b"WALL-OUTER", b"WALL-INNER"):
                self.assertAlmostEqual(walls_after[4., feature], walls_before[4., feature], delta=.03)
            print("Signed independent sparse width:", spacing_before, spacing_after, flow_before, flow_after, flush=True)

            inherited = self.item(model, 44)
            overridden = dict(self.item(model, -44), process_overrides={"sparse_infill_density": 0, "wall_loops": 2})
            (grid_fill, grid_directions, grid_walls), (_, pair_walls) = native(
                [overridden, inherited], sparse_infill_density=70, sparse_infill_pattern="grid", wall_loops=4)
            self.assertFalse(any(side == "left" for side, _ in grid_fill))
            self.assertEqual(len(grid_directions[mid]), 2)
            self.assertGreater(grid_fill[mid], 2 * default_fill[mid])
            self.assertAlmostEqual(grid_walls["left", 4.], grid_walls["right", 4.], delta=.03)
            # Compared with two default two-wall objects, only the inheriting one adds walls.
            self.assertGreater(pair_walls[4., b"WALL-INNER"], 3.5 * default_walls[4., b"WALL-INNER"])
            self.assertLess(pair_walls[4., b"WALL-INNER"], 4.3 * default_walls[4., b"WALL-INNER"])

            _, (closed, closed_walls) = native(top_shell_layers=2, bottom_shell_layers=7)
            self.assertEqual(sorted(z for z in closed if z > 4), [7.8, 8.])
            self.assertEqual(sorted(z for z in closed if z < 4), [.2, .4, .6, .8, 1., 1.2, 1.4])
            _, (no_top, no_top_walls) = native(top_shell_layers=0)
            _, (no_bottom, no_bottom_walls) = native(bottom_shell_layers=0)
            self.assertEqual(set(no_top), {z for z in default_skin if z < 4})
            self.assertEqual(set(no_bottom), {z for z in default_skin if z > 4})
            for walls in (closed_walls, no_top_walls, no_bottom_walls):
                self.assertAlmostEqual(walls[4., b"WALL-OUTER"], default_walls[4., b"WALL-OUTER"], delta=.03)
                self.assertAlmostEqual(walls[4., b"WALL-INNER"], default_walls[4., b"WALL-INNER"], delta=.03)
            print("Signed plate density, Z4 mm: default", default_fill[mid], "70% Lines",
                  dense_fill[mid], "70% Grid with 0% local", grid_fill[mid],
                  "paired inner walls mm", pair_walls[4., b"WALL-INNER"], "skin Z", sorted(closed), flush=True)
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    @tag("signed_cura_workbench_controls", "signed_cura_workbench_motion")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_native_wall_skin_widths_apply_independently(self):
        from scripts.check_cura_nozzle_plate_controls import infill_pattern_fixture, long_deposition_flow
        from scripts.check_cura_nozzle_variant import MATERIAL, QUALITY, STOCK_VARIANT, STOCK_VARIANT_QUALITY

        self.raw = infill_pattern_fixture()
        model = self.make_asset(self.owner, "native-independent-wall-and-skin-width.stl")
        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL,
                      variant_path=STOCK_VARIANT, variant_quality_path=STOCK_VARIANT_QUALITY)
        roles = (b"WALL-OUTER", b"WALL-INNER", b"SKIN")
        with native_transport(recipe) as (receipt, _, _):
            def run(**settings):
                controls = {"adhesion": "none", "auto_supports": False, **settings}
                job_id = self.create_and_start(cura_selection=recipe, source_receipt=receipt,
                                               plate_objects=[self.item(model, 0)], plate_controls=controls)
                outcome = process_queued_job(job_id)
                self.assertEqual(outcome["status"], "completed", (controls, outcome))
                output = self.assert_library_roundtrip(job_id)
                self.assertEqual(output.metadata["cura_plate_controls"], controls)
                with output.file.storage.open(output.file.name, "rb") as stream:
                    raw = stream.read()
                return long_deposition_flow(raw, 1., roles), long_deposition_flow(raw, 4., {b"FILL"})[b"FILL"]

            default, fill = run()
            for parameter, feature in zip(("outer_wall_width_percent", "inner_wall_width_percent", "skin_width_percent"),
                                          roles, strict=True):
                chosen, current_fill = run(**{parameter: 125})
                self.assertEqual(set(chosen), set(roles))
                for key in roles:
                    self.assertAlmostEqual(chosen[key] / default[key], 1.25 if key == feature else 1, delta=.002)
                self.assertAlmostEqual(current_fill / fill, 1, delta=.002)
                print("Signed scoped path width", parameter, default, chosen, flush=True)
            merged, current_fill = run(outer_wall_width_percent=125, inner_wall_width_percent=112.5,
                                       skin_width_percent=125, ironing_type="top", top_surface_pattern="lines",
                                       bottom_surface_pattern="zigzag")
            for key, factor in zip(roles, (1.25, 1.125, 1.25), strict=True):
                self.assertAlmostEqual(merged[key] / default[key], factor, delta=.002)
            self.assertAlmostEqual(current_fill / fill, 1, delta=.002)
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    @tag("signed_cura_workbench_controls", "signed_cura_workbench_motion")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_plate_heights_and_feed_controls_change_only_selected_motion(self):
        from scripts.check_cura_nozzle_plate_controls import infill_pattern_fixture, layer_and_feed_paths
        from scripts.check_cura_nozzle_variant import MATERIAL, QUALITY, STOCK_VARIANT, STOCK_VARIANT_QUALITY

        self.raw = infill_pattern_fixture()
        model = self.make_asset(self.owner, "native-layer-and-speed.stl")
        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL, variant_path=STOCK_VARIANT,
                      variant_quality_path=STOCK_VARIANT_QUALITY)
        with native_transport(recipe) as (receipt, _, _):
            def native(**settings):
                controls = {"adhesion": "none", "auto_supports": False, **settings}
                job = self.create_and_start(cura_selection=recipe, source_receipt=receipt,
                                            plate_objects=[self.item(model, 0)], plate_controls=controls)
                result = process_queued_job(job)
                self.assertEqual(result["status"], "completed", (controls, result))
                output = self.assert_library_roundtrip(job)
                self.assertEqual(output.metadata["cura_plate_controls"], controls)
                with output.file.storage.open(output.file.name, "rb") as stream:
                    return layer_and_feed_paths(stream.read())

            default, before, before_travel = native()
            first_only, _, _ = native(initial_layer_print_height=.24)
            main_only, _, _ = native(layer_height=.16)
            combined, feeds, travels = native(layer_height=.16, initial_layer_print_height=.24,
                outer_wall_speed=37, inner_wall_speed=43, sparse_infill_speed=47, travel_speed=131)
            self.assertEqual(default[:4], [.2, .4, .6, .8])
            self.assertEqual(first_only[:4], [.24, .44, .64, .84])
            self.assertEqual(main_only[:4], [.2, .36, .52, .68])
            self.assertEqual(combined[:4], [.24, .4, .56, .72])
            for feature, baseline, target in ((b"WALL-OUTER", 30, 37), (b"WALL-INNER", 60, 43),
                                              (b"FILL", 60, 47), (b"SKIN", 30, 30)):
                self.assertEqual(before[feature].most_common(1)[0][0], baseline)
                self.assertEqual(feeds[feature].most_common(1)[0][0], target)
            self.assertEqual(before_travel.most_common(1)[0][0], 120)
            self.assertEqual(travels.most_common(1)[0][0], 131)
            # Native resolution validation uses the exact selected nozzle and fails
            # closed even though .5 is numerically valid for a larger nozzle.
            rejected = self.create_and_start(cura_selection=recipe, source_receipt=receipt,
                plate_objects=[self.item(model, 0)], plate_controls={
                    "adhesion": "none", "auto_supports": False, "layer_height": .5,
                })
            self.assertEqual(process_queued_job(rejected)["status"], "failed")
            self.assertIsNone(SliceJob.objects.get(pk=rejected, owner=self.owner).output_asset_id)
            print("Signed main/first heights Z:", default[:4], main_only[:4], first_only[:4], combined[:4],
                  "feeds mm/s [outer, inner, fill, skin, travel] 37,43,47,30,131", flush=True)
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    @tag("signed_cura_workbench_controls", "signed_cura_workbench_motion")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_support_angle_gap_and_adhesion_process_settings(self):
        from scripts.check_cura_nozzle_plate_controls import (
            infill_pattern_fixture, sloped_support_fixture, support_and_adhesion_paths,
        )
        from scripts.check_cura_nozzle_variant import MATERIAL, QUALITY, STOCK_VARIANT, STOCK_VARIANT_QUALITY

        self.raw = sloped_support_fixture()
        slope = self.make_asset(self.owner, "native-support-slope.stl")
        self.raw = infill_pattern_fixture()
        box = self.make_asset(self.owner, "native-adhesion-box.stl")
        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL, variant_path=STOCK_VARIANT,
                      variant_quality_path=STOCK_VARIANT_QUALITY)
        with native_transport(recipe) as (receipt, _, _):
            def native(model, supports, adhesion, **settings):
                controls = dict(settings, auto_supports=supports, adhesion=adhesion)
                job = self.create_and_start(cura_selection=recipe, source_receipt=receipt,
                                            plate_objects=[self.item(model, 0)], plate_controls=controls)
                result = process_queued_job(job)
                self.assertEqual(result["status"], "completed", (controls, result))
                output = self.assert_library_roundtrip(job)
                self.assertEqual(output.metadata["cura_plate_controls"], controls)
                with output.file.storage.open(output.file.name, "rb") as stream:
                    return support_and_adhesion_paths(stream.read())

            short = native(slope, True, "none", support_threshold_angle=25, support_top_z_distance=.2)
            long = native(slope, True, "none", support_threshold_angle=25, support_top_z_distance=.6)
            steep = native(slope, True, "none", support_threshold_angle=65, support_top_z_distance=.2)
            self.assertGreater(short[0][b"SUPPORT"], 5000)
            self.assertGreater(short[0][b"SUPPORT-INTERFACE"], 500)
            self.assertAlmostEqual(short[1] - long[1], .4, delta=.03)
            self.assertFalse(steep[0])
            self.assertAlmostEqual(short[3], steep[3], delta=.03)
            self.assertAlmostEqual(short[3], long[3], delta=.03)
            tree = native(slope, True, "none", support_structure="tree", support_threshold_angle=25,
                          support_top_z_distance=.6)
            self.assertGreater(tree[0][b"SUPPORT"], 1000)
            self.assertAlmostEqual(tree[1], long[1], delta=.03)
            self.assertAlmostEqual(tree[3], long[3], delta=.03)

            skirt_one = native(box, False, "skirt", skirt_loops=1, skirt_distance=3)
            skirt_three = native(box, False, "skirt", skirt_loops=3, skirt_distance=9)
            brim_two = native(box, False, "brim", brim_width=2)
            brim_six = native(box, False, "brim", brim_width=6)
            self.assertGreater(skirt_three[0][b"SKIRT"], 2 * skirt_one[0][b"SKIRT"])
            self.assertAlmostEqual(skirt_one[2], 30.4, delta=.03)
            self.assertAlmostEqual(skirt_three[2], 44, delta=.03)
            self.assertAlmostEqual(brim_six[2] - brim_two[2], 8, delta=.03)
            self.assertAlmostEqual(brim_six[3], brim_two[3], delta=.03)
            print("Signed support .2/.6 highest Z:", short[1], long[1], "skirt spans:", skirt_one[2], skirt_three[2],
                  "brim spans:", brim_two[2], brim_six[2], flush=True)
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    @tag("signed_cura_workbench_controls", "signed_cura_workbench_motion")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_startup_print_and_travel_feeds_are_independent(self):
        from scripts.check_cura_nozzle_plate_controls import infill_pattern_fixture, startup_feeds
        from scripts.check_cura_nozzle_variant import MATERIAL, QUALITY, STOCK_VARIANT, STOCK_VARIANT_QUALITY

        self.raw = infill_pattern_fixture()
        model = self.make_asset(self.owner, "native-startup-speed.stl")
        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL,
                      variant_path=STOCK_VARIANT, variant_quality_path=STOCK_VARIANT_QUALITY)
        with native_transport(recipe) as (receipt, _, _):
            def native(**settings):
                controls = {"adhesion": "none", "auto_supports": False, **settings}
                job = self.create_and_start(cura_selection=recipe, source_receipt=receipt,
                                            plate_objects=[self.item(model, 0)], plate_controls=controls)
                result = process_queued_job(job)
                self.assertEqual(result["status"], "completed", (controls, result))
                output = self.assert_library_roundtrip(job)
                self.assertEqual(output.metadata["cura_plate_controls"], controls)
                with output.file.storage.open(output.file.name, "rb") as file:
                    feeds, travel = startup_feeds(file.read())
                return [[feeds[layer, b"WALL-OUTER"].most_common(1)[0][0], travel[layer].most_common(1)[0][0]]
                        for layer in (0, 1, 4)]

            default = native()
            print_only = native(initial_layer_speed=17)
            travel_only = native(initial_layer_travel_speed=87)
            combined = native(initial_layer_speed=17, initial_layer_travel_speed=87)
            self.assertEqual(default, [[30, 60], [30, 90], [30, 120]])
            self.assertEqual(print_only, [[17, 60], [23.5, 90], default[-1]])
            self.assertEqual(travel_only, [[30, 87], [30, 103.5], default[-1]])
            self.assertEqual(combined, [[17, 87], [23.5, 103.5], default[-1]])
            print("Signed startup outer wall / XY travel feeds:", default, print_only, travel_only, combined, flush=True)
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    def test_cura_exterior_surface_controls_reject_shared_skin_or_native_settings(self):
        from core.slicer_cura_preview_contract import CURA_SURFACE_PATTERNS, CURA_TOP_SURFACE_PATTERNS, validate_nozzle_plate_controls

        for key, modes in (("top_surface_pattern", CURA_TOP_SURFACE_PATTERNS),
                           ("bottom_surface_pattern", CURA_SURFACE_PATTERNS)):
            for mode in modes:
                settings = {"adhesion": "none", "auto_supports": False, key: mode}
                self.assertEqual(validate_nozzle_plate_controls(settings, 1), settings)
            for mode in ("rectilinear", None, True, [], {}):
                with self.subTest(key=key, mode=mode), self.assertRaises(ValueError):
                    validate_nozzle_plate_controls({"adhesion": "none", "auto_supports": False, key: mode}, 1)
        for key, value in (("bottom_surface_pattern", "monotonic_lines"), ("roofing_layer_count", 20),
                           ("top_bottom_pattern", "lines"), ("skin_monotonic", True)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_nozzle_plate_controls({"adhesion": "none", "auto_supports": False, key: value}, 1)

    @tag("signed_cura_workbench_controls", "signed_cura_workbench_strength")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_exterior_surface_patterns_preserve_internal_skin(self):
        from scripts.check_cura_nozzle_plate_controls import (
            exterior_orientation, exterior_surface_paths, ironing_terrace_fixture, support_landing_fixture,
        )
        from scripts.check_cura_nozzle_variant import MATERIAL, QUALITY, STOCK_VARIANT, STOCK_VARIANT_QUALITY

        self.raw = support_landing_fixture()
        asset = self.make_asset(self.owner, "external-skin-shelf.stl")
        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL, variant_path=STOCK_VARIANT,
                      variant_quality_path=STOCK_VARIANT_QUALITY)
        with native_transport(recipe) as (receipt, _, _):
            def native(top=None, bottom=None, model=asset):
                controls = {"adhesion": "none", "auto_supports": False,
                            **({"top_surface_pattern": top} if top else {}),
                            **({"bottom_surface_pattern": bottom} if bottom else {})}
                job = self.create_and_start(cura_selection=recipe, source_receipt=receipt,
                                            plate_objects=[self.item(model, 0)], plate_controls=controls)
                result = process_queued_job(job)
                self.assertEqual(result["status"], "completed", (controls, result))
                output = self.assert_library_roundtrip(job)
                self.assertEqual(output.metadata["cura_plate_controls"], controls)
                with output.file.storage.open(output.file.name, "rb") as stream:
                    return exterior_surface_paths(stream.read())

            plain, baseline = native()
            roof, roof_shell = native(top="concentric")
            floor, floor_shell = native(bottom="concentric")
            both, both_shell = native(top="concentric", bottom="concentric")
            top_z = (3., 13.)
            bottom_z = (.2, 10.2)
            subskin_z = (.4, 10.4, 12.8)
            for states in (roof_shell, floor_shell, both_shell):
                self.assertEqual(states.keys(), baseline.keys())
                for key, amount in baseline.items():
                    self.assertAlmostEqual(states[key], amount, delta=.03, msg=str(key))
            for z in top_z + bottom_z + subskin_z:
                orientations = [exterior_orientation(state[z]) for state in (plain, roof, floor, both)]
                print("Signed Cura exterior orientations at Z", z, orientations, flush=True)
                for index, changed in enumerate((False, z in top_z, z in bottom_z, z in top_z + bottom_z)):
                    if changed:
                        self.assertGreater(orientations[index][0], 20)
                        self.assertGreater(orientations[index][90], 20)
                        self.assertLess(orientations[index][45] + orientations[index][135], 5)
                    else:
                        self.assertEqual(orientations[index], orientations[0], (z, index))

            zig, _ = native(top="zigzag", bottom="zigzag")
            def joined(paths):
                return sum(first[1] == second[0] for first, second in zip(paths, paths[1:]))

            for z in top_z + bottom_z:
                self.assertLess(joined(plain[z]), 10)
                self.assertGreater(joined(zig[z]), 50, z)
            for z in subskin_z:
                self.assertEqual(exterior_orientation(zig[z]), exterior_orientation(plain[z]), z)
                self.assertEqual(joined(zig[z]), joined(plain[z]), z)

            # The terraces disambiguate lines that only happen to traverse in
            # monotonic order on the more symmetric shelf fixture.
            self.raw = ironing_terrace_fixture()
            terraces = self.make_asset(self.owner, "external-skin-terraces.stl")
            straight, _ = native(top="lines", model=terraces)
            monotonic, _ = native(top="monotonic_lines", model=terraces)

            def traversal(paths, z):
                # Both terrace roofs use 135° lines. Their projection onto X+Y
                # measures line order independently of alternating endpoint travel.
                normal = [a[0] + a[1] for a, b, _ in paths[z]
                          if abs(b[0] - a[0]) > 3 and abs(b[1] - a[1]) > 3]
                return (sum(y - x > .1 for x, y in zip(normal, normal[1:])),
                        sum(x - y > .1 for x, y in zip(normal, normal[1:])))

            for z in (6., 12.):
                straight_order, monotonic_order = traversal(straight, z), traversal(monotonic, z)
                print("Signed straight vs monotonic travel order at Z", z, straight_order, monotonic_order, flush=True)
                self.assertEqual(exterior_orientation(straight[z]), exterior_orientation(monotonic[z]))
                self.assertLess(straight_order[0], 3)
                self.assertGreater(straight_order[1], 35)
                self.assertGreater(monotonic_order[0], 35)
                self.assertLess(monotonic_order[1], 3)
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    def test_cura_sparse_infill_pattern_admits_only_native_choices(self):
        from core.slicer_cura_preview_contract import CURA_SPARSE_INFILL_PATTERNS, validate_nozzle_plate_controls

        base = {"adhesion": "none", "auto_supports": False}
        for mode in CURA_SPARSE_INFILL_PATTERNS:
            controls = dict(base, sparse_infill_pattern=mode)
            self.assertEqual(validate_nozzle_plate_controls(controls, 2), controls)
        for mode in (None, "adaptivecubic", "rectilinear", True, {}, ["gyroid"]):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                validate_nozzle_plate_controls(dict(base, sparse_infill_pattern=mode), 2)
        for unsafe in ({"infill_angles": "[0]"}, {"infill_line_distance": 0}):
            with self.subTest(unsafe=unsafe), self.assertRaises(ValueError):
                validate_nozzle_plate_controls(dict(base, sparse_infill_pattern="grid", **unsafe), 2)

    @tag("signed_cura_workbench_controls", "signed_cura_workbench_strength")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_sparse_infill_patterns_and_local_density(self):
        from core.slicer_cura_preview_contract import CURA_SPARSE_INFILL_PATTERNS
        from scripts.check_cura_nozzle_plate_controls import infill_pattern_fixture, infill_pattern_paths
        from scripts.check_cura_nozzle_variant import MATERIAL, QUALITY, STOCK_VARIANT, STOCK_VARIANT_QUALITY

        self.raw = infill_pattern_fixture()
        model = self.make_asset(self.owner, "native-infill-pattern.stl")
        base = {"adhesion": "none", "auto_supports": False}
        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL,
                      variant_path=STOCK_VARIANT, variant_quality_path=STOCK_VARIANT_QUALITY)
        samples = {}
        with native_transport(recipe) as (receipt, plate, _):
            def signed(pattern, models, paired=False):
                controls = dict(base, **({"sparse_infill_pattern": pattern} if pattern else {}))
                job = self.create_and_start(cura_selection=recipe, source_receipt=receipt,
                                            plate_objects=models, plate_controls=controls)
                result = process_queued_job(job)
                self.assertEqual(result["status"], "completed", (pattern, result))
                asset = self.assert_library_roundtrip(job)
                self.assertEqual(asset.metadata["cura_plate_controls"], controls)
                with asset.file.storage.open(asset.file.name, "rb") as file:
                    return infill_pattern_paths(file.read(), plate.width / 2 if paired else None)

            single = [self.item(model, 0)]
            for mode in (None, *CURA_SPARSE_INFILL_PATTERNS):
                samples[mode] = signed(mode, single)
                fill, angles, walls = samples[mode]
                self.assertGreater(len(fill), 14, mode)
                self.assertEqual(walls.keys(), samples[None][2].keys())
                for key, length in walls.items():
                    self.assertAlmostEqual(length, samples[None][2][key], delta=.02, msg=str((mode, key)))
            self.assertEqual(samples[None], samples["cubic"], "Profile default no longer uses the signed cubic pattern")
            fingerprints = {mode: tuple((key, round(length, 1), len(samples[mode][1][key]))
                                        for key, length in sorted(samples[mode][0].items()))
                            for mode in CURA_SPARSE_INFILL_PATTERNS}
            self.assertEqual(len(set(fingerprints.values())), len(CURA_SPARSE_INFILL_PATTERNS))
            central = ("right", 4.)
            for mode, expected in (("lines", 1), ("grid", 2), ("triangles", 3), ("cubic", 3)):
                self.assertEqual(len(samples[mode][1][central]), expected, mode)
            self.assertGreater(len(samples["gyroid"][1][central]), 10)
            self.assertLess(sum(samples["lightning"][0].values()), .8 * sum(samples["grid"][0].values()))
            off = dict(self.item(model, 44), process_overrides={"sparse_infill_density": 0})
            dense = dict(self.item(model, -44), process_overrides={"sparse_infill_density": 70})
            paths, directions, shell = signed("grid", [dense, off], paired=True)
            self.assertFalse(any(side == "right" for side, _ in paths))
            self.assertGreater(len([z for side, z in paths if side == "left"]), 14)
            self.assertEqual(len(directions["left", 4.]), 2, "Local 70% must use Grid rather than default Lines")
            self.assertEqual({side for side, z in shell}, {"left", "right"})
            self.assertGreater(paths["left", 4.], 2 * samples["grid"][0][central])
            print("Signed sparse infill per pattern (mm):",
                  {mode: round(sum(samples[mode][0].values()), 1) for mode in CURA_SPARSE_INFILL_PATTERNS},
                  "combined local Grid at 70% / 0%, Z4:", round(paths["left", 4.], 1), paths.get(("right", 4.), 0),
                  flush=True)
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    def test_cura_seam_position_is_bounded_and_separate_from_brush(self):
        from core.slicer_cura_preview_contract import validate_nozzle_plate_controls

        base = {"adhesion": "none", "auto_supports": False}
        for mode in ("nearest", "rear", "random"):
            controls = dict(base, seam_position=mode)
            self.assertEqual(validate_nozzle_plate_controls(controls, 2), controls)
        for mode in (None, "aligned", "shortest", "back", True, {}, ["rear"]):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                validate_nozzle_plate_controls(dict(base, seam_position=mode), 2)
        for unsafe in ({"z_seam_y": 500}, {"brush": {"mode": "seam"}}):
            with self.subTest(unsafe=unsafe), self.assertRaises(ValueError):
                validate_nozzle_plate_controls(dict(base, seam_position="rear", **unsafe), 2)

    @tag("signed_cura_workbench_controls", "signed_cura_workbench_motion")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_seam_positions_keep_model_relative_rear_and_wall_geometry(self):
        from collections import Counter
        from scripts.check_cura_nozzle_plate_controls import seam_position_fixture, seam_position_paths
        from scripts.check_cura_nozzle_variant import MATERIAL, QUALITY, STOCK_VARIANT, STOCK_VARIANT_QUALITY
        from slicer_worker import cura_qualified_runner

        self.raw = seam_position_fixture()
        model = self.make_asset(self.owner, "native-seam-cylinder.stl")
        models = [dict(self.item(model, 78), y_mm=75),
                  dict(self.item(model, -70), y_mm=-62, scale_percent=70)]
        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL,
                      variant_path=STOCK_VARIANT, variant_quality_path=STOCK_VARIANT_QUALITY)
        samples = {}
        with (native_transport(recipe) as (receipt, plate, _),
              patch.object(cura_qualified_runner, "run_staged_acceptance",
                           wraps=cura_qualified_runner.run_staged_acceptance) as native_slice):
            cx, cy = plate.width / 2, plate.depth / 2
            for mode in (None, "rear", "nearest", "random"):
                controls = {"adhesion": "none", "auto_supports": False,
                            **({"seam_position": mode} if mode else {})}
                job = self.create_and_start(cura_selection=recipe, source_receipt=receipt,
                                            plate_objects=models, plate_controls=controls)
                result = process_queued_job(job)
                self.assertEqual(result["status"], "completed", result)
                profile = native_slice.call_args.kwargs["_profile_binding"]
                if mode is None:
                    self.assertNotIn("z_seam_type", profile.settings)
                    self.assertNotIn("z_seam_type", profile.tools[0])
                asset = self.assert_library_roundtrip(job)
                self.assertEqual(asset.metadata["cura_plate_controls"], controls)
                with asset.file.storage.open(asset.file.name, "rb") as source:
                    samples[mode] = seam_position_paths(source.read(), cx)
            for mode, (starts, walls) in samples.items():
                self.assertEqual(Counter(model for model, z in starts), {"left": 42, "right": 60})
                self.assertEqual(walls.keys(), samples[None][1].keys())
                for key, width in walls.items():
                    self.assertAlmostEqual(width, samples[None][1][key], delta=.03, msg=str((mode, key)))
            centers = {"left": (cx - 70, cy - 62, 10.5), "right": (cx + 78, cy + 75, 15)}
            def relative(mode, model):
                x, y, r = centers[model]
                return [(px - x, py - y) for (owner, _), (px, py) in samples[mode][0].items() if owner == model]
            for side in centers:
                rear = relative("rear", side)
                self.assertTrue(all(abs(x) < .1 and y > centers[side][2] - .4 for x, y in rear))
                scattered = relative("random", side)
                self.assertGreater(len(set(scattered)), 10)
                self.assertTrue(any(y < -3 for _, y in scattered))
                self.assertTrue(any(y > 3 for _, y in scattered))
            print("Signed per-model Rear, Nearest and Random seam starts:",
                  {str(mode): {side: (len(points := relative(mode, side)), len(set(points)), tuple(round(v, 3) for v in points[0]))
                               for side in centers} for mode in samples}, flush=True)
            self.assertTrue(any(any(abs(x) > 5 or y < 1 for x, y in relative("nearest", side))
                                for side in centers),
                            "Shortest did not follow a different approach from model-relative Rear")
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    @tag("signed_cura_workbench_controls", "signed_cura_workbench_motion")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_seam_only_can_use_automatic_supports(self):
        from core.slicer_paint_assets import store_paint
        from scripts.check_cura_brush_preview import _brush, _cantilever, _stl
        from scripts.check_cura_nozzle_support_paint import SEAM_LEFT, SEAM_RIGHT, verify_support_paths
        from scripts.check_cura_nozzle_variant import MATERIAL, QUALITY, STOCK_VARIANT, STOCK_VARIANT_QUALITY

        tri = _cantilever()
        self.raw = _stl(tri)
        asset = self.make_asset(self.owner, "signed-seam-auto-support.stl")
        plain = dict(self.item(asset, 10), y_mm=10)
        def model(mask):
            paint = store_paint(self.owner, asset.pk, {"seam_paint": _brush(tri, mask)})
            return dict(plain, paint_asset_id=str(paint.pk))

        left, right = model(SEAM_LEFT), model(SEAM_RIGHT)
        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL,
                      variant_path=STOCK_VARIANT, variant_quality_path=STOCK_VARIANT_QUALITY)
        with native_transport(recipe) as (receipt, _, _):
            def run(row, *, automatic, adhesion, painted=True):
                brush = {"mode": "seam", "auto_supports": automatic}
                intent = ({"brush": brush, **({"model_adhesion": adhesion} if adhesion != "skirt" else {})} if painted
                          else {"plate_controls": {"adhesion": adhesion, "auto_supports": automatic}})
                args = {"source_receipt": receipt, "plate_objects": [row], **intent}
                job_id = self.create_and_start(cura_selection=recipe, **args)
                completed = process_queued_job(job_id)
                self.assertEqual(completed["status"], "completed", (intent, completed))
                output = self.assert_library_roundtrip(job_id)
                if painted:
                    self.assertEqual(output.metadata["cura_brush_recipe"], brush)
                with output.file.storage.open(output.file.name, "rb") as file:
                    return verify_support_paths(file.read(), .4, automatic, adhesion=adhesion)

            request = dict(recipe, source_receipt=receipt, plate_objects=[left],
                           brush={"mode": "seam", "auto_supports": True}, model_adhesion="none")
            response = self.client.post("/api/printing/slicer/cura-preview/", request, content_type="application/json")
            self.assertEqual(response.status_code, 200, response.content[:500])
            self.assertEqual(response.json()["preview"]["cura_brush_modes"], ["seam"])
            self.assertGreater(response.json()["preview"]["feature_counts"]["SUPPORT"], 20)
            default = run(plain, automatic=True, adhesion="skirt", painted=False)
            toward_left = run(left, automatic=True, adhesion="skirt")
            toward_right = run(right, automatic=True, adhesion="skirt")
            alternate = run(left, automatic=True, adhesion="brim")
            off = run(left, automatic=False, adhesion="none")
            self.assertGreaterEqual(toward_left["seam_starts"]["left"], 54)
            self.assertGreaterEqual(toward_right["seam_starts"]["right"], 54)
            self.assertEqual(toward_left["seam_starts"], off["seam_starts"])
            self.assertEqual(alternate["seam_starts"], toward_left["seam_starts"])
            self.assertEqual({x["support_geometry_sha256"] for x in (default, toward_left, toward_right)},
                             {default["support_geometry_sha256"]})
            self.assertEqual(toward_left["native_model_wall_bounds_mm"], default["native_model_wall_bounds_mm"])
            legacy = {k: v for k, v in request.items() if k not in ("variant_path", "variant_quality_path", "model_adhesion")}
            rejected = self.client.post("/api/printing/slicer/cura-preview/", legacy, content_type="application/json")
            self.assertEqual(rejected.status_code, 400)
            print("Signed seam plus automatic support reopens:", toward_left["seam_starts"],
                  toward_right["seam_starts"], "same support paths", flush=True)
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    def test_cura_ironing_is_a_bounded_plate_control(self):
        from core.slicer_cura_preview_contract import validate_nozzle_plate_controls

        base = {"adhesion": "none", "auto_supports": False}
        for mode in ("no ironing", "top", "topmost"):
            controls = dict(base, ironing_type=mode)
            self.assertEqual(validate_nozzle_plate_controls(controls, 1), controls)
        for mode in (None, "solid", "adaptive", {}, 1):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                validate_nozzle_plate_controls(dict(base, ironing_type=mode), 1)
        with self.assertRaises(ValueError):
            validate_nozzle_plate_controls(dict(base, ironing_type="top", ironing_flow=100), 1)

    @tag("signed_cura_workbench_controls", "signed_cura_workbench_strength")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_ironing_is_per_model_top_surface_not_plate_highest_or_solid_layers(self):
        from scripts.check_cura_nozzle_plate_controls import ironing_paths, ironing_terrace_fixture
        from scripts.check_cura_nozzle_variant import MATERIAL, QUALITY, STOCK_VARIANT, STOCK_VARIANT_QUALITY

        self.raw = ironing_terrace_fixture()
        model = self.make_asset(self.owner, "native-ironing-terraces.stl")
        models = [self.item(model, 0), dict(self.item(model, -55), scale_percent=50)]
        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL,
                      variant_path=STOCK_VARIANT, variant_quality_path=STOCK_VARIANT_QUALITY)
        paths = {}
        shells = None
        with native_transport(recipe) as (receipt, plate, _):
            for mode in ("no ironing", "top", "topmost"):
                controls = {"adhesion": "none", "auto_supports": False, "ironing_type": mode}
                job = self.create_and_start(cura_selection=recipe, source_receipt=receipt,
                                            plate_objects=models, plate_controls=controls)
                result = process_queued_job(job)
                self.assertEqual(result["status"], "completed", result)
                asset = self.assert_library_roundtrip(job)
                self.assertEqual(asset.metadata["cura_plate_controls"], controls)
                with asset.file.storage.open(asset.file.name, "rb") as file:
                    paths[mode], walls = ironing_paths(file.read(), split_x=plate.width / 2 - 25)
                self.assertTrue(walls)
                if shells is None:
                    shells = walls
                else:
                    self.assertEqual(walls, shells)
            unsupported = self.client.post(JOBS, self.payload(
                cura_selection=recipe, source_receipt=receipt, plate_objects=models,
                plate_controls={"adhesion": "none", "auto_supports": False, "ironing_type": "solid"},
            ), content_type="application/json")
            self.assertEqual(unsupported.status_code, 400, unsupported.content)
        self.assertFalse(paths["no ironing"])
        self.assertEqual(set(paths["top"]), {("short", 3.), ("short", 6.), ("tall", 6.), ("tall", 12.)})
        self.assertGreater(min(paths["top"].values()), 40)
        self.assertEqual(paths["topmost"], {p: paths["top"][p] for p in (("short", 6.), ("tall", 12.))})
        self.assertFalse(PrinterGcodeSubmission.objects.exists())
        print("Signed Cura per-model terrace passes:", paths, "wall moves:", sum(shells.values()), flush=True)

    def test_cura_support_placement_is_a_bounded_plate_control(self):
        from core.slicer_cura_preview_contract import validate_nozzle_plate_controls

        base = {"adhesion": "none", "auto_supports": False}
        for placement in ("everywhere", "buildplate"):
            controls = dict(base, support_placement=placement)
            self.assertEqual(validate_nozzle_plate_controls(controls, 1), controls)
        for placement in (None, "none", {}, 1):
            with self.subTest(placement=placement), self.assertRaises(ValueError):
                validate_nozzle_plate_controls(dict(base, support_placement=placement), 1)
        with self.assertRaises(ValueError):
            validate_nozzle_plate_controls(dict(base, support_placement="buildplate", support_bottom_distance=0), 1)

    @tag("signed_cura_workbench_controls", "signed_cura_workbench_motion")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_support_placement_removes_only_model_landed_support(self):
        from core.slicer_preview import generated_preview
        from scripts.check_cura_nozzle_plate_controls import (
            support_landing_fixture, support_landing_paths, support_placement_wall_fingerprint,
        )
        from scripts.check_cura_nozzle_variant import MATERIAL, QUALITY, STOCK_VARIANT, STOCK_VARIANT_QUALITY

        self.raw = support_landing_fixture()
        model = self.make_asset(self.owner, "native-support-placement.stl")
        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL,
                      variant_path=STOCK_VARIANT, variant_quality_path=STOCK_VARIANT_QUALITY)
        with native_transport(recipe) as (receipt, plate, _):
            cases = {}
            identity = self.item(model, 0)
            for structure in ("normal", "tree"):
                for placement in ("everywhere", "buildplate"):
                    controls = {"adhesion": "none", "auto_supports": True,
                                "support_structure": structure, "support_placement": placement}
                    job_id = self.create_and_start(cura_selection=recipe, source_receipt=receipt,
                                                   plate_objects=[identity], plate_controls=controls)
                    completed = process_queued_job(job_id)
                    self.assertEqual(completed["status"], "completed", completed)
                    asset = self.assert_library_roundtrip(job_id)
                    self.assertEqual(asset.metadata["cura_plate_controls"], controls)
                    with asset.file.storage.open(asset.file.name, "rb") as saved:
                        preview = generated_preview(saved.read().decode())
                    self.assertTrue(preview["complete"])
                    self.assertFalse(preview["sampled"])
                    paths = preview["segments"]
                    cases[structure, placement] = support_landing_paths(paths, (plate.width / 2, plate.depth / 2))
                    if placement == "everywhere":
                        walls = support_placement_wall_fingerprint(paths)
                        self.assertGreater(cases[structure, placement][0], 20)
                    else:
                        self.assertEqual(cases[structure, placement][0], 0)
                        placed_walls = support_placement_wall_fingerprint(paths)
                        self.assertEqual(placed_walls.keys(), walls.keys())
                        for key, original in walls.items():
                            changed = placed_walls[key]
                            for a, b in zip(changed[:4], original[:4], strict=True):
                                self.assertAlmostEqual(a, b, delta=.02, msg=f"{structure} {key} changed wall bounds")
                            self.assertAlmostEqual(changed[4], original[4], delta=.25,
                                                   msg=f"{structure} {key} changed the shell length")
                    self.assertGreater(cases[structure, placement][1], 100)
            self.assertEqual(cases["normal", "buildplate"][1], cases["normal", "everywhere"][1])
            print("Signed Cura landing support moves (shelf, bed):", cases, flush=True)
            # Retain independent per-object support enables when the global
            # switch is off. The same build plate restriction must still hold.
            response = self.client.post("/api/printing/slicer/cura-preview/", {
                **recipe, "source_receipt": receipt,
                "plate_controls": {"adhesion": "none", "auto_supports": False, "support_placement": "buildplate"},
                "plate_objects": [dict(identity, process_overrides={"enable_support": "1"})],
            }, content_type="application/json")
            self.assertEqual(response.status_code, 200, response.content[:500])
            preview = response.json()["preview"]
            self.assertEqual(preview["cura_object_support"], [True])
            self.assertEqual(support_landing_paths(preview["segments"], (plate.width / 2, plate.depth / 2)),
                             cases["normal", "buildplate"])
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    @tag("signed_cura_workbench_controls", "signed_cura_workbench_motion")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_support_landing_gap_and_top_interface_layers(self):
        from core.slicer_preview import generated_preview
        from scripts.check_cura_nozzle_plate_controls import support_landing_fixture, support_interface_planes
        from scripts.check_cura_nozzle_variant import MATERIAL, QUALITY, STOCK_VARIANT, STOCK_VARIANT_QUALITY

        self.raw = support_landing_fixture()
        model = self.make_asset(self.owner, "native-landing-interface.stl")
        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL,
                      variant_path=STOCK_VARIANT, variant_quality_path=STOCK_VARIANT_QUALITY)
        cavity = "cavity", "SUPPORT"
        cavity_interface = "cavity", "SUPPORT-INTERFACE"
        bed = "bed", "SUPPORT"
        roof = "bed", "SUPPORT-INTERFACE"
        with native_transport(recipe) as (receipt, plate, _):
            def run(**overrides):
                controls = {"adhesion": "none", "auto_supports": True, **overrides}
                job_id = self.create_and_start(cura_selection=recipe, source_receipt=receipt,
                                               plate_objects=[self.item(model, 0)], plate_controls=controls)
                completed = process_queued_job(job_id)
                self.assertEqual(completed["status"], "completed", (controls, completed))
                asset = self.assert_library_roundtrip(job_id)
                self.assertEqual(asset.metadata["cura_plate_controls"], controls)
                with asset.file.storage.open(asset.file.name, "rb") as file:
                    preview = generated_preview(file.read().decode())
                self.assertTrue(preview["complete"])
                self.assertFalse(preview["sampled"])
                return support_interface_planes(preview["segments"], (plate.width / 2, plate.depth / 2))

            low = run(support_bottom_z_distance=.2, support_interface_top_layers=1)
            raised = run(support_bottom_z_distance=.6, support_interface_top_layers=1)
            thick = run(support_bottom_z_distance=.6, support_interface_top_layers=6)
            none = run(support_bottom_z_distance=.6, support_interface_top_layers=0)
            floor = run(support_placement="buildplate", support_bottom_z_distance=.6, support_interface_top_layers=1)
            tree = run(support_structure="tree", support_interface_top_layers=1)

            def cavity_start(paths):
                return min(paths[cavity] | paths[cavity_interface], default=None)

            print("Signed support landings:",
                  [(cavity_start(case), min(case[bed], default=None), sorted(case[roof]))
                   for case in (low, raised, thick, none, floor, tree)], flush=True)
            self.assertEqual((cavity_start(low), cavity_start(raised)), (3.4, 3.8))
            self.assertEqual(raised[bed], low[bed])
            self.assertEqual(min(low[bed]), .2)
            self.assertEqual(sorted(low[roof]), [9.8])
            self.assertEqual(sorted(thick[roof]), [8.8, 9., 9.2, 9.4, 9.6, 9.8])
            self.assertTrue(none[bed])
            self.assertFalse(none[roof])
            self.assertEqual(cavity_start(none), 3.8)
            self.assertIsNone(cavity_start(floor))
            self.assertEqual(floor[bed], low[bed])
            self.assertEqual(floor[roof], low[roof])
            self.assertTrue(tree[bed])
            self.assertEqual(tree[roof], low[roof])
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    @tag("signed_cura_workbench_controls", "signed_cura_workbench_motion")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_first_layer_width_and_independent_support_floor(self):
        from core.slicer_preview import generated_preview
        from scripts.check_cura_nozzle_plate_controls import (
            infill_pattern_fixture, long_wall_flow, support_and_adhesion_paths,
            support_interface_lengths, support_interface_planes, support_landing_fixture,
        )
        from scripts.check_cura_nozzle_variant import MATERIAL, QUALITY, STOCK_VARIANT, STOCK_VARIANT_QUALITY

        self.raw = infill_pattern_fixture()
        box = self.make_asset(self.owner, "native-first-layer-width.stl")
        self.raw = support_landing_fixture()
        bridge = self.make_asset(self.owner, "native-support-floor.stl")
        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL,
                      variant_path=STOCK_VARIANT, variant_quality_path=STOCK_VARIANT_QUALITY)
        with native_transport(recipe) as (receipt, plate, _):
            def native(model, **controls):
                job_id = self.create_and_start(cura_selection=recipe, source_receipt=receipt,
                                               plate_objects=[self.item(model, 0)], plate_controls=controls)
                completed = process_queued_job(job_id)
                self.assertEqual(completed["status"], "completed", (controls, completed))
                asset = self.assert_library_roundtrip(job_id)
                self.assertEqual(asset.metadata["cura_plate_controls"], controls)
                with asset.file.storage.open(asset.file.name, "rb") as file:
                    return file.read()

            normal = native(box, auto_supports=False, adhesion="brim", brim_width=6)
            wide = native(box, auto_supports=False, adhesion="brim", brim_width=6, initial_layer_width_percent=125)
            normal_flow, wide_flow = long_wall_flow(normal), long_wall_flow(wide)
            self.assertAlmostEqual(wide_flow[.2] / normal_flow[.2], 1.25, delta=.002)
            self.assertAlmostEqual(wide_flow[1.], normal_flow[1.], delta=.0001)
            size = [round(support_and_adhesion_paths(raw)[2], 2) for raw in (normal, wide)]
            self.assertEqual(size, [35.6, 35.5])  # 15x0.4 and 12x0.5 tracks preserve 6 mm nominal brim.

            cave, bed = ("cavity", "SUPPORT-INTERFACE"), ("bed", "SUPPORT-INTERFACE")
            reference, reference_planes = {}, {}
            for structure, count in (("normal", 0), ("normal", 1), ("normal", 4), ("tree", 0), ("tree", 4)):
                raw = native(bridge, auto_supports=True, adhesion="none", support_structure=structure,
                             support_interface_bottom_layers=count)
                preview = generated_preview(raw.decode())
                self.assertTrue(preview["complete"])
                self.assertFalse(preview["sampled"])
                result = support_interface_planes(preview["segments"], (plate.width / 2, plate.depth / 2))
                floor = sorted(z for z in result[cave] if z < 6)
                self.assertEqual(floor, [3.4, 3.6, 3.8, 4.][:count])
                self.assertEqual(sorted(result[bed]), [9.2, 9.4, 9.6, 9.8])
                self.assertTrue(result["cavity", "SUPPORT"])
                if count == 4:
                    reference[structure] = support_interface_lengths(preview["segments"], (plate.width / 2, plate.depth / 2))
                    reference_planes[structure] = result
            for structure, field, wanted in (("normal", "top", 65), ("normal", "bottom", 65),
                                             ("tree", "top", 65), ("tree", "bottom", 65)):
                raw = native(bridge, auto_supports=True, adhesion="none", support_structure=structure,
                             support_interface_bottom_layers=4, **{f"support_interface_{field}_density": wanted})
                preview = generated_preview(raw.decode())
                self.assertTrue(preview["complete"])
                self.assertFalse(preview["sampled"])
                after = support_interface_lengths(preview["segments"], (plate.width / 2, plate.depth / 2))
                before = reference[structure]
                control = "bottom" if field == "top" else "top"
                print("Signed", structure, "support", field, "density:", before, after, flush=True)
                self.assertGreater(after[field], 1.4 * before[field])
                if structure == "normal":
                    self.assertAlmostEqual(after[control], before[control], delta=.01)
                else:
                    # Cura uses roof density to shape and split tree branches.
                    # Both native pitches are checked during execution; the
                    # other interface still exists but its area can change.
                    old_planes = reference_planes[structure]
                    planes = support_interface_planes(preview["segments"], (plate.width / 2, plate.depth / 2))
                    observed = planes[bed] if control == "top" else {z for z in planes[cave] if z < 6}
                    expected = old_planes[bed] if control == "top" else {z for z in old_planes[cave] if z < 6}
                    self.assertEqual(observed, expected)
                # A support-density change can split model moves around travels.
                # Rounded G-code coordinates can shift the sum by a few ppm
                # without changing the wall geometry. Retain a 5 ppm bound.
                wall_tolerance = before["walls"] * 5e-6
                self.assertAlmostEqual(after["walls"], before["walls"], delta=wall_tolerance)
            print("Signed first layer wall flow:", normal_flow[.2], wide_flow[.2],
                  "brim spans:", size, "support floor: 0/1/4 with bed roof unchanged", flush=True)
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    def test_cura_raft_is_a_plate_style_not_a_paint_or_arbitrary_override(self):
        from core.slicer_cura_preview_contract import validate_nozzle_brush_adhesion, validate_nozzle_plate_controls

        controls = {"adhesion": "raft", "auto_supports": False}
        self.assertEqual(validate_nozzle_plate_controls(controls, 1), controls)
        with self.assertRaises(ValueError):
            validate_nozzle_brush_adhesion("raft")
        with self.assertRaises(ValueError):
            validate_nozzle_plate_controls(dict(controls, raft_margin=0), 1)

    @tag("signed_cura_workbench_controls", "signed_cura_workbench_motion")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_raft_is_independent_of_model_support(self):
        from core.slicer_preview import generated_preview
        from scripts.check_cura_brush_preview import _cantilever, _stl
        from scripts.check_cura_nozzle_variant import MATERIAL, QUALITY, STOCK_VARIANT, STOCK_VARIANT_QUALITY

        self.raw = _stl(_cantilever())
        model = self.make_asset(self.owner, "native-raft-cantilever.stl")
        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL,
                      variant_path=STOCK_VARIANT, variant_quality_path=STOCK_VARIANT_QUALITY)
        with native_transport(recipe) as (receipt, _, _):
            cases = {}
            raft_heights = {.24, .54, .74, .94}
            for adhesion, supports in (("none", False), ("raft", False), ("raft", True)):
                controls = {"adhesion": adhesion, "auto_supports": supports}
                job_id = self.create_and_start(cura_selection=recipe, source_receipt=receipt,
                                               plate_objects=[self.item(model, 0)], plate_controls=controls)
                completed = process_queued_job(job_id)
                self.assertEqual(completed["status"], "completed", completed)
                asset = self.assert_library_roundtrip(job_id)
                self.assertEqual(asset.metadata["cura_plate_controls"], controls)
                with asset.file.storage.open(asset.file.name, "rb") as saved:
                    raw = saved.read().decode()
                preview = generated_preview(raw)
                self.assertTrue(preview["complete"])
                self.assertFalse(preview["sampled"])
                walls = [r for r in preview["segments"] if r[5] == "WALL-OUTER"]
                first_z = min(r[4] for r in walls)
                first_walls = sorted(tuple(sorted((r[:2], r[2:4]))) for r in walls if r[4] == first_z)
                support = [r for r in preview["segments"] if r[5].startswith("SUPPORT")]
                early = [r for r in support if r[4] in raft_heights]
                late = [r for r in support if r[4] not in raft_heights]
                cases[adhesion, supports] = first_z, first_walls, {r[4] for r in early}, len(late)
            bare, raft, with_support = [cases[key] for key in (("none", False), ("raft", False), ("raft", True))]
            self.assertFalse(bare[2])
            self.assertEqual(bare[3], 0)
            self.assertEqual(raft[2], raft_heights)
            self.assertGreater(raft[0] - bare[0], .8)
            self.assertEqual(raft[1], bare[1])
            self.assertEqual(raft[3], 0)
            self.assertEqual(with_support[:3], raft[:3])
            self.assertGreater(with_support[3], 25)
            print("Cura raft first wall (none / raft):", bare[0], raft[0],
                  "base heights", sorted(raft[2]), "model support moves", with_support[3], flush=True)
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    def test_cura_tree_plate_controls_accept_only_native_structures(self):
        from core.slicer_cura_preview_contract import validate_nozzle_plate_controls

        base = {"adhesion": "none", "auto_supports": True}
        for structure in ("normal", "tree"):
            data = dict(base, support_structure=structure)
            self.assertEqual(validate_nozzle_plate_controls(data, 2), data)
        for unsupported in (None, {}, "organic", 1):
            with self.subTest(unsupported=unsupported), self.assertRaises(ValueError):
                validate_nozzle_plate_controls(dict(base, support_structure=unsupported), 2)
        with self.assertRaises(ValueError):
            validate_nozzle_plate_controls(dict(base, support_structure="tree", support_tree_tip_diameter=3), 2)

    @tag("signed_cura_workbench_controls", "signed_cura_workbench_motion")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_tree_support_is_native_and_keeps_local_support_off(self):
        from math import atan2, hypot
        from core.slicer_preview import generated_preview
        from scripts.check_cura_brush_preview import _cantilever, _stl
        from scripts.check_cura_nozzle_variant import MATERIAL, QUALITY, STOCK_VARIANT, STOCK_VARIANT_QUALITY
        from scripts.check_cura_positive_modifier import _walls

        self.raw = _stl(_cantilever())
        model = self.make_asset(self.owner, "native-tree-cantilever.stl")
        untouched, right = self.item(model, -43), self.item(model, 38)
        left_off = dict(untouched, process_overrides={"enable_support": "0"})
        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL,
                      variant_path=STOCK_VARIANT, variant_quality_path=STOCK_VARIANT_QUALITY)
        with native_transport(recipe) as (receipt, plate, _):
            split = plate.width / 2
            cases = {}
            for style, enabled in (("normal", False), ("normal", True), ("tree", True)):
                controls = {"adhesion": "none", "auto_supports": enabled, "support_structure": style}
                rows = [left_off, right]
                job_id = self.create_and_start(cura_selection=recipe, source_receipt=receipt, plate_objects=rows,
                                               plate_controls=controls)
                completed = process_queued_job(job_id)
                self.assertEqual(completed["status"], "completed", completed)
                asset = self.assert_library_roundtrip(job_id)
                self.assertEqual(asset.metadata["cura_plate_controls"], controls)
                self.assertEqual(asset.metadata["cura_object_support"], [False, None])
                with asset.file.storage.open(asset.file.name, "rb") as saved:
                    preview = generated_preview(saved.read().decode())
                self.assertTrue(preview["complete"])
                self.assertFalse(preview["sampled"])
                rows = preview["segments"]
                support = [r for r in rows if r[5].startswith("SUPPORT")]
                self.assertTrue(all(min(r[0], r[2]) > split for r in support))
                body = [r for r in support if r[5] == "SUPPORT" and .3 <= r[4] <= 3]
                directions = {round(atan2(r[3]-r[1], r[2]-r[0]) % 3.14159265, 2) for r in body}
                roof = [r for r in support if r[5] in ("SUPPORT-INTERFACE", "SUPPORT-ROOF")]
                cases[style, enabled] = (sum(hypot(r[2]-r[0], r[3]-r[1]) for r in support),
                                         len(roof), len(directions), _walls(rows))
            off, normal, tree = [cases[key] for key in (("normal", False), ("normal", True), ("tree", True))]
            self.assertEqual(off[0], 0)
            self.assertGreater(normal[0], 100)
            self.assertGreater(tree[0], 100)
            self.assertLess(tree[0], .85 * normal[0])
            self.assertGreater(tree[1], 20)
            self.assertGreater(tree[2], normal[2] + 10)
            self.assertEqual(tree[3], normal[3])
            self.assertEqual(tree[3], off[3])

            # The same tree graph must also work with the opposite direction
            # of inheritance: normal plate switch off, one model enabled.
            local_tree = {"adhesion": "none", "auto_supports": False, "support_structure": "tree"}
            response = self.client.post("/api/printing/slicer/cura-preview/", {
                **recipe, "source_receipt": receipt, "plate_controls": local_tree,
                "plate_objects": [untouched, dict(right, process_overrides={"enable_support": "1"})],
            }, content_type="application/json")
            self.assertEqual(response.status_code, 200, response.content[:500])
            checked = response.json()["preview"]
            self.assertEqual(checked["cura_plate_controls"], local_tree)
            self.assertEqual(checked["cura_object_support"], [None, True])
            paths = [r for r in checked["segments"] if r[5].startswith("SUPPORT")]
            self.assertGreater(len(paths), 25)
            self.assertTrue(all(min(r[0], r[2]) > split for r in paths))
            print("Cura tree native mm, roof moves and lower-path directions:",
                  tuple((round(case[0], 2), case[1], case[2]) for case in (off, normal, tree)),
                  "unchanged model walls", len(tree[3]), flush=True)
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    def test_cura_adaptive_plate_controls_are_strict_and_opt_in(self):
        from core.slicer_cura_preview_contract import validate_nozzle_plate_controls

        last_recipe = {"adhesion": "skirt", "auto_supports": False}
        self.assertEqual(validate_nozzle_plate_controls(last_recipe, 2), last_recipe)
        for requested in (True, False):
            current = dict(last_recipe, adaptive_layers=requested)
            self.assertEqual(validate_nozzle_plate_controls(current, 2), current)
        for unexpected in ({"adaptive_layers": 1}, {"adaptive_layers": "true"}, {"adaptive_layers": None},
                           {"adaptive_layer_height_variation": .02}, {"adaptive_layers": True, "layer_bands": []}):
            with self.subTest(unexpected=unexpected), self.assertRaises(ValueError):
                validate_nozzle_plate_controls(dict(last_recipe, **unexpected), 2)

    @tag("signed_cura_workbench_controls", "signed_cura_workbench_motion")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_adaptive_layers_use_a_shared_geometry_driven_schedule(self):
        from scripts.check_cura_layer_schedule import CENTERS, _increments, _roof_fixture, _wall_heights
        from scripts.check_cura_nozzle_variant import MATERIAL, QUALITY, STOCK_VARIANT, STOCK_VARIANT_QUALITY

        parts = []
        for index, (x, y) in enumerate(CENTERS):
            self.raw = _roof_fixture(0, 0, taper=bool(index))
            asset = self.make_asset(self.owner, f"adaptive-shared-{index}.stl")
            parts.append(dict(self.item(asset, x), y_mm=y))
        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL,
                      variant_path=STOCK_VARIANT, variant_quality_path=STOCK_VARIANT_QUALITY)
        with native_transport(recipe) as (receipt, plate, _):
            results = {}
            for enabled in (False, True):
                controls = {"adhesion": "none", "auto_supports": False, "adaptive_layers": enabled}
                job_id = self.create_and_start(cura_selection=recipe, source_receipt=receipt, plate_objects=parts,
                                               plate_controls=controls)
                complete = process_queued_job(job_id)
                self.assertEqual(complete["status"], "completed", complete)
                asset = self.assert_library_roundtrip(job_id)
                self.assertEqual(asset.metadata["cura_plate_controls"], controls)
                with asset.file.storage.open(asset.file.name, "rb") as source:
                    deposited = _wall_heights(source.read().decode(), plate)
                self.assertEqual(deposited[0], deposited[1])
                results[enabled] = deposited[0]
            self.assertEqual(set(_increments(results[False])), {.2})
            varied = _increments(results[True])
            self.assertGreater(len(varied), 1)
            self.assertTrue(all(.12 <= h <= .28 for h in varied))
            slope = _increments(results[True], (7, 10.5))
            straight = _increments(results[True], (1, 5.5))
            self.assertLess(min(slope), max(straight))
            self.assertLess(max(slope), max(straight))
            response = self.client.post("/api/printing/slicer/cura-preview/", {
                **recipe, "source_receipt": receipt, "plate_objects": parts, "plate_controls": controls,
            }, content_type="application/json")
            self.assertEqual(response.status_code, 200, response.content[:500])
            self.assertEqual(response.json()["preview"]["cura_plate_controls"], controls)
            print("Signed adaptive shared Z:", sorted(varied.items()), "slope", dict(slope),
                  "straight", dict(straight), flush=True)
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    def test_cura_fuzzy_object_requires_explicit_external_or_off_not_paint(self):
        from core.slicer_cura_preview_contract import object_process_settings, validate_object_fuzzy

        rows = [{"process_overrides": {"fuzzy_skin": "external"}}, {}]
        self.assertEqual(object_process_settings(rows, fuzzy=True), {"object_fuzzy": [True, None]})
        self.assertEqual(object_process_settings([{}, {"process_overrides": {"fuzzy_skin": "disabled_fuzzy"}}], fuzzy=True),
                         {"object_fuzzy": [None, False]})
        with self.assertRaises(ValueError):
            object_process_settings(rows)
        for invalid in ("none", "all", "hole", True, None, {}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                object_process_settings([{"process_overrides": {"fuzzy_skin": invalid}}], fuzzy=True)
        for invalid in ([None, None], [1, None], [None, "external"]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                validate_object_fuzzy(invalid, 2)

    @tag("signed_cura_workbench_controls", "signed_cura_workbench_strength")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_object_fuzzy_preserves_hole_and_neighbour(self):
        from core.slicer_preview import generated_preview
        from scripts.check_cura_brush_preview import _stl
        from scripts.check_cura_fuzzy_modifier import _metric
        from scripts.check_cura_nozzle_variant import MATERIAL, QUALITY, STOCK_VARIANT, STOCK_VARIANT_QUALITY
        from scripts.check_cura_positive_modifier import _box_stl, _walls

        vertices = [(x * radius, y * radius, z)
                    for z in (0, 12) for radius in (17, 8) for x, y in ((-1,-1),(1,-1),(1,1),(-1,1))]
        faces = []
        for j in range(4):
            k = (j + 1) % 4
            for a,b,c,d in ((j,k,k+8,j+8), (k+4,j+4,j+12,k+12),
                            (k,j,j+4,k+4),(j+8,k+8,k+12,j+12)):
                faces += [(a,b,c),(a,c,d)]
        self.raw = _stl([[vertices[index] for index in face] for face in faces])
        left = self.item(self.make_asset(self.owner, "texture-ring.stl"), -39)
        self.raw = _box_stl((0, 0, 6), (18, 18, 12))
        right = self.item(self.make_asset(self.owner, "smooth-companion.stl"), 40)
        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL,
                      variant_path=STOCK_VARIANT, variant_quality_path=STOCK_VARIANT_QUALITY)
        with native_transport(recipe) as (receipt, plate, _):
            cx, cy = plate.width / 2, plate.depth / 2
            results = []
            for enabled in (False, True):
                rows = [dict(left, process_overrides={"fuzzy_skin": "external" if enabled else "disabled_fuzzy"}), right]
                job_id = self.create_and_start(cura_selection=recipe, source_receipt=receipt, plate_objects=rows)
                completed = process_queued_job(job_id)
                self.assertEqual(completed["status"], "completed", completed)
                stored = self.assert_library_roundtrip(job_id)
                self.assertEqual(stored.metadata["cura_object_fuzzy"], [enabled, None])
                with stored.file.storage.open(stored.file.name, "rb") as source:
                    preview = generated_preview(source.read().decode())
                self.assertTrue(preview["complete"])
                self.assertFalse(preview["sampled"])
                results.append(preview["segments"])
            smooth, textured = results
            target_x = cx - 39
            witnesses = [(target_x - 17, "left"), (target_x + 17, "right")]
            rough = {}
            for x, name in witnesses:
                extract = lambda rows: _metric(
                    [r for r in rows if r[5] == "WALL-OUTER" and 3 <= r[4] <= 9], x, cy, (-5, -2, 0, 2, 5))
                baseline, changed = extract(smooth), extract(textured)
                self.assertGreater(len(baseline), 100)
                self.assertAlmostEqual(max(baseline), min(baseline), delta=.015)
                rough[name] = sum(.07 <= abs(v - baseline[0]) <= .32 for v in changed)
                self.assertGreater(rough[name], 30)
            inner = lambda rows: [r for r in _walls(rows) if all(abs(x-target_x) < 12 and abs(y-cy) < 12
                                                                       for x,y in r[2:])]
            neighbour = lambda rows: [r for r in _walls(rows) if min(r[2][0], r[3][0]) > cx]
            self.assertGreater(len(inner(smooth)), 100)
            self.assertGreater(len(neighbour(smooth)), 100)
            # Cura may split the straight hole wall at a slightly different
            # seam point (a few microns) after planning a textured exterior.
            # Compare the actual face crossings in every layer on both axes.
            hole = {}
            for axis in (0, 1):
                for side in (-1, 1):
                    x, y = (target_x, cy) if axis == 0 else (cy, target_x)
                    def samples(rows):
                        paths = [r for r in rows if r[5] == "WALL-OUTER" and 3 <= r[4] <= 9]
                        if axis:
                            paths = [(b, a, d, c, *rest) for a,b,c,d,*rest in paths]
                        return sorted(_metric(paths, x + 8 * side, y, (-5, -2, 0, 2, 5)))
                    baseline, changed = samples(smooth), samples(textured)
                    self.assertGreater(len(baseline), 100)
                    self.assertEqual(len(baseline), len(changed))
                    delta = max(abs(a - b) for a,b in zip(baseline, changed, strict=True))
                    self.assertLessEqual(delta, .015)
                    hole[axis, side] = (len(changed), round(delta, 4))
            self.assertEqual(neighbour(smooth), neighbour(textured))
            print("Native fuzzy exterior crossings:", rough, "hole crossing counts and max deltas", hole,
                  "unchanged companion walls", len(neighbour(smooth)), flush=True)
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    def test_cura_support_toggle_is_not_confused_with_inherit(self):
        from core.slicer_cura_preview_contract import object_process_settings, validate_object_support

        rows = [{"process_overrides": {"enable_support": "0"}}, {},
                {"process_overrides": {"enable_support": "1"}}]
        self.assertEqual(object_process_settings(rows[:2], support=True), {"object_support": [False, None]})
        self.assertEqual(object_process_settings(rows[1:], support=True), {"object_support": [None, True]})
        for invalid in (True, 1, None, [], {}, "yes"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                object_process_settings([{"process_overrides": {"enable_support": invalid}}], support=True)
        with self.assertRaises(ValueError):
            object_process_settings(rows[:2])
        for invalid in ([None, None], [None, "1"], [None, 1], [False]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                validate_object_support(invalid, 2)

    @tag("signed_cura_workbench_controls", "signed_cura_workbench_motion")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_object_support_obeys_local_on_off_and_global_inherit(self):
        from math import hypot
        from core.slicer_preview import generated_preview
        from scripts.check_cura_brush_preview import _cantilever, _stl
        from scripts.check_cura_nozzle_variant import MATERIAL, QUALITY, STOCK_VARIANT, STOCK_VARIANT_QUALITY
        from scripts.check_cura_positive_modifier import _walls

        self.raw = _stl(_cantilever())
        asset = self.make_asset(self.owner, "object-support-cantilever.stl")
        left, right = self.item(asset, -40), self.item(asset, 40)
        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL,
                      variant_path=STOCK_VARIANT, variant_quality_path=STOCK_VARIANT_QUALITY)
        with native_transport(recipe) as (receipt, plate, _):
            split = plate.width / 2

            def support_lengths(segments):
                lengths = [0.0, 0.0]
                for x0, y0, x1, y1, _, feature, *_ in segments:
                    if feature.startswith("SUPPORT"):
                        self.assertEqual(x0 > split, x1 > split)
                        lengths[x0 > split] += hypot(x1 - x0, y1 - y0)
                return lengths

            fingerprints = {}
            for name, rows, controls, support in (
                ("baseline", [left, right], {}, None),
                ("on", [left, dict(right, process_overrides={"enable_support": "1"})], {}, [None, True]),
                ("off", [dict(left, process_overrides={"enable_support": "0"}), right],
                 {"plate_controls": {"auto_supports": True, "adhesion": "brim"}}, [False, None]),
                ("brim", [dict(left, process_overrides={"wall_loops": 4, "sparse_infill_density": 0}), right],
                 {"plate_controls": {"auto_supports": True, "adhesion": "brim"}}, None),
            ):
                job_id = self.create_and_start(cura_selection=recipe, source_receipt=receipt, plate_objects=rows, **controls)
                self.assertEqual(process_queued_job(job_id)["status"], "completed")
                result = self.assert_library_roundtrip(job_id)
                self.assertEqual(result.metadata.get("cura_object_support"), support)
                self.assertEqual(result.metadata.get("cura_plate_controls"), controls.get("plate_controls"))
                if name == "brim":
                    self.assertEqual(result.metadata["cura_object_walls"], [4, None])
                    self.assertEqual(result.metadata["cura_object_infill"], [0, None])
                if support is not None:
                    self.assertEqual(SliceJob.objects.get(pk=job_id).settings["cura_offline"]["object_support"], support)
                with result.file.storage.open(result.file.name, "rb") as stored:
                    preview = generated_preview(stored.read().decode())
                self.assertTrue(preview["complete"])
                self.assertFalse(preview["sampled"])
                fingerprints[name] = (support_lengths(preview["segments"]), _walls(preview["segments"]))
            self.assertEqual(fingerprints["baseline"][0], [0, 0])
            for name in ("on", "off"):
                support, walls = fingerprints[name]
                self.assertEqual(support[0], 0)
                self.assertGreater(support[1], 100)
                self.assertEqual(walls, fingerprints["baseline"][1])
            brim_support, brim_walls = fingerprints["brim"]
            self.assertGreater(min(brim_support), 100)
            self.assertGreater(sum(a[0] < split and b[0] < split for _, _, a, b in brim_walls),
                               sum(a[0] < split and b[0] < split for _, _, a, b in fingerprints["baseline"][1]))
            self.assertEqual([row for row in brim_walls if row[2][0] > split],
                             [row for row in fingerprints["baseline"][1] if row[2][0] > split])

            # One composition verifies that the support leaf remains local when
            # the same mesh also has native wall and sparse-infill overrides.
            response = self.client.post("/api/printing/slicer/cura-preview/", {
                **recipe, "source_receipt": receipt, "plate_objects": [
                    dict(left, process_overrides={"wall_loops": 4, "enable_support": "1", "sparse_infill_density": 0}),
                    right,
                ],
            }, content_type="application/json")
            self.assertEqual(response.status_code, 200, response.content[:500])
            checked = response.json()["preview"]
            self.assertEqual(checked["cura_object_support"], [True, None])
            self.assertEqual(checked["cura_object_infill"], [0, None])
            self.assertEqual(checked["cura_object_walls"], [4, None])
            measured = support_lengths(checked["segments"])
            self.assertGreater(measured[0], 100)
            self.assertEqual(measured[1], 0)
            print("Signed object supports:", {k: [round(n, 2) for n in v[0]] for k, v in fingerprints.items()},
                  "combined", [round(n, 2) for n in measured],
                  "unchanged walls", len(fingerprints["baseline"][1]), flush=True)
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    @tag("signed_cura_workbench_controls", "signed_cura_workbench_strength")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_whole_object_infill_keeps_other_model_and_wall_geometry(self):
        from core.slicer_preview import generated_preview
        from scripts.check_cura_nozzle_variant import MATERIAL, QUALITY, STOCK_VARIANT, STOCK_VARIANT_QUALITY
        from scripts.check_cura_positive_modifier import _box_stl, _fill, _walls

        self.raw = _box_stl((0, 0, 6), (34, 32, 12))
        model = self.make_asset(self.owner, "whole-object-density.stl")
        left, right = self.item(model, -45), self.item(model, 40)
        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL,
                      variant_path=STOCK_VARIANT, variant_quality_path=STOCK_VARIANT_QUALITY)
        with native_transport(recipe) as (receipt, plate, _):
            cx, cy = plate.width / 2, plate.depth / 2
            families = {}
            for density in (None, 0, 40, 60, 100):
                rows = [left, right if density is None else dict(right, process_overrides={"sparse_infill_density": density})]
                job_id = self.create_and_start(cura_selection=recipe, source_receipt=receipt, plate_objects=rows)
                self.assertEqual(process_queued_job(job_id)["status"], "completed")
                asset = self.assert_library_roundtrip(job_id)
                self.assertEqual(asset.metadata.get("cura_object_infill"), None if density is None else [None, density])
                with asset.file.storage.open(asset.file.name, "rb") as stored:
                    preview = generated_preview(stored.read().decode())
                self.assertTrue(preview["complete"])
                self.assertFalse(preview["sampled"])
                segments = preview["segments"]
                control = _fill(segments, (cx - 55, cy - 10, cx - 35, cy + 10))
                edited = _fill(segments, (cx + 30, cy - 10, cx + 50, cy + 10))
                families[density] = (control, edited, _walls(segments))
            stock_left, stock_right, walls = families[None]
            self.assertGreater(stock_right, 100)
            for control, _edited, checked_walls in families.values():
                self.assertAlmostEqual(control, stock_left, delta=1)
                self.assertEqual(checked_walls, walls)
            self.assertLess(families[0][1], .001)
            self.assertGreater(families[40][1], 1.7 * stock_right)
            self.assertGreater(families[60][1], 1.3 * families[40][1])
            self.assertGreater(families[100][1], 1.4 * families[60][1])
            rows = [left, dict(right, process_overrides={"wall_loops": 4, "sparse_infill_density": 0})]
            response = self.client.post("/api/printing/slicer/cura-preview/", {
                **recipe, "source_receipt": receipt, "plate_objects": rows,
            }, content_type="application/json")
            self.assertEqual(response.status_code, 200, response.content[:500])
            preview = response.json()["preview"]
            self.assertEqual((preview["cura_object_infill"], preview["cura_object_walls"]), ([None, 0], [None, 4]))
            self.assertLess(_fill(preview["segments"], (cx + 30, cy - 10, cx + 50, cy + 10)), .001)
            self.assertGreater(len(_walls(preview["segments"])), len(walls))
            print("Signed whole-object fill lengths:", {k: round(v[1], 2) for k, v in families.items()},
                  "unchanged walls", len(walls), flush=True)
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    def test_cura_object_shell_counts_require_exact_order_and_signed_scope(self):
        from core.slicer_cura_preview_contract import object_process_settings, validate_object_shells

        rows = [{}, {"process_overrides": {"top_shell_layers": 0, "bottom_shell_layers": 2}}]
        self.assertEqual(object_process_settings(rows, shells=True),
                         {"object_shells": [None, {"top_shell_layers": 0, "bottom_shell_layers": 2}]})
        with self.assertRaises(ValueError):
            object_process_settings(rows)
        for bad in ([None], [None, None], [None, {}], [None, {"top_shell_layers": True}],
                    [None, {"bottom_shell_layers": -1}], [None, {"top_shell_layers": 21}],
                    [None, {"top_shell_layers": None}], [None, {"top_layers": 0}]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_object_shells(bad, 2)

    @tag("signed_cura_workbench_controls", "signed_cura_workbench_strength")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_object_shell_layers_change_only_the_selected_model(self):
        from scripts.check_cura_nozzle_plate_controls import exterior_surface_paths, infill_pattern_fixture
        from scripts.check_cura_nozzle_variant import STOCK_VARIANT, STOCK_VARIANT_QUALITY, QUALITY, MATERIAL

        self.raw = infill_pattern_fixture()
        model = self.make_asset(self.owner, "object-shell-test.stl")
        left, right = self.item(model, -44), self.item(model, 44)
        recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL,
                      variant_path=STOCK_VARIANT, variant_quality_path=STOCK_VARIANT_QUALITY)
        controls = {"adhesion": "none", "auto_supports": False,
                    "top_shell_layers": 2, "bottom_shell_layers": 7}
        with native_transport(recipe) as (receipt, plate, _):
            def native(shells=None):
                rows = [left, dict(right, process_overrides=shells)] if shells else [left, right]
                job = self.create_and_start(cura_selection=recipe, source_receipt=receipt,
                                            plate_objects=rows, plate_controls=controls)
                done = process_queued_job(job)
                self.assertEqual(done["status"], "completed", (shells, done))
                output = self.assert_library_roundtrip(job)
                self.assertEqual(output.metadata.get("cura_object_shells"), [None, shells] if shells else None)
                with output.file.storage.open(output.file.name, "rb") as file:
                    skins, walls = exterior_surface_paths(file.read())
                midpoint = plate.width / 2
                return ({z: [p for p in paths if max(p[0][0], p[1][0]) < midpoint]
                         for z, paths in skins.items()},
                        sorted(z for z, paths in skins.items()
                               if any(min(a[0], b[0]) > midpoint for a, b, _ in paths)),
                        walls)

            left_stock, stock, stock_walls = native()
            self.assertEqual(stock, [.2, .4, .6, .8, 1., 1.2, 1.4, 7.8, 8.])
            for edits, expected in (
                ({"top_shell_layers": 0}, stock[:7]),
                ({"bottom_shell_layers": 0}, stock[7:]),
                ({"top_shell_layers": 4, "bottom_shell_layers": 2}, [.2, .4, 7.4, 7.6, 7.8, 8.]),
            ):
                left_skin, edit_z, walls = native(edits)
                # Separate geometric coverage from E-coordinate rounding after retractions.
                self.assertEqual({z for z, p in left_skin.items() if p}, {z for z, p in left_stock.items() if p})
                for z, paths in left_stock.items():
                    if not paths:
                        continue
                    original = sorted(paths)
                    actual = sorted(left_skin[z])
                    self.assertEqual([(a, b) for a, b, _ in actual], [(a, b) for a, b, _ in original])
                    for (_, _, before), (_, _, after) in zip(original, actual, strict=True):
                        self.assertAlmostEqual(before, after, delta=.0002)
                self.assertEqual(edit_z, expected)
                self.assertAlmostEqual(walls[4., b"WALL-OUTER"], stock_walls[4., b"WALL-OUTER"], delta=.03)
            print("Signed whole-object shell Z (unedited):", stock, "paired mid walls:",
                  stock_walls[4., b"WALL-OUTER"], flush=True)
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    @tag("signed_cura_workbench_controls", "signed_cura_workbench_strength")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_whole_object_walls_keep_untouched_model_and_private_library(self):
        from core.slicer_preview import generated_preview
        from scripts.check_cura_nozzle_variant import STOCK_VARIANT, STOCK_VARIANT_QUALITY, QUALITY, MATERIAL
        from scripts.check_cura_positive_modifier import _box_stl, _walls

        self.raw = _box_stl((0, 0, 6), (34, 32, 12))
        left = self.item(self.make_asset(self.owner, "untouched-wall-control.stl"), -45)
        right = self.item(self.make_asset(self.owner, "object-wall-edit.stl"), 40)
        for recipe in (SELECTION, dict(SELECTION, quality=QUALITY, material=MATERIAL,
                                      variant_path=STOCK_VARIANT, variant_quality_path=STOCK_VARIANT_QUALITY)):
            with self.subTest(explicit_nozzle="variant_path" in recipe), native_transport(recipe) as (receipt, plate, _):
                midpoint = plate.width / 2
                if "variant_path" in recipe:
                    response = self.client.post("/api/printing/slicer/cura-preview/", {
                        **recipe, "source_receipt": receipt,
                        "plate_objects": [left, dict(right, process_overrides={"wall_loops": 5})],
                    }, content_type="application/json")
                    self.assertEqual(response.status_code, 200, response.content[:500])
                    self.assertEqual(response.json()["preview"]["cura_object_walls"], [None, 5])
                output = []
                for override in (None, 5):
                    edited = dict(right, process_overrides={"wall_loops": override}) if override else right
                    job_id = self.create_and_start(cura_selection=recipe, source_receipt=receipt,
                                                   plate_objects=[left, edited])
                    self.assertEqual(process_queued_job(job_id)["status"], "completed")
                    asset = self.assert_library_roundtrip(job_id)
                    self.assertEqual(asset.metadata.get("cura_object_walls"), [None, 5] if override else None)
                    with asset.file.storage.open(asset.file.name, "rb") as stored:
                        preview = generated_preview(stored.read().decode())
                    self.assertTrue(preview["complete"])
                    self.assertFalse(preview["sampled"])
                    walls = _walls(preview["segments"])
                    output.append(([row for row in walls if max(row[2][0], row[3][0]) < midpoint],
                                   [row for row in walls if min(row[2][0], row[3][0]) > midpoint]))
                (control, stock), (control_after, edited) = output
                self.assertGreater(len(control), 20)
                self.assertEqual(control, control_after)
                self.assertEqual([row for row in stock if row[1] == "WALL-OUTER"],
                                 [row for row in edited if row[1] == "WALL-OUTER"])
                self.assertGreater(len(edited), len(stock))
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_torus_infill_reopens_with_its_hole_and_model_walls(self):
        from core.slicer_preview import generated_preview
        from scripts.check_cura_negative_preview import _solid_source
        from scripts.check_cura_positive_modifier import CENTER, MACHINES, MATERIAL, QUALITY, _fill, _walls

        self.raw = _solid_source()
        model = dict(self.item(self.make_asset(self.owner, "torus-infill-control.stl"), CENTER[0]), y_mm=CENTER[1])
        recipe = dict(SELECTION, machine=MACHINES[0], quality=QUALITY, material=MATERIAL)
        region = dict(id=str(uuid.uuid4()), kind="modifier", shape="torus", coordinate_space="world",
                      x_mm=CENTER[0] + 8, y_mm=CENTER[1], z_mm=6, width_mm=16, depth_mm=18,
                      height_mm=7, rotation_xyz_deg=[0, 0, 0], scale_xyz_percent=[100] * 3,
                      settings={"sparse_infill_density": 0})
        with native_transport(recipe) as (receipt, plate, _native):
            common = dict(cura_selection=recipe, source_receipt=receipt, plate_objects=[model])
            evidence = []
            for modifiers in ({}, {"plate_volumes": [region]}):
                job = self.create_and_start(**common, **modifiers)
                self.assertEqual(process_queued_job(job)["status"], "completed")
                output = self.assert_library_roundtrip(job)
                if modifiers:
                    self.assertEqual(output.metadata["cura_plate_volumes"][0]["shape"], "torus")
                    self.assertEqual(output.metadata["cura_plate_volumes"][0]["settings"], {"sparse_infill_density": 0})
                with output.file.storage.open(output.file.name, "rb") as native:
                    evidence.append(generated_preview(native.read().decode())["segments"])
            x, y = CENTER[0] + plate.width / 2 + 8, CENTER[1] + plate.depth / 2
        stock, torus = evidence
        hole = (x - .9, y - .9, x + .9, y + .9)
        ring = (x + 4.7, y - 1.3, x + 7.3, y + 1.3)
        self.assertGreater(_fill(stock, hole, (4.8, 7)), 10)
        self.assertAlmostEqual(_fill(stock, hole, (4.8, 7)), _fill(torus, hole, (4.8, 7)), delta=1)
        self.assertGreater(_fill(stock, ring, (5.6, 6.2)), 10)
        self.assertLess(_fill(torus, ring, (5.6, 6.2)), .01)
        self.assertEqual(_walls(stock), _walls(torus))
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_rounded_cutters_and_infill_reopen_in_private_library(self):
        from core.slicer_preview import generated_preview
        from scripts.check_cura_negative_preview import MODEL, _deposition, _solid_source
        from scripts.check_cura_positive_modifier import VOLUME_WITNESS_SELECTIONS
        from scripts.check_cura_rounded_cutters import infill_witness, region, rounded_pairs, rounded_witnesses

        self.raw = _solid_source()
        part = dict(self.item(self.make_asset(self.owner, "curved-cavity.stl"), MODEL[0]), y_mm=MODEL[1])
        for machine in ("creality_ender3", "snapmaker2_A250"):
            quality, material = VOLUME_WITNESS_SELECTIONS[machine]
            recipe = dict(SELECTION, machine=machine, quality=quality, material=material)
            with self.subTest(machine=machine), native_transport(recipe) as (receipt, plate, _output):
                x, y = MODEL[0] + plate.width / 2, MODEL[1] + plate.depth / 2
                for pair in rounded_pairs():
                    volumes = [dict(volume, id=str(uuid.uuid4())) for volume in pair]
                    volumes.append(dict(region(80), id=str(uuid.uuid4())))
                    job = self.create_and_start(plate_objects=[part], cura_selection=recipe,
                                                source_receipt=receipt, plate_volumes=volumes)
                    self.assertEqual(process_queued_job(job)["status"], "completed")
                    asset = self.assert_library_roundtrip(job)
                    self.assertEqual(asset.metadata["cura_plate_volumes"][-1]["settings"], {"sparse_infill_density": 80})
                    self.assertEqual([v["shape"] for v in asset.metadata["cura_plate_volumes"]],
                                     [volume["shape"] for volume in volumes])
                    with asset.file.storage.open(asset.file.name, "rb") as stored:
                        result = generated_preview(stored.read().decode())
                    self.assertTrue(result["complete"] and not result["sampled"])
                    self.assertGreater(infill_witness(result["segments"], x, y), 30)
                    for volume in pair:
                        self.assertLess(_deposition(result["segments"], *rounded_witnesses(x, y)[volume["shape"]]), .01)
                    if pair[1]["shape"] == "torus":
                        self.assertGreater(_deposition(result["segments"], (x + 8, y), 2, 5.0, 6.8), 1)

    def test_new_cutter_shapes_require_explicit_admission_for_infill_and_reject_paint(self):
        from core.slicer_cura_negative import prepare_cura_volumes
        from core.slicer_cura_preview_contract import CURA_NEGATIVE_CUTTER_SHAPES

        model = str(uuid.uuid4())
        sphere = dict(self.volume("negative", 0, 0), shape="sphere")
        infill = self.volume("modifier", 8, 0, settings={"sparse_infill_density": 80})
        old = dict(BED, negative_cutter_limit=2, infill_modifier=True)
        current = dict(old, negative_cutter_shapes=list(CURA_NEGATIVE_CUTTER_SHAPES))
        with self.assertRaisesRegex(ValueError, "shape is not qualified"):
            prepare_cura_volumes([sphere], [model], old)
        for volumes, mode in (([sphere, infill], None), ([sphere], "seam")):
            with self.assertRaisesRegex(ValueError, "shape is not qualified"):
                prepare_cura_volumes(volumes, [model], current, brush_mode=mode)
        mixed = dict(current, rounded_cutters_infill=True)
        rows, wire = prepare_cura_volumes([sphere, infill], [model], mixed)
        self.assertEqual(rows[0]["shape"], "sphere")
        self.assertGreater(len(wire["cutters"][0]), 84 + 50 * 96)
        self.assertEqual(wire["infill"][1], 80)
        with self.assertRaisesRegex(ValueError, "shape is not qualified"):
            prepare_cura_volumes([sphere, infill], [model], mixed, brush_mode="seam")

    def test_rounded_cutter_seam_scope_requires_its_own_admission(self):
        from core.slicer_cura_negative import prepare_cura_volumes
        from core.slicer_cura_preview_contract import CURA_NEGATIVE_CUTTER_SHAPES

        model = str(uuid.uuid4())
        torus = dict(self.volume("negative", 0, 0), shape="torus")
        infill = self.volume("modifier", 8, 0, settings={"sparse_infill_density": 80})
        bed = dict(BED, negative_cutter_limit=2, infill_modifier=True, rounded_cutters_infill=True,
                   negative_cutter_shapes=list(CURA_NEGATIVE_CUTTER_SHAPES), seam_cutters=True)
        with self.assertRaisesRegex(ValueError, "shape is not qualified"):
            prepare_cura_volumes([torus], [model], bed, brush_mode="seam")
        bed["rounded_seam_cutters"] = True
        _, wire = prepare_cura_volumes([torus], [model], bed, brush_mode="seam")
        self.assertGreater(len(wire["cutters"][0]), 84 + 50 * 96)
        with self.assertRaisesRegex(ValueError, "one disjoint negative box"):
            prepare_cura_volumes([torus], [model], dict(bed, manual_support_cutter=True), brush_mode="support")
        for volumes, mode in (([torus], "seam+support"), ([torus, infill], "seam")):
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, "shape is not qualified"):
                prepare_cura_volumes(volumes, [model], bed, brush_mode=mode)
        bed["rounded_seam_cutters_infill"] = True
        _, wire = prepare_cura_volumes([torus, infill], [model], bed, brush_mode="seam")
        self.assertGreater(len(wire["cutters"][0]), 84 + 50 * 96)
        self.assertEqual(wire["infill"][1], 80)
        with self.assertRaisesRegex(ValueError, "shape is not qualified"):
            prepare_cura_volumes([torus, infill], [model], bed, brush_mode="seam+support")

    def painted_fixture(self, owner, *, seam_left=True, blocked=False):
        from core.slicer_paint_assets import store_paint
        from scripts.check_cura_brush_preview import POSITION, _brush, _cantilever, _stl

        triangles = _cantilever()
        self.raw = _stl(triangles)
        asset = self.make_asset(owner, "brush-cantilever.stl")
        model = {**self.item(asset, POSITION["x_mm"]), **POSITION}
        seam = {0: (18, 19), 1: (0, 1, 2, 3, 4, 5, 6, 7, 10, 11, 14, 15)}
        if not seam_left:
            seam = {slot ^ 1: faces for slot, faces in seam.items()}
        mask = store_paint(owner, asset.pk, {
            "seam_paint": _brush(triangles, seam),
            "support_paint": _brush(triangles, {1 if blocked else 0: (12, 13)}),
        })
        return dict(model, paint_asset_id=str(mask.pk))

    @patch("core.slicer_cura_preview_api._approved_plate", return_value=(
        RECEIPT, dict(BED, brush_modes=["seam", "support"])))
    @patch("core.slicer_cura_preview_api._preview_on_worker")
    def test_brush_settings_and_owner_mask_are_bound_before_execution(self, worker, plate):
        model = self.painted_fixture(self.owner)
        foreign = self.painted_fixture(self.other)
        intent = {"mode": "seam+support", "auto_supports": False}
        for request in (
            {"plate_objects": [foreign]},
            {"plate_objects": [dict(model, paint_asset_id=foreign["paint_asset_id"])]},
            {"plate_objects": [{key: val for key, val in model.items() if key != "paint_asset_id"}]},
            {"brush": {"mode": "seam", "auto_supports": True}},
            {"brush": {"mode": "colour", "auto_supports": False}},
            {"plate_volumes": [self.volume("negative", 0, 0)]},
        ):
            with self.subTest(request=request):
                result = self.client.post(JOBS, self.payload(**{
                    "plate_objects": [model], "brush": intent, **request,
                }), content_type="application/json")
                self.assertEqual(result.status_code, 400, result.content)
        self.assertFalse(SliceJob.objects.exists())
        job_id = self.create_and_start(plate_objects=[model], brush=intent)
        row = SliceJob.objects.get(pk=job_id)
        self.assertEqual(row.settings["plate_objects"][0]["paint_asset_id"], model["paint_asset_id"])
        self.assertNotIn("seam_paint", row.settings["plate_objects"][0])
        row.settings["cura_offline"]["brush"]["auto_supports"] = True
        row.save(update_fields=["settings"])
        self.assertEqual(process_queued_job(job_id)["status"], "failed")
        row.refresh_from_db()
        self.assertIsNone(row.output_asset_id)
        worker.assert_not_called()

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_combined_brush_job_and_library_reopen(self):
        from scripts.check_cura_brush_preview import MACHINES

        self._assert_signed_combined_brush_library(MACHINES)

    @tag("signed_cura_cross_brand_paint")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_cross_brand_brush_job_and_library_reopen(self):
        from scripts.check_cura_brush_preview import CROSS_BRUSH_MACHINES

        self._assert_signed_combined_brush_library(CROSS_BRUSH_MACHINES)

    def _assert_signed_combined_brush_library(self, machines):
        from core.slicer_preview import generated_preview
        from scripts.check_cura_brush_preview import BRUSH_LAYER_HEIGHT_MM, POSITION
        from scripts.check_cura_positive_modifier import VOLUME_WITNESS_SELECTIONS

        for machine in machines:
            quality, material = VOLUME_WITNESS_SELECTIONS[machine]
            recipe = dict(SELECTION, machine=machine, quality=quality, material=material)
            with self.subTest(machine=machine), native_transport(recipe) as (receipt, plate, _output):
                counts = {}
                support_paths = {}
                for label, left, blocker in (("left", True, False), ("right", False, False),
                                               ("blocked", True, True)):
                    intent = {"mode": "seam+support", "auto_supports": blocker}
                    job_id = self.create_and_start(
                        plate_objects=[self.painted_fixture(self.owner, seam_left=left, blocked=blocker)],
                        brush=intent, cura_selection=recipe,
                    )
                    self.assertEqual(process_queued_job(job_id)["status"], "completed")
                    asset = self.assert_library_roundtrip(job_id)
                    self.assertEqual(asset.metadata["cura_source_receipt"], receipt)
                    self.assertEqual(asset.metadata["cura_brush_recipe"], intent)
                    self.assertIs(asset.metadata["printer_submission_verified"], False)
                    with asset.file.storage.open(asset.file.name, "rb") as saved:
                        preview = generated_preview(saved.read().decode())
                    self.assertTrue(preview["complete"])
                    self.assertFalse(preview["sampled"])
                    starts = {}
                    support_paths[label] = []
                    for segment in preview["segments"]:
                        if segment[5] == "WALL-OUTER":
                            starts.setdefault(segment[4], segment[0])
                        elif segment[5] == "SUPPORT":
                            support_paths[label].append(tuple(segment))
                    self.assertGreater(len(starts), int(10.3 / BRUSH_LAYER_HEIGHT_MM[machine]))
                    threshold = plate.width / 2 + POSITION["x_mm"] - 8
                    counts[label] = sum(x < threshold for x in starts.values()) / len(starts)
                self.assertGreater(counts["left"], 0.85)
                self.assertLess(counts["right"], 0.15)
                self.assertGreater(counts["blocked"], 0.85)
                self.assertGreater(len(support_paths["left"]), 100)
                self.assertEqual(sorted(support_paths["left"]), sorted(support_paths["right"]))
                self.assertEqual(support_paths["blocked"], [])
                print(f"Signed Cura paint {machine}: {counts}; support moves "
                      f"{len(support_paths['left'])} left / {len(support_paths['right'])} right / 0 blocked")

    @patch("core.slicer_cura_preview_api._approved_plate")
    @patch("core.slicer_cura_preview_api._preview_on_worker")
    def test_combined_brush_infill_requires_joint_capability_at_preview_admission_and_dispatch(self, worker, plate):
        model = self.painted_fixture(self.owner, blocked=True)
        intent = {"mode": "seam+support", "auto_supports": True}
        from scripts.check_cura_brush_preview import POSITION

        volume = dict(self.volume("modifier", POSITION["x_mm"] - 7, POSITION["y_mm"],
                                  width=5, depth=7, height=7, settings={"sparse_infill_density": 80}), z_mm=5)
        bed = dict(BED, brush_modes=["seam", "support"], infill_modifier=True,
                   seam_infill=True, support_infill=True)
        plate.return_value = RECEIPT, bed
        args = {"plate_objects": [model], "brush": intent}
        preview_url = "/api/printing/slicer/cura-preview/"
        preview_args = {**SELECTION, **args, "infill_volume": volume}
        response = self.client.post(preview_url, preview_args, content_type="application/json")
        self.assertEqual(response.status_code, 422, response.content)
        response = self.client.post(JOBS, self.payload(**args, plate_volumes=[volume]),
                                    content_type="application/json")
        self.assertEqual(response.status_code, 400, response.content)
        self.assertFalse(SliceJob.objects.exists())
        worker.assert_not_called()
        plate.return_value = RECEIPT, dict(bed, seam_support_infill=True)
        job_id = self.create_and_start(**args, plate_volumes=[volume])
        plate.return_value = RECEIPT, bed
        self.assertEqual(process_queued_job(job_id)["status"], "failed")
        self.assertIsNone(SliceJob.objects.get(pk=job_id).output_asset_id)
        worker.assert_not_called()
        plate.return_value = RECEIPT, dict(bed, seam_support_infill=True)
        worker.return_value = {"segment_count": 1, "cura_brush_modes": ["seam", "support"]}
        response = self.client.post(preview_url, preview_args, content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(worker.call_args.kwargs["brush"][2:], ("seam+support", True))
        self.assertEqual(worker.call_args.kwargs["infill"][1], 80)
        self.assertNotIn("gcode", response.json())

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_combined_brushes_and_infill_reopen_in_private_library(self):
        from scripts.check_cura_brush_preview import MACHINES

        self._assert_signed_combined_brush_infill(MACHINES)

    @tag("signed_cura_kobra_brush_infill")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_kobra_combined_brushes_and_infill(self):
        self._assert_signed_combined_brush_infill(("anycubic_kobra",))

    @tag("signed_cura_extended_brush_infill")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_a250_brush_infill_modes(self):
        self._assert_signed_brush_infill_modes("snapmaker2_A250")

    @tag("signed_cura_extended_brush_infill")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_k1_max_brush_infill_modes(self):
        self._assert_signed_brush_infill_modes("creality_k1max")

    def _assert_signed_brush_infill_modes(self, machine):
        for mode, check in (("seam", self._assert_signed_seam_infill),
                            ("support", self._assert_signed_support_infill),
                            ("seam+support", self._assert_signed_combined_brush_infill)):
            with self.subTest(machine=machine, mode=mode):
                check((machine,))

    def _assert_signed_combined_brush_infill(self, machines):
        from core.slicer_preview import generated_preview
        from scripts.check_cura_brush_preview import BRUSH_LAYER_HEIGHT_MM, POSITION
        from scripts.check_cura_positive_modifier import VOLUME_WITNESS_SELECTIONS, _inside_length

        for machine in machines:
            quality, material = VOLUME_WITNESS_SELECTIONS[machine]
            recipe = dict(SELECTION, machine=machine, quality=quality, material=material)
            with self.subTest(machine=machine), native_transport(recipe) as (receipt, plate, _):
                layer_height = BRUSH_LAYER_HEIGHT_MM[machine]
                if machine not in ("creality_ender3", "creality_ender3v2neo"):
                    self.assertTrue(plate.seam_infill_qualified)
                    self.assertTrue(plate.support_infill_qualified)
                    self.assertTrue(plate.seam_support_infill_qualified)
                    self.assertFalse(plate.seam_cutters_qualified)
                    self.assertFalse(plate.seam_cutters_infill_qualified)
                    self.assertFalse(plate.rounded_seam_cutters_infill_qualified)
                    self.assertFalse(plate.two_model_brush_qualified)
                    self.assertEqual(plate.multi_model_brush_limit, 0)
                cx, cy = plate.width / 2 + POSITION["x_mm"], plate.depth / 2 + POSITION["y_mm"]
                witnesses = ((cx - 8, cy - 2.3, cx - 6, cy + 2.3),
                             (cx - 8, cy + 5, cx - 6, cy + 8))
                models = {(left, blocked): self.painted_fixture(self.owner, seam_left=left, blocked=blocked)
                          for left, blocked in ((True, False), (False, False), (True, True))}
                baseline = {}
                for left, blocked, density in ((True, False, None), (True, False, 0), (False, False, 80),
                                               (True, True, None), (True, True, 80)):
                    with self.subTest(left=left, blocked=blocked, density=density):
                        intent = {"mode": "seam+support", "auto_supports": blocked}
                        options = {}
                        if density is not None:
                            options["plate_volumes"] = [dict(self.volume(
                                "modifier", POSITION["x_mm"] - 7, POSITION["y_mm"],
                                width=5, depth=7, height=7, settings={"sparse_infill_density": density},
                            ), z_mm=5, shape=("cylinder" if machine == "creality_ender3" and density == 0 else "box"))]
                        job_id = self.create_and_start(plate_objects=[models[(left, blocked)]], brush=intent,
                                                       cura_selection=recipe, **options)
                        self.assertEqual(process_queued_job(job_id)["status"], "completed")
                        output = self.assert_library_roundtrip(job_id)
                        self.assertEqual(output.metadata["cura_source_receipt"], receipt)
                        self.assertEqual(output.metadata["cura_brush_recipe"], intent)
                        self.assertIs(output.metadata["printer_submission_verified"], False)
                        if density is not None:
                            self.assertEqual(output.metadata["cura_plate_volumes"][0]["settings"]["sparse_infill_density"],
                                             density)
                        with output.file.storage.open(output.file.name, "rb") as saved:
                            preview = generated_preview(saved.read().decode())
                        self.assertTrue(preview["complete"])
                        self.assertFalse(preview["sampled"])
                        starts, supports = {}, []
                        for row in preview["segments"]:
                            if row[5] == "WALL-OUTER":
                                starts.setdefault(row[4], row[0])
                            elif row[5].startswith("SUPPORT"):
                                supports.append(tuple(row))
                        self.assertGreater(len(starts), int(10.3 / layer_height))
                        correct = sum((x < cx - 8) == left for x in starts.values())
                        self.assertGreater(correct, .85 * len(starts))
                        shells = [preview["feature_counts"][key] for key in ("WALL-OUTER", "WALL-INNER", "SKIN")]
                        infill = [sum(_inside_length(row, bounds) for row in preview["segments"]
                                      if row[5] == "FILL" and 2.2 <= row[4] <= 7.8) for bounds in witnesses]
                        if density is None:
                            baseline[blocked] = (sorted(supports), shells, infill)
                            self.assertGreater(infill[0], 100)
                            if blocked:
                                self.assertEqual(supports, [])
                            else:
                                self.assertGreater(len(supports), int(120 / layer_height))
                        else:
                            expected_supports, expected_shells, previous_infill = baseline[blocked]
                            self.assertEqual(sorted(supports), expected_supports)
                            self.assertEqual(shells, expected_shells)
                            self.assertAlmostEqual(infill[1], previous_infill[1], delta=.1)
                            if density == 0:
                                self.assertLess(infill[0], .01)
                            else:
                                self.assertGreater(infill[0], previous_infill[0] * 1.5)
                        print(f"Signed Cura seam+support+infill {machine}, {density=}, {blocked=}: "
                              f"{correct}/{len(starts)} seam starts, {len(supports)} support moves, "
                              f"infill witnesses {[round(value, 2) for value in infill]}")

    def seam_cube(self, owner, *, left=True):
        from core.slicer_paint_assets import store_paint
        from scripts.check_cura_brush_preview import POSITION, _brush, _cube, _stl

        triangles = _cube()
        self.raw = _stl(triangles)
        asset = self.make_asset(owner, "seam-infill-cube.stl")
        seam = {0: (4, 5, 10, 11), 1: (6, 7, 8, 9)}
        if not left:
            seam = {slot ^ 1: faces for slot, faces in seam.items()}
        mask = store_paint(owner, asset.pk, {"seam_paint": _brush(triangles, seam)})
        return {**self.item(asset, POSITION["x_mm"]), **POSITION, "paint_asset_id": str(mask.pk)}

    def seam_infill_volume(self, density):
        from scripts.check_cura_brush_preview import POSITION

        volume = self.volume(
            "modifier", POSITION["x_mm"] + 3.8, POSITION["y_mm"], width=8, depth=14, height=7,
            settings={"sparse_infill_density": density},
        )
        return dict(volume, z_mm=5)

    def two_seam_models(self, sides):
        from core.slicer_paint_assets import store_paint
        from scripts.check_cura_brush_preview import POSITION, _brush, _cube, _stl

        triangles = _cube()
        self.raw = _stl(triangles)
        asset = self.make_asset(self.owner, "same-cube-two-instances.stl")
        masks = [{0: (4, 5, 10, 11), 1: (6, 7, 8, 9)},
                 {0: (6, 7, 8, 9), 1: (4, 5, 10, 11)}]
        models = []
        for x, side in zip((-38, 38), sides, strict=True):
            paint = store_paint(self.owner, asset.pk, {"seam_paint": _brush(triangles, masks[side])})
            models.append({**POSITION, **self.item(asset, x), "y_mm": POSITION["y_mm"],
                           "paint_asset_id": str(paint.pk)})
        return models

    @patch("core.slicer_cura_preview_api._approved_plate")
    @patch("core.tasks.execute_slice_job_task.apply_async")
    def test_two_model_brush_rejects_unqualified_ambiguous_or_unowned_inputs(self, dispatch, approved):
        rows = self.two_seam_models((0, 1))
        intent = {"mode": "seam", "auto_supports": False}
        bed = dict(BED, brush_modes=["seam", "support"])
        approved.return_value = (RECEIPT, bed)
        result = self.client.post(JOBS, self.payload(plate_objects=rows, brush=intent),
                                  content_type="application/json")
        self.assertEqual(result.status_code, 400, result.content)
        approved.return_value = (RECEIPT, dict(bed, two_model_brush=True))
        for changes in (
            {"plate_objects": [rows[0], dict(rows[1], instance_id=rows[0]["instance_id"])]},
            {"plate_objects": [rows[0], dict(rows[1], asset_id=str(self.other_asset.pk))]},
            {"brush": dict(intent, auto_supports=True)},
            {"brush": dict(intent, mode="support")},
            {"plate_volumes": [self.seam_infill_volume(80)]},
        ):
            response = self.client.post(JOBS, self.payload(**({"plate_objects": rows, "brush": intent} | changes)),
                                        content_type="application/json")
            self.assertEqual(response.status_code, 400, response.content)
        self.assertFalse(SliceJob.objects.exists())
        dispatch.assert_not_called()

    @tag("signed_cura_large_paint_plates")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_two_seam_models_keep_independent_masks_in_preview_and_library(self):
        from collections import Counter
        from scripts.check_cura_brush_preview import MACHINES, POSITION, _seam_starts

        intent = {"mode": "seam", "auto_supports": False}
        fixtures = [self.two_seam_models((0, 1)), self.two_seam_models((1, 0))]
        # Compare model-local samples on disjoint windows. Merely having
        # wall deposition on each mesh does not verify seam direction.
        for machine in MACHINES:
            selection = dict(SELECTION, machine=machine)
            with self.subTest(machine=machine), native_transport(selection) as (receipt, plate, native):
                for index, rows in enumerate(fixtures):
                    plain = self.client.post("/api/printing/slicer/cura-preview/", {
                        **selection, "plate_objects": rows, "brush": intent,
                    }, content_type="application/json")
                    self.assertEqual(plain.status_code, 200, plain.content[:900])
                    preview = plain.json()["preview"]
                    self.assertEqual(preview["cura_brush_modes"], ["seam"])
                    self.assertTrue(all(value > 100 for value in preview["cura_painted_model_wall_moves"]))
                    self.assertTrue(preview["complete"])
                    self.assertFalse(preview["sampled"])
                    report = []
                    for x, direction in zip((-38, 38), ("left", "right") if not index else ("right", "left")):
                        centre = (plate.width / 2 + x, plate.depth / 2 + POSITION["y_mm"])
                        segments = [row for row in preview["segments"]
                                    if all(abs(row[i] - centre[0]) < 11 for i in (0, 2))
                                    and all(abs(row[i] - centre[1]) < 11 for i in (1, 3))]
                        counts = _seam_starts({"segments": segments}, centre)
                        self.assertGreater(counts[direction], .85 * counts.total())
                        report.append(Counter(counts))
                    job_id = self.create_and_start(plate_objects=rows, brush=intent,
                                                   cura_selection=selection, source_receipt=receipt)
                    self.assertEqual(process_queued_job(job_id)["status"], "completed")
                    asset = self.assert_library_roundtrip(job_id)
                    self.assertEqual(asset.metadata["cura_brush_recipe"], intent)
                    self.assertEqual(asset.metadata["cura_source_receipt"], receipt)
                    self.assertEqual(native[-1], native[-2])
                    print(f"Signed {machine} two-model Cura seam witnesses: {[dict(row) for row in report]}")

    @tag("signed_cura_large_paint_plates")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_two_support_or_mixed_models_keep_local_effects_in_private_library(self):
        from core.slicer_paint_assets import store_paint
        from core.slicer_preview import generated_preview
        from scripts.check_cura_brush_preview import MACHINES, POSITION, _brush, _cantilever, _seam_starts, _stl

        triangles = _cantilever()
        self.raw = _stl(triangles)
        source = self.make_asset(self.owner, "two-cantilevers.stl")
        masks = [store_paint(self.owner, source.pk, {
            "support_paint": _brush(triangles, {slot: (12, 13)}),
        }) for slot in (0, 1)]

        def part(x, slot):
            return dict(self.item(source, x), y_mm=POSITION["y_mm"], paint_asset_id=str(masks[slot].pk))

        left, right = -38, 38
        seams_left, seams_right = self.two_seam_models((0, 1)), self.two_seam_models((1, 0))
        cases = (
            ("support", False, [part(left, 0), part(right, 1)], (True, False), None),
            ("support", True, [part(left, 1), part(right, 0)], (False, True), None),
            ("support", True, [part(left, 1), part(right, 1)], (False, False), None),
            ("seam+support", False, [seams_left[0], part(right, 0)], (False, True), "left"),
            ("seam+support", True, [seams_right[0], part(right, 1)], (False, False), "right"),
        )
        for machine in MACHINES:
            selection = dict(SELECTION, machine=machine)
            with self.subTest(machine=machine), native_transport(selection) as (receipt, plate, native):
                counts_by_geometry = {}
                for mode, automatic, rows, supports, direction in cases:
                    intent = {"mode": mode, "auto_supports": automatic}
                    job_id = self.create_and_start(plate_objects=rows, brush=intent,
                                                   cura_selection=selection, source_receipt=receipt)
                    self.assertEqual(process_queued_job(job_id)["status"], "completed")
                    asset = self.assert_library_roundtrip(job_id)
                    self.assertEqual(asset.metadata["cura_brush_recipe"], intent)
                    self.assertEqual(asset.metadata["cura_source_receipt"], receipt)
                    preview = generated_preview(native[-1].decode())
                    self.assertTrue(preview["complete"])
                    self.assertFalse(preview["sampled"])
                    observed = []
                    for dx, expected in zip((left, right), supports, strict=True):
                        cx, cy = plate.width / 2 + dx, plate.depth / 2 + POSITION["y_mm"]
                        segments = [row for row in preview["segments"]
                                    if all(abs(row[i] - cx) < 16 for i in (0, 2))
                                    and all(abs(row[i] - cy) < 16 for i in (1, 3))]
                        support = sum(row[5] == "SUPPORT" for row in segments)
                        if expected:
                            self.assertGreater(support, 100)
                        else:
                            self.assertEqual(support, 0)
                        observed.append(support)
                        if dx == left and direction:
                            starts = _seam_starts({"segments": segments}, (cx, cy))
                            self.assertGreater(starts[direction], .85 * starts.total())
                    counts = [preview["feature_counts"][key] for key in ("WALL-OUTER", "WALL-INNER", "SKIN")]
                    self.assertEqual(counts, counts_by_geometry.setdefault(mode, counts))
                    print(f"Signed {machine} two-model {mode}, automatic={automatic}: supports {observed}")

    @patch("core.slicer_cura_preview_api._approved_plate", return_value=(
        RECEIPT, dict(BED, brush_modes=["seam", "support"], two_model_brush=True, multi_model_brush_limit=12)))
    def test_legacy_two_model_brush_draft_keeps_ordered_digest(self, approved):
        from core.slicer_cura_jobs import _brush_digest, validate_cura_job
        from core.slicer_cura_preview_api import _prepared_brush

        rows = self.two_seam_models((0, 1))
        intent = {"mode": "seam", "auto_supports": False}
        created = self.client.post(JOBS, self.payload(plate_objects=rows, brush=intent),
                                   content_type="application/json")
        self.assertEqual(created.status_code, 201, created.content)
        job = SliceJob.objects.get(pk=created.json()["job"]["id"])
        saved = job.settings["cura_offline"]
        saved["scope"] = "cura-offline-two-model-brush-job-v1"
        _, legacy_pair = _prepared_brush(self.owner, rows,
            dict(BED, brush_modes=["seam", "support"], two_model_brush=True), intent)
        self.assertEqual(saved["brush_sha256"], _brush_digest(legacy_pair))
        self.assertEqual(validate_cura_job(job)[1]["scope"], saved["scope"])

    @tag("signed_cura_large_paint_plates")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_three_and_twelve_model_plates_keep_combined_and_plain_models_separate(self):
        from core.slicer_paint_assets import store_paint
        from scripts.check_cura_brush_preview import (
            MACHINES, _brush, _cantilever, _cube, _seam_starts, _stl,
        )

        cube, overhang = _cube(), _cantilever()
        self.raw = _stl(cube)
        cube_asset = self.make_asset(self.owner, "plate-cube.stl")
        self.raw = _stl(overhang)
        overhang_asset = self.make_asset(self.owner, "plate-overhang.stl")
        left = {0: (4, 5, 10, 11), 1: (6, 7, 8, 9)}
        right = {slot ^ 1: faces for slot, faces in left.items()}
        overhang_left = {0: (18, 19), 1: (0, 1, 2, 3, 4, 5, 6, 7, 10, 11, 14, 15)}
        # The first mesh can be plain; masks follow each later instance
        # including after a null entry and repeated use of the same STL.
        cases = {
            "plain": (cube_asset, {}, None, False),
            "left": (cube_asset, {"seam_paint": _brush(cube, left)}, "left", False),
            "right": (cube_asset, {"seam_paint": _brush(cube, right)}, "right", False),
            "combined": (overhang_asset, {
                "seam_paint": _brush(overhang, overhang_left),
                "support_paint": _brush(overhang, {0: (12, 13)}),
            }, "overhang-left", True),
            "blocker": (overhang_asset, {"support_paint": _brush(overhang, {1: (12, 13)})}, None, False),
        }
        masks = {label: str(store_paint(self.owner, source.pk, paint).pk)
                 for label, (source, paint, _, _) in cases.items() if paint}
        layout = [(x, y) for y in (-60, 0, 60) for x in (-78, -26, 26, 78)]
        for machine in MACHINES:
            selection = dict(SELECTION, machine=machine)
            with self.subTest(machine=machine), native_transport(selection) as (receipt, plate, native):
                for labels, automatic in (
                    (("plain", "combined", "right"), False),
                    (("plain", "left", "combined", "blocker", "right", "plain",
                      "blocker", "left", "plain", "combined", "right", "blocker"), True),
                ):
                    intent = {"mode": "seam+support", "auto_supports": automatic}
                    models = []
                    for label, (x, y) in zip(labels, layout):
                        source = cases[label][0]
                        model = dict(self.item(source, x), y_mm=y)
                        if label in masks:
                            model["paint_asset_id"] = masks[label]
                        models.append(model)
                    result = self.client.post("/api/printing/slicer/cura-preview/", {
                        **selection, "plate_objects": models, "brush": intent,
                    }, content_type="application/json")
                    self.assertEqual(result.status_code, 200, result.content[:500])
                    preview = result.json()["preview"]
                    self.assertTrue(preview["complete"])
                    self.assertFalse(preview["sampled"])
                    self.assertEqual(preview["cura_brush_modes"], ["seam", "support"])
                    self.assertEqual(len(preview["cura_painted_model_wall_moves"]), len(models))
                    for label, (x, y) in zip(labels, layout):
                        _, _, direction, supported = cases[label]
                        cx, cy = plate.width / 2 + x, plate.depth / 2 + y
                        segments = [row for row in preview["segments"]
                                    if all(abs(row[i] - cx) < 16 for i in (0, 2))
                                    and all(abs(row[i] - cy) < 16 for i in (1, 3))]
                        supports = sum(row[5] == "SUPPORT" for row in segments)
                        if supported:
                            self.assertGreater(supports, 100)
                        else:
                            self.assertEqual(supports, 0)
                        if direction == "overhang-left":
                            starts = {}
                            for row in segments:
                                if row[5] == "WALL-OUTER":
                                    starts.setdefault(row[4], row[0])
                            self.assertGreater(len(starts), 85)
                            self.assertGreater(sum(x < cx - 8 for x in starts.values()), .85 * len(starts))
                        elif direction:
                            starts = _seam_starts({"segments": segments}, (cx, cy))
                            self.assertGreater(starts[direction], .85 * starts.total())
                    queued = self.create_and_start(plate_objects=models, brush=intent,
                                                   source_receipt=receipt, cura_selection=selection)
                    self.assertEqual(process_queued_job(queued)["status"], "completed")
                    output = self.assert_library_roundtrip(queued)
                    self.assertEqual(output.metadata["cura_brush_recipe"], intent)
                    self.assertEqual(output.metadata["cura_source_receipt"], receipt)
                    self.assertEqual(native[-2], native[-1])
                    print(f"Signed {machine}: {len(models)} mixed and plain models, automatic={automatic}, "
                          "local native seam/support and private Library passed.")

    @patch("core.slicer_cura_preview_api._approved_plate", return_value=(
        RECEIPT, dict(BED, brush_modes=["seam", "support"], infill_modifier=True,
                      seam_infill=True, negative_cutter_limit=2)))
    @patch("core.slicer_cura_preview_api._preview_on_worker")
    def test_seam_and_infill_are_bound_and_other_mixes_stay_closed(self, worker, plate):
        model = self.seam_cube(self.owner)
        intent = {"mode": "seam", "auto_supports": False}
        volume = self.seam_infill_volume(80)
        for changes in (
            {"plate_volumes": [self.volume("negative", model["x_mm"], model["y_mm"])]},
            {"plate_volumes": [volume, self.volume("negative", model["x_mm"], model["y_mm"])]},
            {"brush": {"mode": "support", "auto_supports": False}},
            {"brush": {"mode": "seam+support", "auto_supports": False}},
            {"brush": {"mode": "seam", "auto_supports": True}},
        ):
            with self.subTest(changes=changes):
                args = {"plate_objects": [model], "brush": intent, "plate_volumes": [volume], **changes}
                response = self.client.post(JOBS, self.payload(**args), content_type="application/json")
                self.assertEqual(response.status_code, 400, response.content)
        self.assertFalse(SliceJob.objects.exists())
        for change in ("volume", "brush_digest", "capability"):
            job_id = self.create_and_start(plate_objects=[model], brush=intent, plate_volumes=[volume])
            job = SliceJob.objects.get(pk=job_id)
            if change == "volume":
                job.settings["plate_volumes"][0]["settings"]["sparse_infill_density"] = 50
            if change == "brush_digest":
                job.settings["cura_offline"]["brush_sha256"] = "0" * 64
            job.save(update_fields=["settings"])
            original = plate.return_value
            if change == "capability":
                plate.return_value = (original[0], {k: v for k, v in original[1].items() if k != "seam_infill"})
            self.assertEqual(process_queued_job(job_id)["status"], "failed")
            plate.return_value = original
            job.refresh_from_db()
            self.assertIsNone(job.output_asset_id)
        worker.assert_not_called()

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_seam_and_infill_job_and_library_reopen(self):
        from scripts.check_cura_brush_preview import MACHINES

        self._assert_signed_seam_infill(MACHINES)

    @tag("signed_cura_kobra_brush_infill")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_kobra_seam_and_infill(self):
        self._assert_signed_seam_infill(("anycubic_kobra",))

    def _assert_signed_seam_infill(self, machines):
        from core.slicer_preview import generated_preview
        from scripts.check_cura_brush_preview import BRUSH_LAYER_HEIGHT_MM, POSITION, _seam_starts
        from scripts.check_cura_positive_modifier import VOLUME_WITNESS_SELECTIONS, _inside_length

        intent = {"mode": "seam", "auto_supports": False}
        for machine in machines:
            quality, material = VOLUME_WITNESS_SELECTIONS[machine]
            recipe = dict(SELECTION, machine=machine, quality=quality, material=material)
            with self.subTest(machine=machine), native_transport(recipe) as (receipt, plate, _output):
                center = (plate.width / 2 + POSITION["x_mm"], plate.depth / 2 + POSITION["y_mm"])
                observations = {}
                models = {left: self.seam_cube(self.owner, left=left) for left in (True, False)}
                for label, left, density in (("base", True, None), ("empty", True, 0), ("dense", True, 80),
                                             ("solid", True, 100), ("reverse", False, 80)):
                    volumes = [self.seam_infill_volume(density)] if density is not None else []
                    job_id = self.create_and_start(
                        plate_objects=[models[left]], cura_selection=recipe, brush=intent,
                        **({"plate_volumes": volumes} if volumes else {}),
                    )
                    self.assertEqual(process_queued_job(job_id)["status"], "completed")
                    asset = self.assert_library_roundtrip(job_id)
                    self.assertEqual(asset.metadata["cura_source_receipt"], receipt)
                    self.assertEqual(asset.metadata["cura_brush_recipe"], intent)
                    if volumes:
                        self.assertEqual(asset.metadata["cura_plate_volumes"][0]["settings"]["sparse_infill_density"],
                                         density)
                    with asset.file.storage.open(asset.file.name, "rb") as saved:
                        preview = generated_preview(saved.read().decode())
                    self.assertTrue(preview["complete"])
                    self.assertFalse(preview["sampled"])
                    self.assertFalse(preview["feature_counts"].get("SUPPORT"))
                    starts = _seam_starts(preview, center, int(7.3 / BRUSH_LAYER_HEIGHT_MM[machine]))
                    expected = "left" if left else "right"
                    self.assertGreater(starts[expected], .9 * starts.total())
                    targets = []
                    for offset in (4, -5.5):
                        x, y = center[0] + offset, center[1]
                        witness = (x - 1.9, y - 1.9, x + 1.9, y + 1.9)
                        targets.append(sum(_inside_length(path, witness) for path in preview["segments"]
                                           if path[5] == "FILL" and 2.2 <= path[4] <= 7.8))
                    walls = [preview["feature_counts"][kind] for kind in ("WALL-OUTER", "WALL-INNER", "SKIN")]
                    observations[label] = (targets, walls)
                if machine == machines[0]:
                    # Exercise the genuine read-only fallback separately
                    # from the queued, persistent path.
                    count = FileAsset.objects.count()
                    response = self.client.post("/api/printing/slicer/cura-preview/", {
                        **recipe, "plate_objects": [models[True]], "brush": intent,
                        "infill_volume": self.seam_infill_volume(80),
                    }, content_type="application/json")
                    self.assertEqual(response.status_code, 200, response.content)
                    body = response.json()
                    self.assertEqual(body["preview"]["cura_brush_modes"], ["seam"])
                    self.assertEqual(body["preview"]["cura_infill_modifier_density"], 80)
                    self.assertNotIn("gcode", body)
                    self.assertEqual(FileAsset.objects.count(), count)
                base, empty, dense, solid, reverse = (observations[key] for key in
                                                       ("base", "empty", "dense", "solid", "reverse"))
                self.assertGreater(base[0][0], 100)
                self.assertLess(empty[0][0], .01)
                self.assertGreater(dense[0][0], base[0][0] * 1.5)
                self.assertGreater(solid[0][0], dense[0][0])
                self.assertAlmostEqual(reverse[0][0], dense[0][0], delta=.01)
                for witness, walls in observations.values():
                    self.assertAlmostEqual(witness[1], base[0][1], delta=1.0)
                    self.assertEqual(walls, base[1])
                print(f"Signed Cura seam+infill {machine}: "
                      f"target and untouched infill millimetres {[(k, [round(n, 2) for n in v[0]]) for k, v in observations.items()]}")

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_support_and_infill_preserve_enforcers_and_blockers(self):
        from scripts.check_cura_brush_preview import MACHINES

        self._assert_signed_support_infill(MACHINES)

    @tag("signed_cura_kobra_brush_infill")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_kobra_support_and_infill(self):
        self._assert_signed_support_infill(("anycubic_kobra",))

    def _assert_signed_support_infill(self, machines):
        from core.slicer_paint_assets import store_paint
        from core.slicer_preview import generated_preview
        from scripts.check_cura_brush_preview import BRUSH_LAYER_HEIGHT_MM, POSITION, _brush, _cantilever, _stl
        from scripts.check_cura_positive_modifier import VOLUME_WITNESS_SELECTIONS, _inside_length

        triangles = _cantilever()
        self.raw = _stl(triangles)
        asset = self.make_asset(self.owner, "support-infill-cantilever.stl")
        item = {**self.item(asset, POSITION["x_mm"]), **POSITION}
        for machine in machines:
            quality, material = VOLUME_WITNESS_SELECTIONS[machine]
            recipe = dict(SELECTION, machine=machine, quality=quality, material=material)
            with self.subTest(machine=machine), native_transport(recipe) as (receipt, plate, _output):
                cx, cy = plate.width / 2 + POSITION["x_mm"], plate.depth / 2 + POSITION["y_mm"]
                witnesses = ((cx - 8, cy - 2.3, cx - 6, cy + 2.3),
                             (cx - 8, cy + 5, cx - 6, cy + 8))
                for label, faces, automatic in (
                    ("manual", {0: (12, 13)}, False),
                    ("automatic", {1: (8, 9)}, True),
                    ("blocker", {1: (12, 13)}, True),
                ):
                    with self.subTest(paint=label):
                        mask = store_paint(self.owner, asset.pk, {"support_paint": _brush(triangles, faces)})
                        model = dict(item, paint_asset_id=str(mask.pk))
                        intent = {"mode": "support", "auto_supports": automatic}
                        baseline = None
                        for density in ((None, 0, 80) if label == "manual" else (None, 80)):
                            volume = self.volume(
                                "modifier", POSITION["x_mm"] - 7, POSITION["y_mm"],
                                width=5, depth=7, height=7, settings={"sparse_infill_density": density},
                            )
                            job_id = self.create_and_start(
                                plate_objects=[model], cura_selection=recipe, brush=intent,
                                **({"plate_volumes": [dict(volume, z_mm=5)]} if density is not None else {}),
                            )
                            self.assertEqual(process_queued_job(job_id)["status"], "completed")
                            output = self.assert_library_roundtrip(job_id)
                            self.assertEqual(output.metadata["cura_source_receipt"], receipt)
                            self.assertEqual(output.metadata["cura_brush_recipe"], intent)
                            with output.file.storage.open(output.file.name, "rb") as saved:
                                preview = generated_preview(saved.read().decode())
                            self.assertTrue(preview["complete"])
                            self.assertFalse(preview["sampled"])
                            supports = sorted(tuple(row) for row in preview["segments"] if row[5] == "SUPPORT")
                            shells = [preview["feature_counts"][key] for key in ("WALL-OUTER", "WALL-INNER", "SKIN")]
                            infill = [sum(_inside_length(row, bounds) for row in preview["segments"]
                                          if row[5] == "FILL" and 2.2 <= row[4] <= 7.8)
                                      for bounds in witnesses]
                            if density is None:
                                baseline = (supports, shells, infill)
                                self.assertGreater(infill[0], 100)
                                if label == "blocker":
                                    self.assertFalse(supports)
                                else:
                                    self.assertGreater(len(supports), int(120 / BRUSH_LAYER_HEIGHT_MM[machine]))
                                continue
                            self.assertEqual(output.metadata["cura_plate_volumes"][0]["settings"]["sparse_infill_density"],
                                             density)
                            self.assertEqual(supports, baseline[0])
                            self.assertEqual(shells, baseline[1])
                            self.assertAlmostEqual(infill[1], baseline[2][1], delta=.1)
                            if density == 0:
                                self.assertLess(infill[0], .01)
                            else:
                                self.assertGreater(infill[0], baseline[2][0] * 1.5)
                            print(f"Signed Cura support+infill {machine} {label} {density}%: "
                                  f"{len(supports)} support segments; infill witnesses {[round(v, 2) for v in infill]}")

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_signed_spiral_vase_draft_preview_queue_and_rejects_two_islands(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from scripts.check_cura_brush_preview import POSITION, _cube, _stl
        from scripts.check_cura_nozzle_variant import (
            QUALITY, MATERIAL, STOCK_VARIANT, STOCK_VARIANT_QUALITY,
        )
        from slicer_worker.cura_toolpath_audit import audit_cura_spiral_vase, CuraSpiralPathError

        quality = dict(SELECTION, quality=QUALITY, material=MATERIAL)
        recipe = dict(quality, variant_path=STOCK_VARIANT, variant_quality_path=STOCK_VARIANT_QUALITY)
        faces = _cube()
        self.raw = _stl(faces)
        single = {**self.item(self.make_asset(self.owner, "vase-solid-cube.stl"), 0), **POSITION}
        self.raw = _stl(faces + [[(x + 32, y, z) for x, y, z in face] for face in faces])
        two = {**self.item(self.make_asset(self.owner, "vase-two-islands.stl"), 0), **POSITION}
        base = {"adhesion": "skirt", "auto_supports": False}
        spiral = dict(base, spiral_vase=True)
        url = "/api/printing/slicer/cura-preview/"
        with native_transport(quality) as (receipt, _plate, output):
            def preview(model, controls):
                return self.client.post(
                    url, dict(recipe, source_receipt=receipt, plate_objects=[model], plate_controls=controls),
                    content_type="application/json",
                )

            for rejected in (dict(spiral, auto_supports=True), dict(spiral, adaptive_layers=True),
                             dict(spiral, adhesion="brim"), dict(spiral, spiral_vase=1)):
                created = self.client.post(JOBS, self.payload(
                    cura_selection=recipe, source_receipt=receipt, plate_objects=[single], plate_controls=rejected,
                ), content_type="application/json")
                self.assertEqual(created.status_code, 400, created.content)
            self.assertFalse(SliceJob.objects.exists())
            ordinary = preview(single, base)
            self.assertEqual(ordinary.status_code, 200, ordinary.content[:400])
            with TemporaryDirectory() as path:
                plain_output = Path(path) / "plain.gcode"
                plain_output.write_bytes(output[-1])
                with self.assertRaises(CuraSpiralPathError):
                    audit_cura_spiral_vase(plain_output, bottom_layers=4)
            vase = preview(single, spiral)
            self.assertEqual(vase.status_code, 200, vase.content[:400])
            self.assertEqual(vase.json()["preview"]["cura_plate_controls"], spiral)
            self.assertEqual(vase.json()["source_receipt"], receipt)
            self.assertNotIn("gcode", vase.json())

            job_id = self.create_and_start(cura_selection=recipe, source_receipt=receipt,
                                           plate_objects=[single], plate_controls=spiral)
            saved = SliceJob.objects.get(pk=job_id)
            self.assertEqual(saved.settings["cura_offline"]["plate_controls"], spiral)
            self.assertEqual(process_queued_job(job_id)["status"], "completed")
            library = self.assert_library_roundtrip(job_id)
            self.assertEqual(library.metadata["cura_plate_controls"], spiral)
            self.assertEqual(library.metadata["cura_native_gcode_sha256"], hashlib.sha256(output[-1]).hexdigest())
            with TemporaryDirectory() as path, library.file.storage.open(library.file.name, "rb") as stored:
                artifact = Path(path) / "vase.gcode"
                artifact.write_bytes(stored.read())
                self.assertEqual(library.sha256, hashlib.sha256(artifact.read_bytes()).hexdigest())
                audit_cura_spiral_vase(artifact, bottom_layers=4)

            rejected = preview(two, spiral)
            self.assertEqual(rejected.status_code, 422, rejected.content)
            self.assertIn("continuous vase wall", rejected.json()["error"])
            count = FileAsset.objects.filter(category="gcode").count()
            rejected_job = self.create_and_start(cura_selection=recipe, source_receipt=receipt,
                                                 plate_objects=[two], plate_controls=spiral)
            self.assertEqual(process_queued_job(rejected_job)["status"], "failed")
            self.assertIsNone(SliceJob.objects.get(pk=rejected_job).output_asset_id)
            self.assertEqual(FileAsset.objects.filter(category="gcode").count(), count)
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_signed_auto_blocker_preserves_blocked_overhang_with_a_negative_box(self):
        self._verify_signed_automatic_support_cutter(explicit=False)

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_signed_explicit_nozzle_auto_blocker_preserves_painted_overhang(self):
        self._verify_signed_automatic_support_cutter(explicit=True)

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_signed_automatic_enforcer_survives_a_negative_box(self):
        self._verify_signed_automatic_support_cutter(explicit=False, enforcer=True)

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_signed_nozzle_automatic_enforcer_survives_a_negative_box(self):
        self._verify_signed_automatic_support_cutter(explicit=True, enforcer=True)

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_signed_automatic_enforcer_with_negative_cylinder(self):
        self._verify_signed_automatic_support_cutter(explicit=False, enforcer=True, shape="cylinder")

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_signed_automatic_blocker_with_negative_cylinder(self):
        self._verify_signed_automatic_support_cutter(explicit=True, shape="cylinder")

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_signed_manual_support_with_negative_cylinder_reopens(self):
        self._verify_signed_manual_support_cutters(explicit=True, shape="cylinder")

    def _verify_signed_automatic_support_cutter(self, *, explicit, enforcer=False, shape="box"):
        from core.slicer_paint_assets import store_paint
        from core.slicer_preview import generated_preview
        from scripts.check_cura_brush_preview import MACHINES, POSITION, _brush, _cantilever, _stl
        from scripts.check_cura_positive_modifier import VOLUME_WITNESS_SELECTIONS
        from scripts.check_cura_support_cutter import _local_model, _support

        machine = MACHINES[0]
        quality, material = VOLUME_WITNESS_SELECTIONS[machine]
        recipe = dict(SELECTION, machine=machine, quality=quality, material=material)
        if explicit:
            from scripts.check_cura_nozzle_variant import QUALITY, MATERIAL, VARIANT, VARIANT_QUALITY
            recipe.update(quality=QUALITY, material=MATERIAL, variant_path=VARIANT,
                          variant_quality_path=VARIANT_QUALITY)
        faces = _cantilever()
        self.raw = _stl(faces)
        asset = self.make_asset(self.owner, "automatic-support-cutter.stl")
        item = {**self.item(asset, POSITION["x_mm"]), **POSITION}
        blocked, enforced = (dict(item, paint_asset_id=str(store_paint(
            self.owner, asset.pk, {"support_paint": _brush(faces, {slot: (12, 13)})},
        ).pk)) for slot in (1, 0))
        painted = enforced if enforcer else blocked
        mixed = dict(item, paint_asset_id=str(store_paint(
            self.owner, asset.pk, {"support_paint": _brush(faces, {0: (12,), 1: (13,)})},
        ).pk))
        cut = dict(self.volume("negative", POSITION["x_mm"] - 7, POSITION["y_mm"],
                               width=3, height=6, depth=8), z_mm=4, shape=shape)
        overlap = dict(cut, x_mm=POSITION["x_mm"] + 4, z_mm=9)
        intent = {"mode": "support", "auto_supports": True}
        url = "/api/printing/slicer/cura-preview/"

        with native_transport(recipe) as (receipt, plate, native):
            polarity = "enforcer" if enforcer else "blocker"
            self.assertIs(plate.public()[f"auto_{polarity}_cutter"], True)

            def preview(model, box=None, brush=intent):
                return self.client.post(url, {
                    **recipe, "plate_objects": [model], "brush": brush,
                    **({"source_receipt": receipt} if explicit else {}),
                    **({"negative_volumes": [box]} if box else {}),
                }, content_type="application/json")

            for model, box, brush in ((painted, overlap, intent), (mixed, cut, intent),
                                       (blocked, cut, dict(intent, auto_supports=False))):
                result = preview(model, box, brush)
                self.assertEqual(result.status_code, 422, result.content)
                result = self.client.post(JOBS, self.payload(
                    cura_selection=recipe, plate_objects=[model], brush=brush, plate_volumes=[box],
                ), content_type="application/json")
                self.assertEqual(result.status_code, 400, result.content)
            if explicit:
                infill = self.volume("modifier", POSITION["x_mm"], POSITION["y_mm"],
                                     settings={"sparse_infill_density": 20})
                invalid = self.client.post(JOBS, self.payload(
                    cura_selection=recipe, source_receipt=receipt, plate_objects=[blocked],
                    brush=intent, plate_volumes=[infill],
                ), content_type="application/json")
                self.assertEqual(invalid.status_code, 400, invalid.content)
            self.assertFalse(SliceJob.objects.exists())
            control = preview(painted)
            self.assertEqual(control.status_code, 200, control.content[:400])
            uncut = generated_preview(native[-1].decode())
            original_support = _support(uncut["segments"])
            self.assertEqual(bool(original_support), enforcer)
            result = preview(painted, cut)
            self.assertEqual(result.status_code, 200, result.content[:400])
            self.assertEqual(result.json()["preview"]["cura_negative_cutter_count"], 1)
            self.assertNotIn("gcode", result.json())
            job = self.create_and_start(cura_selection=recipe, source_receipt=receipt, plate_objects=[painted],
                                        brush=intent, plate_volumes=[cut])
            settings = SliceJob.objects.get(pk=job).settings["cura_offline"]
            nozzle_scope = "nozzle-" if explicit else ""
            self.assertEqual(settings["scope"], f"cura-offline-{nozzle_scope}auto-support-{polarity}-negative-job-v1")
            self.assertEqual(settings["brush"], intent)
            self.assertEqual(process_queued_job(job)["status"], "completed")
            gcode = self.assert_library_roundtrip(job)
            self.assertEqual(gcode.metadata["cura_brush_recipe"], intent)
            self.assertEqual(gcode.metadata["cura_source_receipt"], receipt)
            if explicit:
                self.assertEqual(gcode.metadata["cura_nozzle"]["diameter_mm"], .6)
                self.assertEqual(gcode.metadata["cura_native_gcode_sha256"],
                                 hashlib.sha256(native[-1]).hexdigest())
            with gcode.file.storage.open(gcode.file.name, "rb") as file:
                shown = file.read()
            self.assertIn(native[-1], shown)
            self.assertEqual(gcode.sha256, hashlib.sha256(shown).hexdigest())
            paths = generated_preview(shown.decode())["segments"]
            x, y = center = (plate.width / 2 + POSITION["x_mm"], plate.depth / 2 + POSITION["y_mm"])
            self.assertGreater(_local_model(uncut["segments"], center, -7, 4, shape=shape), (20 if explicit else 75) if shape == "cylinder" else (50 if explicit else 100))
            self.assertEqual(_local_model(paths, center, -7, 4, shape=shape), 0)
            cut_support = _support(paths)
            self.assertFalse(original_support - cut_support)
            cavity_support = cut_support - original_support
            self.assertGreater(cavity_support.total(), 100)
            for x0, y0, x1, y1, z, *_ in cavity_support:
                self.assertTrue(1 <= z <= 7)
                self.assertTrue(all(x - 9 <= px <= x - 5 and abs(py - y) <= 4.5
                                    for px, py in ((x0, y0), (x1, y1))))
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_manual_support_and_negative_box_reopen_in_private_library(self):
        self._verify_signed_manual_support_cutters(explicit=False)

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_explicit_nozzle_manual_support_cutter_is_receipt_bound_and_reopens(self):
        self._verify_signed_manual_support_cutters(explicit=True)

    def _verify_signed_manual_support_cutters(self, *, explicit, shape="box"):
        from core.slicer_paint_assets import store_paint
        from core.slicer_preview import generated_preview
        from scripts.check_cura_brush_preview import MACHINES, POSITION, _brush, _cantilever, _stl
        from scripts.check_cura_positive_modifier import VOLUME_WITNESS_SELECTIONS
        from scripts.check_cura_support_cutter import _local_model, _support

        machine = MACHINES[0]
        quality, material = VOLUME_WITNESS_SELECTIONS[machine]
        recipe = dict(SELECTION, machine=machine, quality=quality, material=material)
        diameter = .6
        if explicit:
            from scripts.check_cura_nozzle_variant import QUALITY, MATERIAL, VARIANT, VARIANT_QUALITY

            recipe.update(quality=QUALITY, material=MATERIAL, variant_path=VARIANT,
                          variant_quality_path=VARIANT_QUALITY)
        triangles = _cantilever()
        self.raw = _stl(triangles)
        asset = self.make_asset(self.owner, "support-cutter-cantilever.stl")
        item = {**self.item(asset, POSITION["x_mm"]), **POSITION}
        enforcer, blocker = (
            dict(item, paint_asset_id=str(store_paint(
                self.owner, asset.pk, {"support_paint": _brush(triangles, {slot: (12, 13)})},
            ).pk)) for slot in (0, 1)
        )
        intent = {"mode": "support", "auto_supports": False}
        cut = dict(self.volume("negative", POSITION["x_mm"] - 7, POSITION["y_mm"],
                               width=3, depth=8, height=6), z_mm=4)
        overlap = dict(cut, x_mm=POSITION["x_mm"] + 4, z_mm=9)
        preview_url = "/api/printing/slicer/cura-preview/"

        with native_transport(recipe) as (receipt, plate, native_output):
            self.assertIs(plate.public()["manual_support_cutter"], True)
            center = (plate.width / 2 + POSITION["x_mm"], plate.depth / 2 + POSITION["y_mm"])
            receipt_fields = {"source_receipt": receipt} if explicit else {}
            if explicit:
                invalid_request = self.client.post(preview_url, {
                    **recipe, "source_receipt": "0" * 64, "plate_objects": [enforcer],
                    "brush": intent, "negative_volumes": [cut],
                }, content_type="application/json")
                self.assertEqual(invalid_request.status_code, 422, invalid_request.content)
                invalid_draft = self.client.post(JOBS, self.payload(
                    cura_selection=recipe, source_receipt="0" * 64, plate_objects=[enforcer],
                    brush=intent, plate_volumes=[cut],
                ), content_type="application/json")
                self.assertEqual(invalid_draft.status_code, 400, invalid_draft.content)
            for model, volume, brush in ((enforcer, overlap, intent), (blocker, cut, intent),
                                         (enforcer, cut, dict(intent, auto_supports=1)),
                                         (enforcer, dict(cut, shape="sphere"), intent)):
                with self.subTest(volume=volume, brush=brush, blocker=model == blocker):
                    response = self.client.post(preview_url, {
                        **recipe, **receipt_fields, "plate_objects": [model], "brush": brush, "negative_volumes": [volume],
                    }, content_type="application/json")
                    expected = 400 if explicit and type(brush["auto_supports"]) is not bool else 422
                    self.assertEqual(response.status_code, expected, response.content)
                    result = self.client.post(JOBS, self.payload(
                        plate_objects=[model], cura_selection=recipe, brush=brush, plate_volumes=[volume], **receipt_fields,
                    ), content_type="application/json")
                    self.assertEqual(result.status_code, 400, result.content)
            self.assertFalse(SliceJob.objects.exists())
            response = self.client.post(preview_url, {
                **recipe, **receipt_fields, "plate_objects": [enforcer], "brush": intent, "negative_volumes": [cut],
            }, content_type="application/json")
            self.assertEqual(response.status_code, 200, response.content)
            self.assertEqual(response.json()["preview"]["cura_brush_modes"], ["support"])
            self.assertEqual(response.json()["preview"]["cura_negative_cutter_count"], 1)
            self.assertNotIn("gcode", response.json())
            if explicit:
                self.assertEqual(response.json()["preview"]["cura_nozzle"]["diameter_mm"], diameter)
                self.assertEqual(response.json()["source_receipt"], receipt)
            runs = []
            for volumes in ([], [cut]):
                saved = self.client.post(JOBS, self.payload(
                    cura_selection=recipe, plate_objects=[enforcer], brush=intent,
                    **({"plate_volumes": volumes} if volumes else {}), **receipt_fields,
                ), content_type="application/json")
                self.assertEqual(saved.status_code, 201, saved.content)
                job_id = saved.json()["job"]["id"]
                detail = self.client.get(JOBS + job_id + "/")
                self.assertEqual(detail.status_code, 200, detail.content)
                self.assertEqual(detail.json()["job"]["status"], "draft")
                self.assertTrue(detail.json()["job"]["can_slice"])
                with patch("core.tasks.execute_slice_job_task.apply_async") as enqueue:
                    started = self.client.post(JOBS + job_id + "/start/", {}, content_type="application/json")
                self.assertEqual(started.status_code, 202, started.content)
                enqueue.assert_called_once()
                self.assertEqual(process_queued_job(job_id)["status"], "completed")
                output = self.assert_library_roundtrip(job_id)
                self.assertEqual(output.metadata["cura_source_receipt"], receipt)
                self.assertEqual(output.metadata["cura_brush_recipe"], intent)
                if explicit:
                    self.assertEqual(output.metadata["cura_nozzle"]["diameter_mm"], diameter)
                    self.assertEqual(output.metadata["cura_native_gcode_sha256"],
                                     hashlib.sha256(native_output[-1]).hexdigest())
                self.assertEqual([row["id"] for row in output.metadata.get("cura_plate_volumes", [])],
                                 [row["id"] for row in volumes])
                with output.file.storage.open(output.file.name, "rb") as saved:
                    stored = saved.read()
                self.assertIn(native_output[-1], stored)
                self.assertEqual(output.sha256, hashlib.sha256(stored).hexdigest())
                preview = generated_preview(stored.decode())
                self.assertTrue(preview["complete"])
                self.assertFalse(preview["sampled"])
                runs.append(preview["segments"])
            original, carved = runs
            self.assertGreater(_support(original).total(), 100)
            self.assertEqual(_support(original), _support(carved))
            self.assertGreater(_local_model(original, center, -7, 4, shape=shape), (20 if explicit else 75) if shape == "cylinder" else (50 if explicit else 100))
            self.assertLess(_local_model(carved, center, -7, 4, shape=shape), .01)

    @patch("core.slicer_cura_preview_api._approved_plate", return_value=(
        RECEIPT, dict(BED, brush_modes=["seam", "support"], infill_modifier=True,
                      seam_cutters=True, negative_cutter_limit=2)))
    @patch("core.slicer_cura_preview_api._preview_on_worker")
    def test_seam_cutter_admission_excludes_other_edits_and_binds_cut_geometry(self, worker, plate):
        model = self.seam_cube(self.owner)
        cutter = self.volume("negative", model["x_mm"], model["y_mm"])
        intent = {"mode": "seam", "auto_supports": False}
        for changes in ({"brush": {"mode": "support", "auto_supports": False}},
                        {"brush": {"mode": "seam", "auto_supports": True}},
                        {"plate_volumes": [cutter, self.seam_infill_volume(80)]},
                        {"plate_volumes": [cutter, cutter]}):
            args = {"plate_objects": [model], "brush": intent, "plate_volumes": [cutter], **changes}
            response = self.client.post(JOBS, self.payload(**args), content_type="application/json")
            self.assertEqual(response.status_code, 400, response.content)
        self.assertFalse(SliceJob.objects.exists())
        job_id = self.create_and_start(plate_objects=[model], brush=intent, plate_volumes=[cutter])
        job = SliceJob.objects.get(pk=job_id)
        job.settings["plate_volumes"][0]["width_mm"] = 9
        job.save(update_fields=["settings"])
        self.assertEqual(process_queued_job(job_id)["status"], "failed")
        job.refresh_from_db()
        self.assertIsNone(job.output_asset_id)
        worker.assert_not_called()

        worker.return_value = {"segment_count": 1, "cura_brush_modes": ["seam"], "cura_negative_cutter_count": 1}
        response = self.client.post("/api/printing/slicer/cura-preview/", {
            **SELECTION, "plate_objects": [model], "brush": intent, "negative_volumes": [cutter],
        }, content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(len(worker.call_args.kwargs["cutters"]), 1)
        self.assertEqual(worker.call_args.kwargs["brush"][2], "seam")
        self.assertNotIn("gcode", response.json())

    @patch("core.slicer_cura_preview_api._approved_plate")
    @patch("core.slicer_cura_preview_api._preview_on_worker")
    def test_mixed_seam_admission_requires_joint_capability(self, worker, plate):
        model = self.seam_cube(self.owner)
        cutter = self.volume("negative", model["x_mm"] - 6, model["y_mm"])
        infill = self.seam_infill_volume(80)
        intent = {"mode": "seam", "auto_supports": False}
        args = {"plate_objects": [model], "brush": intent, "plate_volumes": [cutter, infill]}
        bed = dict(BED, brush_modes=["seam", "support"], negative_cutter_limit=2,
                   infill_modifier=True, seam_cutters=True, seam_infill=True)
        plate.return_value = RECEIPT, bed
        preview_url = "/api/printing/slicer/cura-preview/"
        preview_args = dict(SELECTION, plate_objects=[model], brush=intent,
                            negative_volumes=[cutter], infill_volume=infill)
        result = self.client.post(preview_url, preview_args, content_type="application/json")
        self.assertEqual(result.status_code, 422, result.content)
        result = self.client.post(JOBS, self.payload(**args), content_type="application/json")
        self.assertEqual(result.status_code, 400, result.content)
        self.assertFalse(SliceJob.objects.exists())
        plate.return_value = RECEIPT, dict(bed, seam_cutters_infill=True)
        job_id = self.create_and_start(**args)
        plate.return_value = RECEIPT, bed
        self.assertEqual(process_queued_job(job_id)["status"], "failed")
        self.assertIsNone(SliceJob.objects.get(pk=job_id).output_asset_id)
        worker.assert_not_called()
        plate.return_value = RECEIPT, dict(bed, seam_cutters_infill=True)
        worker.return_value = {"segment_count": 1, "cura_brush_modes": ["seam"],
                               "cura_negative_cutter_count": 1, "cura_infill_modifier_density": 80}
        result = self.client.post(preview_url, preview_args, content_type="application/json")
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(worker.call_args.kwargs["brush"][2], "seam")
        self.assertEqual(worker.call_args.kwargs["infill"][1], 80)
        self.assertEqual(len(worker.call_args.kwargs["cutters"]), 1)

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_seam_and_negative_cutters_reopen_in_private_library(self):
        from core.slicer_preview import generated_preview
        from scripts.check_cura_brush_preview import MACHINES, POSITION
        from scripts.check_cura_positive_modifier import _inside_length

        intent = {"mode": "seam", "auto_supports": False}
        cases = {
            "edge_box": (("box", 9, 0),),
            "two_cutters": (("cylinder", -4, -2), ("box", 3, 2)),
        }
        for machine in MACHINES:
            recipe = dict(SELECTION, machine=machine)
            with self.subTest(machine=machine), native_transport(recipe) as (receipt, plate, _):
                models = {left: self.seam_cube(self.owner, left=left) for left in (True, False)}
                cx, cy = plate.width / 2 + POSITION["x_mm"], plate.depth / 2 + POSITION["y_mm"]

                def measure(rows, dx, dy):
                    x, y = cx + min(dx, 8.2), cy + dy
                    return sum(_inside_length(row, (x-1.2, y-1.2, x+1.2, y+1.2)) for row in rows
                               if 2.3 <= row[4] <= 7.7 and row[5] in ("WALL-OUTER", "WALL-INNER", "SKIN", "FILL"))

                def slice_model(left, specs):
                    volumes = [dict(self.volume("negative", POSITION["x_mm"]+dx, POSITION["y_mm"]+dy,
                                                width=7, depth=7, height=7), shape=shape, z_mm=5)
                               for shape, dx, dy in specs]
                    job = self.create_and_start(
                        plate_objects=[models[left]], cura_selection=recipe, brush=intent,
                        **({"plate_volumes": volumes} if volumes else {}),
                    )
                    self.assertEqual(process_queued_job(job)["status"], "completed")
                    asset = self.assert_library_roundtrip(job)
                    self.assertEqual(asset.metadata["cura_source_receipt"], receipt)
                    self.assertEqual(asset.metadata["cura_brush_recipe"], intent)
                    self.assertEqual([v["id"] for v in asset.metadata.get("cura_plate_volumes", [])],
                                     [v["id"] for v in volumes])
                    with asset.file.storage.open(asset.file.name, "rb") as saved:
                        preview = generated_preview(saved.read().decode())
                    self.assertTrue(preview["complete"])
                    self.assertFalse(preview["sampled"])
                    self.assertFalse(preview["feature_counts"].get("SUPPORT"))
                    return preview["segments"]

                uncut = slice_model(True, ())
                for label, specs in cases.items():
                    for _, dx, dy in specs:
                        self.assertGreater(measure(uncut, dx, dy), 5, (label, dx, dy))
                    sides = []
                    for left in (True, False):
                        rows = slice_model(left, specs)
                        # Exclude starts on an interior cutter wall and
                        # business-as-usual layers outside the cut's Z range.
                        starts = {}
                        for x, y, _x1, _y1, z, role, *_ in rows:
                            if role == "WALL-OUTER" and 2.3 <= z <= 7.7 and max(abs(x-cx), abs(y-cy)) > 9:
                                starts.setdefault(z, x)
                        self.assertGreater(len(starts), 35)
                        correct = sum(x < cx-7 if left else x > cx+7 for x in starts.values())
                        self.assertGreater(correct, .85 * len(starts), (machine, label, left))
                        for _, dx, dy in specs:
                            self.assertLess(measure(rows, dx, dy), .01, (machine, label, left))
                        self.assertGreater(measure(rows, -8, 8), 10)
                        sides.append((correct, len(starts)))
                    print(f"Signed Cura seam+cutters {machine} {label}: seam starts {sides}; cut witnesses empty")

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_rounded_cutters_and_seam_reopen_in_private_library(self):
        self._assert_rounded_seam_library()

    @tag("signed_cura_rounded_seam_infill")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_rounded_cutters_seam_and_infill_reopen_in_private_library(self):
        self._assert_rounded_seam_library(mixed=True)

    def _assert_rounded_seam_library(self, *, mixed=False):
        from core.slicer_preview import generated_preview
        from scripts.check_cura_brush_preview import MACHINES, POSITION
        from scripts.check_cura_negative_preview import _deposition
        from scripts.check_cura_positive_modifier import _inside_length

        intent = {"mode": "seam", "auto_supports": False}
        pairs = (
            (("sphere", -4, -3, 7, -4, 1.3, 4.2, 5.8), ("cone", 4, 3, 7, 4, 1.1, 3.8, 5.3)),
            (("disc", -5, 3, 7, -5, 1.4, 4.2, 5.8), ("torus", 4, -3, 9, 6.7, .8, 4.5, 5.5)),
        )
        for machine in MACHINES:
            recipe = dict(SELECTION, machine=machine)
            with self.subTest(machine=machine), native_transport(recipe) as (receipt, plate, _):
                models = {left: self.seam_cube(self.owner, left=left) for left in (True, False)}
                if mixed:
                    models[None] = {key: val for key, val in models[True].items() if key != "paint_asset_id"}
                cx, cy = plate.width / 2 + POSITION["x_mm"], plate.depth / 2 + POSITION["y_mm"]
                self.assertIs(plate.public()["rounded_seam_cutters_infill" if mixed else "rounded_seam_cutters"], True)

                def slice_model(left, volumes):
                    job = self.create_and_start(
                        plate_objects=[models[left]], cura_selection=recipe, source_receipt=receipt,
                        **({"brush": intent} if left is not None else {}),
                        **({"plate_volumes": volumes} if volumes else {}),
                    )
                    self.assertEqual(process_queued_job(job)["status"], "completed")
                    asset = self.assert_library_roundtrip(job)
                    self.assertEqual(asset.metadata.get("cura_brush_recipe"), intent if left is not None else None)
                    self.assertEqual(asset.metadata["cura_source_receipt"], receipt)
                    self.assertIs(asset.metadata["printer_submission_verified"], False)
                    self.assertEqual(
                        [(v["shape"], v["settings"]) for v in asset.metadata.get("cura_plate_volumes", [])],
                        [(v["shape"], v["settings"]) for v in volumes],
                    )
                    with asset.file.storage.open(asset.file.name, "rb") as saved:
                        preview = generated_preview(saved.read().decode())
                    self.assertTrue(preview["complete"] and not preview["sampled"])
                    self.assertFalse(preview["feature_counts"].get("SUPPORT"))
                    return preview["segments"]

                baseline = slice_model(True, [])
                for pair in pairs:
                    volumes = [
                        dict(self.volume("negative", POSITION["x_mm"] + dx, POSITION["y_mm"] + dy,
                                         width=width, depth=width, height=2.8 if shape == "disc" else 7),
                             shape=shape, z_mm=5, rotation_xyz_deg=[0, 0, 30])
                        for shape, dx, dy, width, *_ in pair
                    ]
                    witnesses = [((cx + wx, cy + dy), radius, lo, hi)
                                 for _, _, dy, _, wx, radius, lo, hi in pair]
                    for witness in witnesses:
                        self.assertGreater(_deposition(baseline, *witness), 2, (machine, pair, witness))
                    cases = [(True, None), (False, None)] if not mixed else [
                        (True, None), (True, 0), (True, 80), (False, 80), (True, 100),
                    ]
                    observed = {}

                    def infill_paths(rows, dx, dy, width):
                        x, y = cx + dx, cy + dy
                        bounds = (x - width, y - width, x + width, y + width)
                        return [row for row in rows if row[5] == "FILL" and 2.3 <= row[4] <= 7.7
                                and _inside_length(row, bounds) > .001]

                    def infill_at(rows, dx, dy, width):
                        x, y = cx + dx, cy + dy
                        bounds = (x - width, y - width, x + width, y + width)
                        return sum(_inside_length(row, bounds) for row in infill_paths(rows, dx, dy, width))

                    zero_paths = []
                    for left, density in cases:
                        edits = volumes + ([self.seam_infill_volume(density)] if density is not None else [])
                        rows = slice_model(left, edits)
                        starts = {}
                        for x, y, _x1, _y1, z, role, *_ in rows:
                            if role == "WALL-OUTER" and 2.3 <= z <= 7.7 and max(abs(x-cx), abs(y-cy)) > 9:
                                starts.setdefault(z, x)
                        correct = sum(x < cx-7 if left else x > cx+7 for x in starts.values())
                        self.assertGreater(len(starts), 35)
                        self.assertGreater(correct, .85 * len(starts), (machine, pair, left))
                        for witness in witnesses:
                            self.assertLess(_deposition(rows, *witness), .01, (machine, pair, left, witness))
                        if pair[1][0] == "torus" and density != 0:
                            self.assertGreater(_deposition(rows, (cx + 4, cy - 3), .8, 4.5, 5.5), 1)
                        self.assertGreater(_deposition(rows, (cx - 8, cy - 8), 1.2, 2.3, 7.7), 10)
                        if mixed:
                            # For both pairs the positive-X cutter intersects the
                            # modifier. Measure adjacent fill on its opposite Y
                            # side and a separate stripe west of the modifier.
                            dy = 4.5 if pair[1][0] == "torus" else -4.5
                            observed[left, density] = (infill_at(rows, 4, dy, 1.3), infill_at(rows, -6, -6, 1.4))
                            if density == 0:
                                zero_paths = infill_paths(rows, 4, dy, 1.3)
                        print(f"Signed Cura rounded seam {machine} {pair[0][0]}/{pair[1][0]} {left=} {density=}: "
                              f"{correct}/{len(starts)} starts, empty cavities; infill {observed.get((left, density))}")
                    if mixed:
                        plain, outside = observed[True, None]
                        self.assertGreater(plain, 30)
                        self.assertGreater(outside, 20)
                        if pair[0][0] == "disc":
                            # Cura already emits an exterior transition on the
                            # disc fixture at 0%, even without seam paint. Require
                            # exactly the native unpainted paths and no closed
                            # infill path of its own inside the modifier.
                            control = slice_model(None, volumes + [self.seam_infill_volume(0)])
                            reference = infill_paths(control, 4, 4.5, 1.3)

                            def edges(paths):
                                return sorted((row[4], *sorted((tuple(row[:2]), tuple(row[2:4]))))
                                              for row in paths)

                            self.assertEqual(edges(zero_paths), edges(reference))
                            self.assertEqual({row[4] for row in zero_paths}, {2.64})
                            for row in zero_paths:
                                self.assertTrue(any(not (cx - .2 < x < cx + 7.8 and cy - 7 < y < cy + 7)
                                                    for x, y in (row[:2], row[2:4])))
                            print(f"Signed Cura rounded seam {machine}: native unpainted 0% boundary transition "
                                  f"unchanged by paint ({observed[True, 0][0]:.3f} mm in witness)")
                        else:
                            self.assertLess(observed[True, 0][0], .01)
                        self.assertGreater(observed[True, 80][0], 1.6 * plain)
                        self.assertGreater(observed[True, 100][0], 1.1 * observed[True, 80][0])
                        self.assertAlmostEqual(observed[False, 80][0], observed[True, 80][0], delta=.5)
                        for _, untouched in observed.values():
                            self.assertAlmostEqual(untouched, outside, delta=.5)

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_seam_cutters_and_infill_reopen_in_private_library(self):
        from core.slicer_preview import generated_preview
        from scripts.check_cura_brush_preview import MACHINES, POSITION
        from scripts.check_cura_positive_modifier import _inside_length

        intent = {"mode": "seam", "auto_supports": False}
        for machine in MACHINES:
            recipe = dict(SELECTION, machine=machine)
            with self.subTest(machine=machine), native_transport(recipe) as (receipt, plate, _):
                models = {left: self.seam_cube(self.owner, left=left) for left in (True, False)}
                cx, cy = plate.width / 2 + POSITION["x_mm"], plate.depth / 2 + POSITION["y_mm"]
                # The cylinder intersects the infill box. The edge-opening
                # box also exercises the true exterior perimeter.
                cutters = [
                    dict(self.volume("negative", POSITION["x_mm"]+dx, POSITION["y_mm"]+dy,
                                     width=6, depth=6, height=7), shape=shape, z_mm=5)
                    for shape, dx, dy in (("box", -8.5, 1), ("cylinder", 5.7, 4.5))
                ]
                observed = {}
                for label, left, cut, density in (
                    ("no_cut", True, False, 80), ("inherited", True, True, None),
                    ("empty", True, True, 0), ("dense", True, True, 80), ("reverse", False, True, 80),
                ):
                    with self.subTest(case=label):
                        volumes = (cutters if cut else []) + (
                            [self.seam_infill_volume(density)] if density is not None else [])
                        job = self.create_and_start(plate_objects=[models[left]], cura_selection=recipe,
                                                    brush=intent, plate_volumes=volumes)
                        self.assertEqual(process_queued_job(job)["status"], "completed")
                        asset = self.assert_library_roundtrip(job)
                        self.assertEqual(asset.metadata["cura_source_receipt"], receipt)
                        self.assertEqual(asset.metadata["cura_brush_recipe"], intent)
                        self.assertEqual([v["id"] for v in asset.metadata["cura_plate_volumes"]],
                                         [v["id"] for v in volumes])
                        self.assertIs(asset.metadata["printer_submission_verified"], False)
                        with asset.file.storage.open(asset.file.name, "rb") as saved:
                            preview = generated_preview(saved.read().decode())
                        self.assertTrue(preview["complete"])
                        self.assertFalse(preview["sampled"])
                        rows = [row for row in preview["segments"] if 2.3 <= row[4] <= 7.7]
                        self.assertFalse(any(row[5].startswith("SUPPORT") for row in preview["segments"]))
                        seam = {}
                        for x, y, _x1, _y1, z, role, *_ in rows:
                            if role == "WALL-OUTER" and max(abs(x-cx), abs(y-cy)) > 9:
                                seam.setdefault(z, x)
                        self.assertGreater(len(seam), 35)
                        matches = sum(x < cx-7 if left else x > cx+7 for x in seam.values())
                        self.assertGreater(matches, .85 * len(seam))

                        def length(dx, dy, size, features):
                            x, y = cx+dx, cy+dy
                            return sum(_inside_length(row, (x-size, y-size, x+size, y+size))
                                       for row in rows if row[5] in features)

                        body = {"WALL-OUTER", "WALL-INNER", "SKIN", "FILL"}
                        cavities = [length(-8.5, 1, 1.2, body), length(5.7, 4.5, 1.2, body)]
                        for value in cavities:
                            if cut:
                                self.assertLess(value, .01)
                            else:
                                self.assertGreater(value, 8)
                        values = [length(4, -3, 1.4, {"FILL"}), length(-5.5, -6, 1.4, {"FILL"})]
                        self.assertGreater(values[1], 50)
                        observed[label] = values
                        print(f"Signed Cura seam/cutters/infill {machine} {label}: seam {matches}/{len(seam)}, "
                              f"cavity paths {cavities}, infill {values}")
                self.assertGreater(observed["inherited"][0], 100)
                self.assertLess(observed["empty"][0], .01)
                self.assertGreater(observed["dense"][0], observed["inherited"][0] * 1.7)
                for label in ("empty", "dense", "reverse"):
                    self.assertAlmostEqual(observed[label][1], observed["inherited"][1], delta=.15)

    def colour_fixture(self, *, variant=None):
        from core.slicer_paint_assets import store_paint
        from scripts.check_cura_brush_preview import _brush, _cantilever, _cube, _stl
        from scripts.check_cura_colour_preview import PLACEMENT

        mesh = _cube() if variant is None else _cantilever()
        self.raw = _stl(mesh)
        asset = self.make_asset(self.owner, "colour-test.stl")
        mask = {"colour_paint": {
            **_brush(mesh, {0: (6, 7) if variant is None else (14, 15)}),
            "palette": [{"color": "#ef5000", "label": "T1"}],
        }}
        if variant is not None:
            mask["support_paint"] = _brush(mesh, {1 if variant == "blocker" else 0: (12, 13)})
        paint = store_paint(self.owner, asset.pk, mask)
        return {**self.item(asset, PLACEMENT["x_mm"]), **PLACEMENT, "paint_asset_id": str(paint.pk)}

    @staticmethod
    def colour_selection():
        material = "materials/generic_pla.xml.fdm_material"
        return dict(SELECTION, machine="ultimaker_s5",
                    quality="quality/ultimaker_s5/um_s5_global_Normal_Quality.inst.cfg",
                    material=material, material_2=material)

    @patch("core.slicer_cura_preview_api._approved_plate")
    @patch("core.slicer_cura_preview_api._preview_on_worker")
    def test_colour_region_infill_is_not_silently_ignored_by_preview_or_queue(self, worker, approved):
        from core.slicer_cura_preview_contract import COLOUR_INFILL_UNQUALIFIED

        model = self.colour_fixture()
        selection = self.colour_selection()
        brush = {"mode": "colour", "auto_supports": False, "swatches": [{"slot": 0, "tool": 1}]}
        infill = self.volume("modifier", model["x_mm"] + 8, model["y_mm"], width=12,
                             settings={"sparse_infill_density": 0})
        approved.return_value = (RECEIPT, dict(BED, tools=2, colour_brush=True, tower_width_mm=40))
        for options in ({}, {"prime_tower": {"x": 55, "y": 60}}):
            preview = self.client.post("/api/printing/slicer/cura-preview/", {
                **selection, "plate_objects": [model], "brush": brush, "infill_volume": infill, **options,
            }, content_type="application/json")
            self.assertEqual(preview.status_code, 422, preview.content)
            self.assertEqual(preview.json()["error"], COLOUR_INFILL_UNQUALIFIED)
            job = self.client.post(JOBS, self.payload(
                cura_selection=selection, plate_objects=[model], brush=brush, plate_volumes=[infill], **options,
            ), content_type="application/json")
            self.assertEqual(job.status_code, 400, job.content)
            self.assertEqual(job.json()["error"], COLOUR_INFILL_UNQUALIFIED)
        worker.assert_not_called()
        self.assertFalse(SliceJob.objects.exists())

    def colour_pair_fixture(self, reverse=False, positions=None, *, height_scale=1):
        from core.slicer_paint_assets import store_paint
        from scripts.check_cura_brush_preview import _cube, _stl
        from scripts.check_cura_colour_preview import _brush
        from scripts.check_cura_multimodel_colour import PAIR, POLYGONS, scale_z

        triangles = scale_z(_cube(), height_scale)
        self.raw = _stl(triangles)
        source = self.make_asset(self.owner, "s5-two-colour-instances.stl")
        models, routes = [], []
        positions = positions or PAIR
        sides = tuple(("front", "back")[(i + int(reverse)) % 2] for i in range(len(positions)))
        for index, ((x, y), side) in enumerate(zip(positions, sides, strict=True)):
            annotation = _brush(triangles, scale_z(POLYGONS[side], height_scale))
            local_slot = index % 2
            if local_slot:
                annotation["palette"].insert(0, {"color": "#112233", "label": "Unused local swatch"})
                annotation["regions"][0]["slot"] = 1
            paint = store_paint(self.owner, source.pk, {"colour_paint": annotation})
            model = dict(self.item(source, x), y_mm=y, paint_asset_id=str(paint.pk))
            models.append(model)
            routes.append({"instance_id": model["instance_id"], "swatches": [{"slot": local_slot, "tool": 1}]})
        # Intent order is deliberately not mesh order. Routing is by ID.
        return models, {"mode": "colour", "auto_supports": False, "swatches": routes[::-1]}, sides

    @patch("core.slicer_cura_preview_api._approved_plate")
    @patch("core.tasks.execute_slice_job_task.apply_async")
    def test_two_colour_models_reject_unqualified_swatches_and_mixed_effects(self, dispatch, signed):
        models, intent, _ = self.colour_pair_fixture()
        recipe = self.colour_selection()
        bed = dict(BED, tools=2, colour_brush=True, tower_width_mm=40, colour_tower=True)
        signed.return_value = (RECEIPT, bed)
        data = self.payload(plate_objects=models, brush=intent, cura_selection=recipe)
        self.assertEqual(self.client.post(JOBS, data, content_type="application/json").status_code, 400)
        signed.return_value = (RECEIPT, dict(bed, colour_pair=True))
        for changes in (
            {"brush": dict(intent, swatches=[intent["swatches"][0]] * 2)},
            {"brush": dict(intent, swatches=[dict(route, swatches=[{"slot": 0, "tool": 1}])
                                             for route in intent["swatches"]])},
            {"brush": dict(intent, auto_supports=True)},
            {"brush": dict(intent, mode="colour+seam")},
            {"prime_tower": {"x": 55, "y": 60}},
            {"cura_selection": dict(recipe, material_2="materials/eryone_pla.xml.fdm_material")},
        ):
            result = self.client.post(JOBS, data | changes, content_type="application/json")
            self.assertEqual(result.status_code, 400, result.content)
        self.assertFalse(SliceJob.objects.exists())
        dispatch.assert_not_called()

    @patch("core.slicer_cura_preview_api._approved_plate")
    def test_larger_colour_plate_requires_signed_limit_and_every_local_route(self, signed):
        from scripts.check_cura_multimodel_colour import GRID

        models, intent, _ = self.colour_pair_fixture(positions=GRID[:3])
        recipe = self.colour_selection()
        data = self.payload(plate_objects=models, brush=intent, cura_selection=recipe)
        bed = dict(BED, tools=2, colour_brush=True, colour_pair=True)
        signed.return_value = (RECEIPT, bed)
        self.assertEqual(self.client.post(JOBS, data, content_type="application/json").status_code, 400)
        signed.return_value = (RECEIPT, dict(bed, multi_model_colour_limit=12))
        invalid = data | {"brush": dict(intent, swatches=intent["swatches"][:-1])}
        self.assertEqual(self.client.post(JOBS, invalid, content_type="application/json").status_code, 400)
        self.assertFalse(SliceJob.objects.exists())

    @patch("core.slicer_cura_preview_api._approved_plate")
    @patch("core.slicer_cura_preview_api._preview_on_worker")
    def test_mixed_colour_channel_admission_requires_capability_and_an_actual_support_mask(self, worker, signed):
        plain, colour, _ = self.colour_pair_fixture()
        supported = self.colour_fixture(variant="enforcer")
        signed_bed = dict(BED, tools=2, colour_brush=True, colour_pair=True, colour_support=True,
                          colour_pair_support=True, multi_model_colour_limit=12, multi_model_colour_support_limit=12)
        recipe = self.colour_selection()

        def preview(models, routes):
            return self.client.post("/api/printing/slicer/cura-preview/", {
                **recipe, "plate_objects": models, "brush": {
                    "mode": "colour+support", "auto_supports": True, "swatches": routes,
                },
            }, content_type="application/json")

        with_support = [plain[0], supported]
        routes = [dict(instance_id=row["instance_id"], swatches=[{"slot": 0, "tool": 1}]) for row in with_support]
        signed.return_value = (RECEIPT, signed_bed)
        denied = preview(with_support, routes)
        self.assertEqual(denied.status_code, 422, denied.content)
        signed.return_value = (RECEIPT, dict(signed_bed, mixed_model_colour_support=True))
        absent = preview(plain, colour["swatches"])
        self.assertEqual(absent.status_code, 422, absent.content)
        self.assertIn("at least one model", absent.json()["error"])
        worker.assert_not_called()

    @patch("core.slicer_cura_preview_api._approved_plate")
    @patch("core.slicer_cura_preview_api._preview_on_worker")
    def test_plain_companion_must_be_signed_owned_and_genuinely_unpainted(self, worker, signed):
        painted, intent, _ = self.colour_pair_fixture()
        first, second = painted
        plain = {key: value for key, value in second.items() if key != "paint_asset_id"}
        routes = [dict(route, swatches=[]) if route["instance_id"] == second["instance_id"]
                  else route for route in intent["swatches"]]
        bed = dict(BED, tools=2, colour_brush=True, colour_pair=True)
        worker.return_value = {"segment_count": 1}

        def preview(rows, swatches=routes):
            return self.client.post("/api/printing/slicer/cura-preview/", {
                **self.colour_selection(), "plate_objects": rows,
                "brush": dict(intent, swatches=swatches),
            }, content_type="application/json")

        signed.return_value = (RECEIPT, bed)
        self.assertEqual(preview([first, plain]).status_code, 422)
        signed.return_value = (RECEIPT, dict(bed, colour_plain_companions=True))
        self.assertEqual(preview([first, second]).status_code, 422)
        self.assertEqual(preview([first, dict(plain, asset_id=str(self.other_asset.pk))]).status_code, 422)
        self.assertEqual(preview([{key: value for key, value in first.items() if key != "paint_asset_id"}, plain],
                                 [dict(route, swatches=[]) for route in routes]).status_code, 422)
        worker.assert_not_called()
        response = preview([first, plain])
        self.assertEqual(response.status_code, 200, response.content)
        uv, png, mode, automatic = worker.call_args.kwargs["brush"][:4]
        self.assertTrue(uv[0] and png[0])
        self.assertEqual((uv[1], png[1], mode, automatic), (None, None, "extruder", False))

    @patch("core.slicer_cura_preview_api._approved_plate")
    @patch("core.slicer_cura_preview_api._preview_on_worker")
    def test_support_companion_requires_its_own_capability_and_cannot_hide_colour(self, worker, signed):
        from core.slicer_paint_assets import expand_painted_item, store_paint

        painted, intent, _ = self.colour_pair_fixture()
        first = painted[0]
        combined = self.colour_fixture(variant="enforcer")
        mask = expand_painted_item(self.owner, combined)["support_paint"]
        support = store_paint(self.owner, combined["asset_id"], {"support_paint": mask})
        companion = dict(combined, paint_asset_id=str(support.pk))
        routes = [next(route for route in intent["swatches"] if route["instance_id"] == first["instance_id"]),
                  {"instance_id": companion["instance_id"], "swatches": []}]
        bed = dict(BED, tools=2, colour_brush=True, colour_pair=True, colour_support=True,
                   colour_pair_support=True, multi_model_colour_limit=12, multi_model_colour_support_limit=12,
                   mixed_model_colour_support=True, colour_plain_companions=True)
        worker.return_value = {"segment_count": 1}

        def preview(items, mode="colour+support"):
            return self.client.post("/api/printing/slicer/cura-preview/", {
                **self.colour_selection(), "plate_objects": items,
                "brush": dict(intent, mode=mode, swatches=routes),
            }, content_type="application/json")

        signed.return_value = (RECEIPT, bed)
        self.assertEqual(preview([first, companion]).status_code, 422)
        signed.return_value = (RECEIPT, dict(bed, colour_support_companions=True))
        self.assertEqual(preview([first, combined]).status_code, 422)
        self.assertEqual(preview([first, companion], "colour").status_code, 422)
        worker.assert_not_called()
        response = preview([first, companion])
        self.assertEqual(response.status_code, 200, response.content)
        uv, png, mode, automatic, expects_t1 = worker.call_args.kwargs["brush"]
        self.assertTrue(all(uv) and all(png))
        self.assertEqual((mode, automatic, expects_t1), ("extruder+support", False, (True, False)))

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_s5_two_colour_and_support_masks_stay_model_local(self):
        from core.slicer_cura_preview_api import _normalize_cura_tool_offsets
        from core.slicer_paint_assets import store_paint
        from core.slicer_preview import generated_preview
        from scripts.check_cura_brush_preview import _brush, _cantilever, _stl

        def witness(preview, plate, slots):
            self.assertTrue(preview["complete"])
            self.assertFalse(preview["sampled"])
            t1 = [row for row in preview["segments"] if row[5] == "WALL-OUTER" and row[7] == 1]
            support = [row for row in preview["segments"] if row[5].startswith("SUPPORT")]
            colour_counts, support_counts = [], []
            cy = plate.depth / 2 + 10
            for offset in (-42, 42):
                cx = plate.width / 2 + offset
                colour_counts.append(sum(7.9 <= row[4] <= 12.1
                    and all(cx + 5 <= row[i] <= cx + 11 for i in (0, 2))
                    and all(abs(row[i] - cy) <= 11 for i in (1, 3)) for row in t1))
                support_counts.append(sum(row[7] == 0 and 0 < row[4] <= 8.2
                    and all(cx - 7 <= row[i] <= cx + 13 for i in (0, 2))
                    and all(abs(row[i] - cy) <= 13 for i in (1, 3)) for row in support))
            self.assertEqual(sum(colour_counts), len(t1))
            self.assertEqual(sum(support_counts), len(support))
            self.assertTrue(all(count > 100 for count in colour_counts))
            self.assertGreater(support_counts[slots.index(0)], 100)
            self.assertEqual(support_counts[slots.index(1)], 0)
            return colour_counts, support_counts

        triangles = _cantilever()
        self.raw = _stl(triangles)
        source = self.make_asset(self.owner, "s5-colour-and-support-cantilever.stl")
        recipe = self.colour_selection()
        with native_transport(recipe) as (receipt, plate, native):
            self.assertTrue(plate.colour_pair_support_tower_qualified)
            for automatic, slots, tower in ((False, (0, 1), None),
                                            (False, (0, 1), {"x": 55, "y": 60}),
                                            (True, (1, 0), {"x": 215, "y": 60})):
                models = []
                for x, slot in zip((-42, 42), slots, strict=True):
                    colour = _brush(triangles, {0: (14, 15)})
                    colour["palette"] = [{"color": "#ef5000", "label": "T1"}]
                    paint = store_paint(self.owner, source.pk, {
                        "colour_paint": colour, "support_paint": _brush(triangles, {slot: (12, 13)}),
                    })
                    models.append(dict(self.item(source, x), y_mm=10, paint_asset_id=str(paint.pk)))
                intent = {"mode": "colour+support", "auto_supports": automatic, "swatches": [
                    {"instance_id": row["instance_id"], "swatches": [{"slot": 0, "tool": 1}]}
                    for row in models[::-1]
                ]}
                data = {**recipe, "plate_objects": models, "brush": intent}
                options = {"prime_tower": tower} if tower else {}
                if tower:
                    rejected = self.client.post("/api/printing/slicer/cura-preview/",
                        data | {"prime_tower": {"x": 105, "y": 110}}, content_type="application/json")
                    self.assertEqual(rejected.status_code, 422, rejected.content)
                    self.assertIn("Move the Cura prime tower", rejected.json()["error"])
                data.update(options)
                result = self.client.post("/api/printing/slicer/cura-preview/", data, content_type="application/json")
                self.assertEqual(result.status_code, 200, result.content[:500])
                self.assertEqual(result.json()["preview"]["cura_brush_modes"], ["extruder", "support"])
                preview = result.json()["preview"]
                if tower:
                    self.assertTrue(all(moves > 100 for moves in preview["cura_prime_tower_evidence"]))
                else:
                    self.assertNotIn("cura_prime_tower_evidence", preview)
                counts = witness(preview, plate, slots)
                job_id = self.create_and_start(plate_objects=models, brush=intent, source_receipt=receipt,
                                               cura_selection=recipe, **options)
                self.assertEqual(process_queued_job(job_id)["status"], "completed")
                output = self.assert_library_roundtrip(job_id)
                self.assertEqual(output.metadata["cura_brush_recipe"], intent)
                self.assertEqual(output.metadata["cura_recipe"].get("prime_tower"), tower)
                with output.file.storage.open(output.file.name, "rb") as archived:
                    self.assertEqual(archived.read(), native[-1])
                queued = generated_preview(native[-1].decode())
                _normalize_cura_tool_offsets(queued, [list(row) for row in plate.tool_offsets])
                witness(queued, plate, slots)
                if tower:
                    tower_paths = [row for row in queued["segments"] if row[5] == "PRIME-TOWER"]
                    self.assertEqual({row[7] for row in tower_paths}, {0, 1})
                    self.assertTrue(all(tower["x"] - .3 <= row[i] <= tower["x"] + 40.3
                                        for row in tower_paths for i in (0, 2)))
                print(f"Signed S5 colour and support masks, automatic={automatic}, tower={tower}: {counts}")

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_s5_larger_colour_and_support_plates_keep_each_mask(self):
        self._assert_larger_s5_colour_support_plates(mixed=False)

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_s5_colour_only_models_can_share_support_painted_plates(self):
        self._assert_larger_s5_colour_support_plates(mixed=True)

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_s5_plain_companions_keep_t0_and_private_output(self):
        self._assert_larger_s5_colour_support_plates(mixed=True, plain=True)

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_s5_support_only_companions_keep_their_own_masks(self):
        self._assert_larger_s5_colour_support_plates(mixed=True, support_companions=True)

    def _assert_larger_s5_colour_support_plates(self, *, mixed, plain=False, support_companions=False):
        from core.slicer_cura_preview_api import _normalize_cura_tool_offsets
        from core.slicer_paint_assets import store_paint
        from core.slicer_preview import generated_preview
        from scripts.check_cura_brush_preview import _brush, _cantilever, _stl
        from scripts.check_cura_multimodel_colour import GRID, scale_z

        def witness(raw, plate, positions, slots, height_scale, automatic, colours):
            # Inspect the complete native output, not the bounded display sample.
            with patch("core.slicer_preview.MAX_SEGMENTS", 250_000):
                preview = generated_preview(raw.decode())
            self.assertTrue(preview["complete"])
            self.assertFalse(preview["sampled"])
            _normalize_cura_tool_offsets(preview, [list(row) for row in plate.tool_offsets])
            t1 = [row for row in preview["segments"] if row[5] == "WALL-OUTER" and row[7] == 1]
            supports = [row for row in preview["segments"] if row[5].startswith("SUPPORT")]
            colour_counts, support_counts = [], []
            for x, y in positions:
                cx, cy = plate.width / 2 + x, plate.depth / 2 + y
                colour_counts.append(sum(
                    8 * height_scale - .2 <= row[4] <= 12 * height_scale + .2
                    and all(cx + 5 <= row[i] <= cx + 11 for i in (0, 2))
                    and all(abs(row[i] - cy) <= 11 for i in (1, 3)) for row in t1
                ))
                support_counts.append(sum(
                    row[7] == 0 and 0 < row[4] <= 8 * height_scale + .2
                    and all(cx - 7 <= row[i] <= cx + 13 for i in (0, 2))
                    and all(abs(row[i] - cy) <= 13 for i in (1, 3)) for row in supports
                ))
            self.assertEqual(sum(colour_counts), len(t1))
            self.assertEqual(sum(support_counts), len(supports))
            for has_colour, moves in zip(colours, colour_counts, strict=True):
                if not has_colour:
                    self.assertEqual(moves, 0)
                else:
                    self.assertGreater(moves, 30)
            for slot, moves in zip(slots, support_counts, strict=True):
                if slot == 0 or (slot in (None, -1) and automatic):
                    self.assertGreater(moves, 50)
                else:
                    self.assertEqual(moves, 0)
            return support_counts

        selection = self.colour_selection()
        with native_transport(selection) as (receipt, plate, native):
            self.assertEqual(plate.multi_model_colour_support_limit, 12)
            if mixed:
                self.assertTrue(plate.mixed_model_colour_support_qualified)
            cases = [(3, False, None), (12, True, {"x": 55, "y": 10})]
            if plain:
                self.assertTrue(plate.colour_plain_companions_qualified)
                cases.insert(0, (2, False, {"x": 55, "y": 120}))
            if support_companions:
                self.assertTrue(plate.colour_support_companions_qualified)
                cases = [(2, False, None), (3, True, {"x": 55, "y": 120}), (12, True, {"x": 55, "y": 10})]
            for count, automatic, tower in cases:
                height_scale = .45 if count == 12 else 1
                positions = GRID[:count]
                pattern = (-1, None) if count == 2 else (-1, 0, None, 1) if plain else (0, None, 1) if mixed else (0, 1)
                has_support = count != 2 or support_companions
                slots = [pattern[(i + int(automatic)) % len(pattern)] for i in range(count)]
                colours = [slot != -1 for slot in slots]
                if support_companions:
                    pattern = ((False, 0), (True, None)) if count == 2 else (
                        (True, None), (False, 1), (False, 0)) if count == 3 else (
                        (True, 1), (False, 0), (False, 1), (True, None), (False, -1), (True, 0))
                    colours, slots = zip(*(pattern[i % len(pattern)] for i in range(count)), strict=True)
                triangles = scale_z(_cantilever(), height_scale)
                self.raw = _stl(triangles)
                source = self.make_asset(self.owner, f"s5-colour-support-{count}.stl")
                models = []
                for (x, y), slot, has_colour in zip(positions, slots, colours, strict=True):
                    if slot == -1:
                        models.append(dict(self.item(source, x), y_mm=y))
                        continue
                    annotations = {}
                    if has_colour:
                        colour = _brush(triangles, {0: (14, 15)})
                        colour["palette"] = [{"color": "#ef5000", "label": "T1"}]
                        annotations["colour_paint"] = colour
                    if slot is not None:
                        annotations["support_paint"] = _brush(triangles, {slot: (12, 13)})
                    paint = store_paint(self.owner, source.pk, annotations)
                    models.append(dict(self.item(source, x), y_mm=y, paint_asset_id=str(paint.pk)))
                brush = {"mode": "colour+support" if has_support else "colour",
                         "auto_supports": automatic, "swatches": [
                    {"instance_id": row["instance_id"],
                     "swatches": [{"slot": 0, "tool": 1}] if has_colour else []}
                    for row, has_colour in reversed(list(zip(models, colours, strict=True)))
                ]}
                options = {"prime_tower": tower} if tower else {}
                result = self.client.post("/api/printing/slicer/cura-preview/", {
                    **selection, "plate_objects": models, "brush": brush, **options,
                }, content_type="application/json")
                self.assertEqual(result.status_code, 200, result.content[:500])
                preview = result.json()["preview"]
                self.assertEqual(preview["cura_brush_modes"], ["extruder", "support"] if has_support else ["extruder"])
                rows = preview["cura_painted_model_tool_wall_moves"]
                self.assertEqual(len(rows), count)
                self.assertEqual([row[1] == 0 for row in rows], [not has_colour for has_colour in colours])
                if tower:
                    self.assertTrue(all(n > 100 for n in preview["cura_prime_tower_evidence"]))
                else:
                    self.assertNotIn("cura_prime_tower_evidence", preview)
                checked = witness(native[-1], plate, positions, slots, height_scale, automatic, colours)
                job_id = self.create_and_start(plate_objects=models, brush=brush, source_receipt=receipt,
                                               cura_selection=selection, **options)
                self.assertEqual(process_queued_job(job_id)["status"], "completed")
                output = self.assert_library_roundtrip(job_id)
                self.assertEqual(output.metadata["cura_brush_recipe"], brush)
                self.assertEqual(output.metadata["cura_recipe"].get("prime_tower"), tower)
                with output.file.storage.open(output.file.name, "rb") as archived:
                    self.assertEqual(archived.read(), native[-1])
                witness(native[-1], plate, positions, slots, height_scale, automatic, colours)
                print(f"Signed S5 {count} colour and support masks, mixed={mixed}, plain={plain}, support_companions={support_companions}, tower={tower}: {checked}")

    @tag("signed_cura_large_paint_plates")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_s5_larger_colour_plates_stay_model_local_and_private(self):
        from tempfile import TemporaryDirectory

        from scripts.check_cura_multimodel_colour import GRID, colour_wall_witness
        from slicer_worker.cura_placed_plate import native_prime_tower
        from slicer_worker.cura_toolpath_audit import audit_cura_prime_tower

        selection = self.colour_selection()
        with native_transport(selection) as (receipt, plate, native), TemporaryDirectory() as scratch:
            self.assertEqual(plate.multi_model_colour_limit, 12)
            for count, tower in ((3, None), (12, {"x": 55, "y": 10})):
                positions = GRID[:count]
                height_scale = .45 if count == 12 else 1
                models, intent, sides = self.colour_pair_fixture(bool(tower), positions, height_scale=height_scale)
                extra = {"prime_tower": tower} if tower else {}
                resp = self.client.post("/api/printing/slicer/cura-preview/", {
                    **selection, "plate_objects": models, "brush": intent, **extra,
                }, content_type="application/json")
                self.assertEqual(resp.status_code, 200, resp.content[:500])
                preview = resp.json()["preview"]
                self.assertTrue(preview["complete"])
                counts = preview["cura_painted_model_tool_wall_moves"]
                self.assertEqual(len(counts), count)
                self.assertTrue(all(min(row) > 100 for row in counts))
                if tower:
                    self.assertTrue(all(moves > 100 for moves in preview["cura_prime_tower_evidence"]))
                else:
                    self.assertNotIn("cura_prime_tower_evidence", preview)
                path = Path(scratch) / "slice.gcode"
                path.write_bytes(native[-1])
                self.assertEqual(len(colour_wall_witness(path, plate, positions, sides, height_scale=height_scale)), count)
                job_id = self.create_and_start(plate_objects=models, brush=intent, source_receipt=receipt,
                                               cura_selection=selection, **extra)
                self.assertEqual(process_queued_job(job_id)["status"], "completed")
                output = self.assert_library_roundtrip(job_id)
                self.assertEqual(output.metadata["cura_brush_recipe"], intent)
                self.assertEqual(output.metadata["cura_recipe"].get("prime_tower"), tower)
                with output.file.storage.open(output.file.name, "rb") as archived:
                    path.write_bytes(archived.read())
                self.assertEqual(path.read_bytes(), native[-1])
                self.assertEqual(len(colour_wall_witness(path, plate, positions, sides, height_scale=height_scale)), count)
                if tower:
                    _, region = native_prime_tower(plate, tower, ())
                    self.assertTrue(all(moves > 100 for moves in
                                        audit_cura_prime_tower(path, region, offsets=plate.tool_offsets)))
                print(f"Signed S5 colour plates: {count} verified individual models; tower={tower}")

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_s5_colour_pair_flips_each_models_native_tool_paths(self):
        from slicer_worker.cura_placed_plate import native_prime_tower
        from core.slicer_cura_preview_api import _normalize_cura_tool_offsets
        from core.slicer_preview import generated_preview
        from scripts.check_cura_positive_modifier import _inside_length

        def check_regions(preview, plate, sides):
            self.assertTrue(preview["complete"])
            self.assertFalse(preview["sampled"])
            for offset, side in zip((-42, 42), sides, strict=True):
                cx, cy = plate.width / 2 + offset, plate.depth / 2 + 10
                model_walls = [row for row in preview["segments"] if row[5] == "WALL-OUTER"
                               and all(abs(row[i] - cx) <= 11 for i in (0, 2))
                               and all(abs(row[i] - cy) <= 11 for i in (1, 3))]
                t1 = [row for row in model_walls if row[7] == 1]
                t0 = [row for row in model_walls if row[7] == 0]
                self.assertGreater(len(t1), 100)
                self.assertGreater(len(t0), 100)
                low, high = (-11, .15) if side == "front" else (-.15, 11)
                self.assertTrue(all(cx + 5 <= row[i] <= cx + 11 for row in t1 for i in (0, 2)))
                self.assertTrue(all(low <= row[i] - cy <= high for row in t1 for i in (1, 3)))
                # T0 retains the unpainted side and far-left wall.
                opposite = (cy + .5, cy + 11) if side == "front" else (cy - 11, cy - .5)
                witness = (cx + 9, opposite[0], cx + 11, opposite[1])
                self.assertGreater(sum(_inside_length(row[:4], witness) for row in t0), 500)
                self.assertTrue(any(all(row[i] < cx - 8 for i in (0, 2)) for row in t0))

        selection = self.colour_selection()
        with native_transport(selection) as (receipt, plate, native):
            self.assertTrue(plate.colour_pair_tower_qualified)
            for reverse, tower in ((False, None), (False, {"x": 55, "y": 60}),
                                   (True, {"x": 215, "y": 60})):
                models, intent, sides = self.colour_pair_fixture(reverse)
                extra = {"prime_tower": tower} if tower else {}
                resp = self.client.post("/api/printing/slicer/cura-preview/", {
                    **selection, "plate_objects": models, "brush": intent, **extra,
                }, content_type="application/json")
                self.assertEqual(resp.status_code, 200, resp.content[:500])
                preview = resp.json()["preview"]
                counts = preview["cura_painted_model_tool_wall_moves"]
                self.assertEqual(len(counts), 2)
                self.assertTrue(all(min(row) > 100 for row in counts))
                check_regions(preview, plate, sides)
                if tower:
                    self.assertTrue(all(count > 100 for count in preview["cura_prime_tower_evidence"]))
                else:
                    self.assertNotIn("cura_prime_tower_evidence", preview)
                job_id = self.create_and_start(plate_objects=models, brush=intent, source_receipt=receipt,
                                               cura_selection=selection, **extra)
                self.assertEqual(process_queued_job(job_id)["status"], "completed")
                output = self.assert_library_roundtrip(job_id)
                self.assertEqual(output.metadata["cura_brush_recipe"], intent)
                self.assertEqual(output.metadata["cura_source_receipt"], receipt)
                self.assertEqual(output.metadata["cura_recipe"].get("prime_tower"), tower)
                with output.file.storage.open(output.file.name, "rb") as archived:
                    self.assertEqual(archived.read(), native[-1])
                # Cura can split/sort colour paths differently between runs.
                # Verify spatial intent on both runs; only Library storage
                # must preserve a specific native result byte-for-byte.
                queued_preview = generated_preview(native[-1].decode("utf-8"))
                _normalize_cura_tool_offsets(queued_preview, [list(row) for row in plate.tool_offsets])
                check_regions(queued_preview, plate, sides)
                if tower:
                    _, region = native_prime_tower(plate, tower, ())
                    tower_paths = [row for row in queued_preview["segments"] if row[5] == "PRIME-TOWER"]
                    self.assertEqual({row[7] for row in tower_paths}, {0, 1})
                    self.assertTrue(all(region[0] - .3 <= row[i] <= region[2] + .3
                                        for row in tower_paths for i in (0, 2)))
                    self.assertTrue(all(region[1] - .3 <= row[i] <= region[3] + .3
                                        for row in tower_paths for i in (1, 3)))

                print(f"Signed S5 colour witnesses, flip={reverse}, tower={tower}: {counts}")

            # A forged location passes the HTTP shape check but must fail
            # native placement rather than silently moving or omitting the tower.
            blocked = self.client.post("/api/printing/slicer/cura-preview/", {
                **selection, "plate_objects": models, "brush": intent,
                "prime_tower": {"x": 105, "y": 110},
            }, content_type="application/json")
            self.assertEqual(blocked.status_code, 422, blocked.content)
            self.assertIn("Move the Cura prime tower", blocked.json()["error"])

    @patch("core.slicer_cura_preview_api._approved_plate", return_value=(
        RECEIPT, dict(BED, tools=2, colour_brush=True, colour_tower=True, colour_support=True, tower_width_mm=40)))
    @patch("core.slicer_cura_preview_api._preview_on_worker")
    def test_colour_scope_rejects_unmapped_swatches_mixed_modes_and_changed_tower(self, worker, plate):
        recipe = self.colour_selection()
        model = self.colour_fixture()
        colour = {"mode": "colour", "auto_supports": False, "swatches": [{"slot": 0, "tool": 1}]}
        colour_support = dict(colour, mode="colour+support")
        supported = self.colour_fixture(variant="enforcer")
        position = {"x": 55, "y": 60}
        cases = [
            {"brush": dict(colour, swatches=[{"slot": 0, "tool": 0}])},
            {"brush": dict(colour, mode="colour+seam")},
            {"plate_objects": [supported], "brush": colour_support, "prime_tower": position},
            {"plate_objects": [supported], "brush": colour_support,
             "cura_selection": dict(recipe, material_2="materials/eryone_pla.xml.fdm_material")},
            {"tool_assignments": [{"instance_id": model["instance_id"], "tool": 1}]},
        ]
        for changed in cases:
            with self.subTest(changed=changed):
                response = self.client.post(JOBS, self.payload(**{
                    "plate_objects": [model], "brush": colour, "cura_selection": recipe, **changed,
                }), content_type="application/json")
                self.assertEqual(response.status_code, 400, response.content)
        self.assertFalse(SliceJob.objects.exists())
        job_id = self.create_and_start(plate_objects=[model], cura_selection=recipe,
                                       brush=colour, prime_tower=position)
        row = SliceJob.objects.get(pk=job_id)
        row.settings["cura_offline"]["prime_tower"]["y"] = 75
        row.save(update_fields=["settings"])
        self.assertEqual(process_queued_job(job_id)["status"], "failed")
        row.refresh_from_db()
        self.assertIsNone(row.output_asset_id)
        worker.assert_not_called()

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_s5_colour_tower_and_support_jobs_reopen_in_nozzle_coordinates(self):
        from core.slicer_preview import generated_preview
        from scripts.check_cura_colour_preview import PLACEMENT

        recipe = self.colour_selection()
        with native_transport(recipe) as (receipt, plate, native_output):
            cx = plate.width / 2 + PLACEMENT["x_mm"]
            cy = plate.depth / 2 + PLACEMENT["y_mm"]
            self.assertTrue(plate.colour_support_tower_qualified)
            for variant, extra in ((None, {"prime_tower": {"x": 55, "y": 60}}),
                                   ("enforcer", {"prime_tower": {"x": 55, "y": 60}}),
                                   ("blocker", {"prime_tower": {"x": 215, "y": 60}}),
                                   ("enforcer", {}), ("blocker", {})):
                with self.subTest(variant=variant):
                    intent = {"mode": "colour" if variant is None else "colour+support",
                              "auto_supports": variant == "blocker",
                              "swatches": [{"slot": 0, "tool": 1}]}
                    job_id = self.create_and_start(plate_objects=[self.colour_fixture(variant=variant)],
                                                   brush=intent, cura_selection=recipe, **extra)
                    self.assertEqual(process_queued_job(job_id)["status"], "completed")
                    asset = self.assert_library_roundtrip(job_id)
                    self.assertEqual(asset.metadata["cura_source_receipt"], receipt)
                    self.assertEqual(asset.metadata["cura_brush_recipe"], intent)
                    self.assertIs(asset.metadata["printer_submission_verified"], False)
                    self.assertEqual(asset.metadata["cura_visualisation"]["tool_offsets"], [[0, 0], [22, 0]])
                    with asset.file.storage.open(asset.file.name, "rb") as saved:
                        self.assertEqual(saved.read(), native_output[-1])
                    raw = generated_preview(native_output[-1].decode())
                    self.assertTrue(raw["complete"])
                    self.assertFalse(raw["sampled"])
                    support = [row for row in raw["segments"] if row[5].startswith("SUPPORT")]
                    if variant == "enforcer":
                        self.assertGreater(len(support), 100)
                        self.assertTrue(all(row[7] == 0 and 0 < row[4] <= 8.2 for row in support))
                    else:
                        self.assertEqual(support, [])
                    self.assertEqual(b";TYPE:PRIME-TOWER" in native_output[-1], bool(extra))

                    url = f"/api/files/{asset.pk}/gcode/"
                    analysis = self.client.get(url + "inspect/").json()["analysis"]
                    overview = analysis["slicer_preview"]
                    walls = [row for row in overview["segments"] if row[5] == "WALL-OUTER" and row[7] == 1]
                    self.assertGreater(len(walls), 50)
                    z = walls[len(walls) // 2][4]
                    exact = self.client.get(url + "layer/", {"z": z}).json()
                    params = {"zs": z, "overview": "1", "direct": "1"}
                    batch = self.client.get(url + "layers/", params).json()["layers"][0]
                    self.assertEqual(self.client.get(url + "layers/", params).json()["layers"][0], batch)
                    for view in (overview, exact, batch):
                        walls = [row for row in view["segments"] if row[5] == "WALL-OUTER" and row[7] == 1]
                        self.assertTrue(walls)
                        self.assertTrue(all(cx + 5 <= row[i] <= cx + 11 for row in walls for i in (0, 2)))
                        self.assertTrue(all(abs(row[i] - cy) <= 11 for row in walls for i in (1, 3)))

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_loopback_checks_distinct_tokens_and_current_receipt(self):
        from core import slicer_engine_installer_client as installer
        from core.slicer_cura_preview_contract import PREVIEW_PATH, PREVIEW_SCOPE

        with native_transport(SELECTION) as (receipt, _plate, output), requests.Session() as session:
            session.trust_env = False
            installer_origin, installer_token = installer._connection()
            worker_origin = os.environ["MAKERVAULT_SLICER_WORKER_URL"]
            worker_token = os.environ["MAKERVAULT_SLICER_WORKER_TOKEN"]
            placement = {"engine": "cura", "action": "placement",
                         "version": SELECTION["version"], "machine": SELECTION["machine"]}
            result = session.post(installer_origin + "/cura-profiles", json=placement,
                                  headers={"Authorization": f"Bearer {worker_token}"}, timeout=5)
            self.assertEqual(result.status_code, 403)
            result = session.post(installer_origin + "/cura-profiles", json=placement,
                                  headers={"Authorization": f"Bearer {installer_token}"}, timeout=5)
            self.assertEqual(result.status_code, 200, result.content)
            self.assertEqual(result.json()["source_receipt_sha256"], receipt)
            result = session.post(worker_origin + PREVIEW_PATH, json={},
                                  headers={"Authorization": f"Bearer {installer_token}"}, timeout=5)
            self.assertEqual(result.status_code, 403)
            self.assertNotIn("gcode", result.json())
            stale_receipt = "0" * 64 if receipt != "0" * 64 else "1" * 64
            stale = {**SELECTION, "scope": PREVIEW_SCOPE, "receipt": stale_receipt,
                     "model": base64.b64encode(self.raw).decode("ascii")}
            result = session.post(worker_origin + PREVIEW_PATH, json=stale,
                                  headers={"Authorization": f"Bearer {worker_token}"}, timeout=10)
            self.assertEqual(result.status_code, 422, result.content)
            self.assertNotIn("gcode", result.json())
            self.assertEqual(output, [])

    def test_prime_tower_controls_are_fixed_two_tool_native_literals(self):
        from core.slicer_cura_preview_contract import preview_tower_position

        x_y = {"x": 55, "y": 60}
        self.assertEqual(preview_tower_position(dict(x_y, tools=[{}, {}])), x_y)
        controls = [{"min_volume_mm3": 0, "wipe_inactive_nozzle": False}, {}]
        self.assertEqual(preview_tower_position(dict(x_y, tools=controls)), dict(x_y, tools=controls))
        for bad in (None, {}, [{}], [{}, {}, {}], [{"min_volume_mm3": True}, {}],
                    [{"min_volume_mm3": float("inf")}, {}], [{"min_volume_mm3": 253}, {}],
                    [{}, {"wipe_inactive_nozzle": 0}], [{"flush_into_tool": 1}, {}]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                preview_tower_position(dict(x_y, tools=bad))

    @tag("signed_cura_workbench_controls", "signed_cura_workbench_strength")
    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_signed_s5_prime_tower_controls_change_native_toolpaths(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from scripts.check_cura_multimodel_preview import tower_tool_witness
        from scripts.check_cura_positive_modifier import _box_stl

        recipe = self.colour_selection()
        self.raw = bytes(_box_stl((0, 0, 5), (20, 20, 10)))
        model = self.make_asset(self.owner, "two-tool-native-tower.stl")
        rows = [dict(self.item(model, x), y_mm=12, rotation_deg=0, scale_percent=100) for x in (-43, 43)]
        plan = [{"instance_id": row["instance_id"], "tool": tool} for tool, row in enumerate(rows)]
        position = {"x": 55, "y": 60}
        with native_transport(recipe) as (receipt, plate, native), TemporaryDirectory() as tmp:
            path = Path(tmp) / "slice.gcode"

            def preview(tower, expected=200):
                response = self.client.post("/api/printing/slicer/cura-preview/", {
                    **recipe, "plate_objects": rows, "tool_assignments": plan, "prime_tower": tower,
                }, content_type="application/json")
                self.assertEqual(response.status_code, expected, response.content[:600])
                if expected != 200:
                    self.assertNotIn("preview", response.json())
                    self.assertIn("lower minimum volume", response.json()["error"])
                    return
                self.assertGreater(min(response.json()["preview"]["cura_prime_tower_evidence"]), 100)
                path.write_bytes(native[-1])
                return tower_tool_witness(path, plate, position)

            baseline, walls, moves = preview(position)
            for tool in (0, 1):
                selected = [{}, {}]
                selected[tool] = {"wipe_inactive_nozzle": False}
                observed, observed_walls, observed_moves = preview(dict(position, tools=selected))
                self.assertEqual(observed, baseline)
                self.assertEqual(observed_walls, walls)
                self.assertEqual(set(key[0] for key in moves - observed_moves), {1 - tool})
                self.assertGreater(sum((moves - observed_moves).values()), 40)
                self.assertFalse(observed_moves - moves)

                selected[tool] = {"min_volume_mm3": 12}
                changed, same_walls, _ = preview(dict(position, tools=selected))
                self.assertEqual(same_walls, walls)
                self.assertGreater(changed[tool], 1.5 * baseline[tool])
                self.assertGreater(changed[1-tool], 50)

            too_large = dict(position, tools=[{"min_volume_mm3": 35}, {}])
            preview(too_large, 422)
            failed = self.create_and_start(cura_selection=recipe, source_receipt=receipt, plate_objects=rows,
                                           tool_assignments=plan, prime_tower=too_large)
            self.assertEqual(process_queued_job(failed)["status"], "failed")
            self.assertIsNone(SliceJob.objects.get(pk=failed).output_asset_id)

            tower = dict(position, tools=[{"min_volume_mm3": 12}, {"wipe_inactive_nozzle": False}])
            preview(tower)
            expected_bytes = native[-1]
            job_id = self.create_and_start(cura_selection=recipe, source_receipt=receipt, plate_objects=rows,
                                           tool_assignments=plan, prime_tower=tower)
            self.assertEqual(process_queued_job(job_id)["status"], "completed")
            asset = self.assert_library_roundtrip(job_id)
            self.assertEqual(asset.metadata["cura_recipe"]["prime_tower"], tower)
            with asset.file.storage.open(asset.file.name, "rb") as saved:
                archived = saved.read()
            self.assertEqual(archived, native[-1])
            # Cura puts a per-invocation UUID in the G-code comments.
            def without_uuid(raw):
                return [line for line in raw.splitlines() if not line.startswith(b";SLICE_UUID:")]
            self.assertEqual(without_uuid(archived), without_uuid(expected_bytes))

            painted = self.colour_fixture()
            intent = {"mode": "colour", "auto_supports": False, "swatches": [{"slot": 0, "tool": 1}]}
            painted_job = self.create_and_start(cura_selection=recipe, source_receipt=receipt,
                plate_objects=[painted], brush=intent, prime_tower=tower)
            self.assertEqual(process_queued_job(painted_job)["status"], "completed")
            self.assertEqual(self.assert_library_roundtrip(painted_job).metadata["cura_recipe"]["prime_tower"], tower)
        self.assertFalse(PrinterGcodeSubmission.objects.exists())

    def native_roundtrip(self, recipe, dual=False, tower=None):
        with native_transport(recipe) as (receipt, plate, native_output):
            parts = [self.item(self.asset, -45), self.item(self.make_asset(self.owner, "second.stl"), 45)]
            assignments = [{"tool": index, "instance_id": part["instance_id"]} for index, part in enumerate(parts)]
            job_id = self.create_and_start(plate_objects=parts, cura_selection=recipe,
                                           **({"tool_assignments": assignments[::-1]} if dual else {}),
                                           **({"prime_tower": tower} if tower else {}))
            self.assertEqual(process_queued_job(job_id)["status"], "completed")
        asset = self.assert_library_roundtrip(job_id)
        self.assertEqual(asset.metadata["cura_source_receipt"], receipt)
        with asset.file.storage.open(asset.file.name, "rb") as saved:
            generated = saved.read()
            self.assertIn(b";MESH:input", generated)
            self.assertIn(b";MESH:model_1", generated)
        stats = self.client.get(f"/api/files/{asset.pk}/gcode/inspect/").json()["analysis"]["slicer_preview"]
        for key in ("estimated_time_seconds", "filament_mm", "filament_cm3", "filament_g"):
            self.assertGreater(stats[key], 0, key)
        if dual:
            self.assertEqual(generated, native_output[0])
            if tower:
                self.assertIn(b";TYPE:PRIME-TOWER", generated)
                self.assertEqual(asset.metadata["cura_recipe"]["prime_tower"], tower)
            self.assertEqual(asset.metadata["cura_visualisation"]["tool_offsets"],
                             [list(offset) for offset in plate.tool_offsets])
            url = f"/api/files/{asset.pk}/gcode/"
            inspection = self.client.get(url + "inspect/").json()
            self.assertIs(inspection["cura_offline"], True)
            summary = inspection["analysis"]["slicer_preview"]
            self.assertEqual(summary["signed_bed_size_mm"], [plate.width, plate.depth])
            layer = summary["layers"][3]
            exact = self.client.get(url + "layer/", {"z": layer}).json()
            batch_url = url + "layers/"
            batch_args = {"zs": layer, "overview": "1", "direct": "1"}
            # Also reopen from cache: offsets must not be applied twice.
            batch = self.client.get(batch_url, batch_args).json()["layers"][0]
            cached = self.client.get(batch_url, batch_args).json()["layers"][0]
            self.assertEqual(batch, cached)
            for view in (summary, exact, batch):
                for tool, x in ((0, plate.width / 2 - 45), (1, plate.width / 2 + 45)):
                    walls = [r for r in view["segments"] if r[5] == "WALL-OUTER" and r[7] == tool]
                    self.assertTrue(walls)
                    self.assertTrue(all(abs(row[i] - x) < 13 for row in walls for i in (0, 2)))
            revision = self.client.post(f"/api/files/{asset.pk}/versions/", {
                "file": ContentFile(GCODE, name="edited.gcode"), "version": "edited",
            })
            self.assertEqual(revision.status_code, 409)
