"""Standard Cura SliceJob, private Library and printer admission regressions."""
import base64
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
from threading import Thread
from unittest import skipUnless
from unittest.mock import MagicMock, patch
import uuid

import requests

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import TestCase

from core.models import CuraRuntimeGate, FileAsset, Printer, PrinterGcodeSubmission, SliceJob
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
        # Library reopens even when the originating installer runtime is gone.
        plate.side_effect = ValueError("Removed")
        plate.reset_mock()
        asset = self.assert_library_roundtrip(job_id)
        plate.assert_not_called()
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
    def test_real_signed_queue_and_library_over_authenticated_loopback_http(self):
        self.native_roundtrip(SELECTION)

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
        from scripts.check_cura_positive_modifier import CENTER, _box_stl, _inside_length

        self.raw = _box_stl((0, 0, 6), (42, 32, 12))
        model = dict(self.item(self.make_asset(self.owner, "regional-box.stl"), CENTER[0]), y_mm=CENTER[1])
        cutter = self.volume("negative", CENTER[0] + 8, CENTER[1])
        infill = self.volume("modifier", CENTER[0] + 8, CENTER[1], width=18, depth=18, height=7,
                             settings={"sparse_infill_density": 80})
        for machine in ("creality_ender3", "creality_ender3v2neo"):
            with self.subTest(machine=machine), self.native_transport(dict(SELECTION, machine=machine)) as (
                    receipt, plate, _native_output):
                recipe = dict(SELECTION, machine=machine)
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
        from core.slicer_preview import generated_preview
        from scripts.check_cura_brush_preview import POSITION

        for machine in ("creality_ender3", "creality_ender3v2neo"):
            recipe = dict(SELECTION, machine=machine)
            with self.subTest(machine=machine), self.native_transport(recipe) as (receipt, plate, _output):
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
                    self.assertGreater(len(starts), 85)
                    threshold = plate.width / 2 + POSITION["x_mm"] - 8
                    counts[label] = sum(x < threshold for x in starts.values()) / len(starts)
                self.assertGreater(counts["left"], 0.85)
                self.assertLess(counts["right"], 0.15)
                self.assertGreater(counts["blocked"], 0.85)
                self.assertGreater(len(support_paths["left"]), 100)
                self.assertEqual(sorted(support_paths["left"]), sorted(support_paths["right"]))
                self.assertEqual(support_paths["blocked"], [])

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
        with self.native_transport(recipe) as (receipt, plate, native_output):
            cx = plate.width / 2 + PLACEMENT["x_mm"]
            cy = plate.depth / 2 + PLACEMENT["y_mm"]
            for variant, extra in ((None, {"prime_tower": {"x": 55, "y": 60}}),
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

    @staticmethod
    @contextmanager
    def loopback(handler):
        # These test-only listeners cannot reach a deployment or expose
        # worker/installer operations beyond the handler's explicit surface.
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
            thread.start()
            try:
                yield f"http://127.0.0.1:{server.server_address[1]}"
            finally:
                server.shutdown()
                thread.join(timeout=5)

    @contextmanager
    def native_transport(self, recipe):
        from core import slicer_engine_installer_client as installer
        from core.slicer_cura_preview_contract import PREVIEW_PATH
        from slicer_worker import combined_service, cura_preview_service as worker
        from slicer_worker import engine_installer_service, service
        from slicer_worker.cura_placed_plate import signed_cura_plate
        from slicer_worker.cura_version_store import read_qualified_cura_version

        store = Path(os.environ["MAKERVAULT_CURA_TEST_STORE"])
        runtime, qualification = read_qualified_cura_version(store, recipe["version"])
        receipt = qualification["source_receipt_sha256"]
        plate = signed_cura_plate(runtime, recipe["version"], recipe["machine"], receipt=receipt)
        native_output = []

        class PreviewOnlyHandler(service.Handler):
            def do_GET(self):
                if self.path == "/health":
                    return self._json(200, {"ready": False, "engines": {}})
                return self._json(404, {"error": "Not found."})

            def do_POST(self):
                if self.path == PREVIEW_PATH:
                    return super().do_POST()
                return self._json(404, {"error": "Not found."})

            def _json(self, status, data):
                if status == 200 and self.path == PREVIEW_PATH:
                    native_output.append(base64.b64decode(data["gcode"], validate=True))
                return super()._json(status, data)

        class ProfileOnlyHandler(engine_installer_service.Handler):
            def do_GET(self):
                return self.respond(404, {"error": "Not found."})

            def do_POST(self):
                if self.path == "/cura-profiles":
                    return super().do_POST()
                return self.respond(404, {"error": "Not found."})

        worker_token, installer_token = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        digest = "sha256:" + "c" * 64
        with (patch.object(combined_service, "INSTALLER_UID", os.geteuid()),
              patch.object(worker, "ENGINE_STORE", store.parent),
              patch.object(worker, "WORKER_UID", os.geteuid()),
              patch.object(service, "CURA_PREVIEW_SANDBOXED", True),
              patch.object(engine_installer_service, "STORE", store.parent),
              patch.object(engine_installer_service, "TOKEN", installer_token),
              patch("core.tasks.warm_gcode_preview_task.delay"),
              self.loopback(ProfileOnlyHandler) as installer_origin,
              self.loopback(PreviewOnlyHandler) as worker_origin,
              patch.object(installer, "_connection", return_value=(installer_origin, installer_token)),
              patch.dict(os.environ, {
                  "MAKERVAULT_SLICER_WORKER_URL": worker_origin,
                  "MAKERVAULT_SLICER_WORKER_TOKEN": worker_token,
                  "SLICER_WORKER_TOKEN": worker_token,
                  "MAKERVAULT_SLICER_WORKER_IMAGE": digest,
                  "MAKERVAULT_SLICER_ENGINE_IMAGE_DIGEST": digest,
                  "MAKERVAULT_SLICER_INSTALLER_URL": "",
                  "MAKERVAULT_SLICER_ENGINES_JSON": "",
              })):
            yield receipt, plate, native_output

    @skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
    def test_real_loopback_checks_distinct_tokens_and_current_receipt(self):
        from core import slicer_engine_installer_client as installer
        from core.slicer_cura_preview_contract import PREVIEW_PATH, PREVIEW_SCOPE

        with self.native_transport(SELECTION) as (receipt, _plate, output), requests.Session() as session:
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

    def native_roundtrip(self, recipe, dual=False, tower=None):
        with self.native_transport(recipe) as (receipt, plate, native_output):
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
        if dual:
            self.assertEqual(generated, native_output[0])
            if tower:
                self.assertIn(b";TYPE:PRIME-TOWER", generated)
                self.assertEqual(asset.metadata["cura_recipe"]["prime_tower"], tower)
            self.assertEqual(asset.metadata["cura_visualisation"]["tool_offsets"], [[0, 0], [22, 0]])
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
