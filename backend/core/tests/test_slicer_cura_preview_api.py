"""The experimental Cura path never grants active-engine or printer access."""
import base64
from hashlib import sha256
from pathlib import Path
import struct
import json
from unittest.mock import MagicMock, patch
import uuid

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import SimpleTestCase, TestCase

from core.models import FileAsset, SliceJob
from core.slicer_cura_preview_api import MAX_MODEL_BYTES, _prepared_brush, _preview_on_worker
from core.slicer_plate_3mf import MAX_SOURCE_TOTAL


SELECTION = {
    "version": "5.14.0", "machine": "creality_ender3",
    "quality": "quality/creality/base/base_global_super.inst.cfg",
    "material": "materials/eryone_pla.xml.fdm_material",
}
STL = b"fixture-stl"


class CuraPreviewApiTests(TestCase):
    endpoint = "/api/printing/slicer/cura-preview/"

    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.admin = User.objects.create_superuser(username="staging-admin")
        cls.other = User.objects.create_user(username="other")
        cls.asset = FileAsset.objects.create(
            owner=cls.admin, name="fixture.stl", category="mesh", file="source.stl")
        cls.private = FileAsset.objects.create(
            owner=cls.other, name="private.stl", category="mesh", file="private.stl")

    def post(self, asset=None, **changes):
        payload = dict(SELECTION, asset_id=str((asset or self.asset).pk))
        payload.update(changes)
        return self.client.post(self.endpoint, payload, content_type="application/json")

    def test_painted_stl_errors_distinguish_size_and_missing_file_from_ownership(self):
        bed = {"brush_modes": ["support"]}
        brush = {"mode": "support", "auto_supports": False}
        with patch.object(self.asset.file.storage, "size", return_value=MAX_SOURCE_TOTAL + 1) as size:
            with self.assertRaisesMessage(ValueError, "STL saved in your MakerVault Files"):
                _prepared_brush(self.admin, [{"asset_id": str(self.private.pk)}], bed, brush)
            size.assert_not_called()
            with self.assertRaisesMessage(ValueError, "128 MiB source file limit"):
                _prepared_brush(self.admin, [{"asset_id": str(self.asset.pk)}], bed, brush)
            size.assert_called_once()
        for side_effect, message in (
            (None, "The saved STL is empty"),
            (FileNotFoundError, "MakerVault cannot find the saved STL"),
        ):
            with self.subTest(message=message), patch.object(
                self.asset.file.storage, "size", return_value=0, side_effect=side_effect,
            ):
                with self.assertRaisesMessage(ValueError, message):
                    _prepared_brush(self.admin, [{"asset_id": str(self.asset.pk)}], bed, brush)

    def test_painted_stl_above_old_byte_limit_uses_shared_memory_admission(self):
        bed = {"brush_modes": ["support"]}
        item = {"asset_id": str(self.asset.pk)}
        brush = {"mode": "support", "auto_supports": False}
        with patch.object(self.asset.file.storage, "size", return_value=MAX_MODEL_BYTES + 1), \
                patch("core.slicer_resource_budget.input_model_budget", return_value=MAX_MODEL_BYTES * 2), \
                patch("core.slicer_resource_budget.source_input_budget", return_value=MAX_SOURCE_TOTAL) as budget, \
                patch("core.slicer_paint_assets.expand_painted_item", side_effect=ValueError("Paint preparation reached")):
            with self.assertRaisesMessage(ValueError, "Paint preparation reached"):
                _prepared_brush(self.admin, [item], bed, brush)
            budget.assert_called_once_with(upper_cap=MAX_SOURCE_TOTAL)
        with patch.object(self.asset.file.storage, "size", return_value=MAX_MODEL_BYTES + 1), \
                patch("core.slicer_resource_budget.input_model_budget", return_value=MAX_MODEL_BYTES), \
                patch("core.slicer_cura_preview_api._read_owned_file") as read:
            with self.assertRaisesMessage(ValueError, "current slicing memory budget"):
                _prepared_brush(self.admin, [item], bed, brush)
            read.assert_not_called()

    @patch("core.slicer_cura_preview_api.installer_request")
    def test_nozzle_listing_is_opt_in_bounded_and_checks_installer_identity(self, installer):
        url = "/api/printing/slicer/cura-preview/nozzles/"
        recipe = dict(SELECTION)
        payload = dict(recipe, source_receipt="a" * 64)
        option = {"variant_path": "variants/vendor/nozzle.inst.cfg", "variant_quality_path": "quality/tool.inst.cfg"}
        option["nozzle"] = {"resource": option["variant_path"], "sha256": "b" * 64, "diameter_mm": .6,
                            "tool_quality_resource": option["variant_quality_path"], "tool_quality_sha256": "c" * 64}
        option["process_defaults"] = {"layer_height": .2, "outer_wall_width_percent": 100}
        good = {"engine": "cura", "status": "preview_only", "selection": recipe,
                "source_receipt_sha256": "a" * 64, "options": [option]}
        installer.return_value = good
        self.client.force_login(self.admin)
        with patch.dict("os.environ", {"MAKERVAULT_CURA_PREVIEW_SLICING": "1", "MAKERVAULT_CURA_OFFLINE_JOBS": "0"}):
            self.assertEqual(self.client.post(url, payload, content_type="application/json").status_code, 404)
        installer.assert_not_called()
        with patch.dict("os.environ", {"MAKERVAULT_CURA_PREVIEW_SLICING": "1", "MAKERVAULT_CURA_OFFLINE_JOBS": "1"}):
            for bad in (dict(payload, source_receipt="bad"), dict(payload, nozzle_mm=.6)):
                self.assertEqual(self.client.post(url, bad, content_type="application/json").status_code, 400)
            installer.assert_not_called()
            response = self.client.post(url, payload, content_type="application/json")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Cache-Control"], "no-store")
            self.assertEqual(response.json()["nozzle_options"], [option])
            for bad in ({"source_receipt_sha256": "d" * 64}, {"selection": {}}, {"options": [option] * 2},
                        {"options": [dict(option, nozzle=dict(option["nozzle"], sha256=None))]},
                        {"options": [dict(option, process_defaults={"layer_height": "0.2"})]},
                        {"options": [dict(option, process_defaults={"unknown": 1})]}):
                installer.return_value = good | bad
                self.assertEqual(self.client.post(url, payload, content_type="application/json").status_code, 422)

    @patch.dict("os.environ", {"MAKERVAULT_CURA_PREVIEW_SLICING": "1"})
    @patch("core.slicer_cura_preview_api._preview_on_worker")
    def test_user_and_asset_ownership_are_checked_before_execution(self, worker):
        self.client.force_login(self.other)
        self.assertEqual(self.post().status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.post(self.private).status_code, 404)
        self.assertEqual(self.post(asset_id=str(uuid.uuid4())).status_code, 404)
        self.assertEqual(self.post(quality="https://example.test/process").status_code, 400)
        self.assertEqual(self.post(receipt="a" * 64).status_code, 400)
        worker.assert_not_called()

    @patch.dict("os.environ", {"MAKERVAULT_CURA_PREVIEW_SLICING": "0"})
    def test_explicit_preview_off_even_for_admin(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.post().status_code, 404)

    @patch.dict("os.environ", {"MAKERVAULT_CURA_PREVIEW_SLICING": "1"})
    @patch("core.slicer_cura_preview_api._preview_on_worker")
    @patch("core.slicer_cura_preview_api._read_owned_file", return_value=STL)
    @patch("core.slicer_cura_preview_api.installer_request")
    def test_qualified_preview_never_persists_a_job_or_returns_gcode(self, installer, model, worker):
        self.client.force_login(self.admin)
        installer.return_value = {"status": "preview_only", "engine": "cura", "versions": [{
            "version": SELECTION["version"], "candidate_only": True,
            "status": "baseline_qualified", "source_receipt_sha256": "a" * 64,
        }]}
        worker.return_value = {"segment_count": 1, "segments": [[0, 0, 10, 10, .12, "WALL-OUTER"]]}
        response = self.post()
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json(), {"engine": "cura", "preview_only": True,
                                           "preview": worker.return_value})
        self.assertEqual(response["Cache-Control"], "no-store")
        worker.assert_called_once_with(SELECTION, "a" * 64, STL)
        installer.assert_called_once_with("POST", "/cura-profiles", {"action": "versions", "engine": "cura"})
        self.assertEqual(FileAsset.objects.count(), 2)
        self.assertFalse(SliceJob.objects.exists())


    @patch.dict("os.environ", {"MAKERVAULT_CURA_PREVIEW_SLICING": "1"})
    @patch("core.slicer_cura_preview_api.installer_request")
    def test_placement_discloses_only_bounded_signed_keepouts(self, installer):
        self.client.force_login(self.admin)
        identity = {key: SELECTION[key] for key in ("version", "machine")}
        bed = {"size_mm": [235, 235], "height_mm": 250, "center_origin": False,
               "exclusion_rects_mm": [[0, 0, 235, 9.5], [0, 225.5, 235, 235]]}
        installer.return_value = dict(identity, engine="cura", status="preview_only",
                                      source_receipt_sha256="a" * 64, bed=bed)
        endpoint = self.endpoint + "placement/"
        result = self.client.post(endpoint, identity, content_type="application/json")
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(result.json()["bed"]["exclusion_rects_mm"], bed["exclusion_rects_mm"])
        self.assertEqual(result.json()["source_receipt"], "a" * 64)
        self.assertEqual(result["Cache-Control"], "no-store")
        for invalid in ([[0, 0, 235, 236]], [[0, 0, True, 9]], [[0, 9, 235, 9]], [[0, 0, 1, 1]] * 33):
            bed["exclusion_rects_mm"] = invalid
            result = self.client.post(endpoint, identity, content_type="application/json")
            self.assertEqual(result.status_code, 422, result.content)

    @patch.dict("os.environ", {"MAKERVAULT_CURA_PREVIEW_SLICING": "1"})
    @patch("core.slicer_cura_preview_api.installer_request")
    def test_placement_requires_a_complete_signed_rounded_infill_capability(self, installer):
        from core.slicer_cura_preview_contract import CURA_INFILL_MODIFIER_SHAPES, CURA_NEGATIVE_CUTTER_SHAPES

        self.client.force_login(self.admin)
        identity = {key: SELECTION[key] for key in ("version", "machine")}
        bed = {"size_mm": [235, 235], "height_mm": 250, "center_origin": False,
               "negative_cutter_limit": 2, "negative_cutter_shapes": list(CURA_NEGATIVE_CUTTER_SHAPES),
               "infill_modifier": True, "infill_modifier_shapes": list(CURA_INFILL_MODIFIER_SHAPES),
               "rounded_cutters_infill": True}
        installer.return_value = dict(identity, engine="cura", status="preview_only",
                                      source_receipt_sha256="a" * 64, bed=bed)
        endpoint = self.endpoint + "placement/"
        result = self.client.post(endpoint, identity, content_type="application/json")
        self.assertEqual(result.status_code, 200, result.content)
        self.assertIs(result.json()["bed"]["rounded_cutters_infill"], True)
        self.assertEqual(result.json()["bed"]["infill_modifier_shapes"], list(CURA_INFILL_MODIFIER_SHAPES))
        installer.return_value["bed"] = dict(bed, infill_modifier_shapes=["box", "unsupported"])
        self.assertEqual(self.client.post(endpoint, identity, content_type="application/json").status_code, 422)
        for key in ("negative_cutter_shapes", "infill_modifier"):
            with self.subTest(key=key):
                installer.return_value["bed"] = {k: v for k, v in bed.items() if k != key}
                result = self.client.post(endpoint, identity, content_type="application/json")
                self.assertEqual(result.status_code, 422, result.content)
        installer.return_value["bed"] = dict(bed, rounded_cutters_infill=1)
        result = self.client.post(endpoint, identity, content_type="application/json")
        self.assertEqual(result.status_code, 422, result.content)

    @patch.dict("os.environ", {"MAKERVAULT_CURA_PREVIEW_SLICING": "1"})
    @patch("core.slicer_cura_preview_api.installer_request")
    def test_placement_requires_signed_seam_capability_for_rounded_cutters(self, installer):
        from core.slicer_cura_preview_contract import CURA_NEGATIVE_CUTTER_SHAPES

        self.client.force_login(self.admin)
        identity = {key: SELECTION[key] for key in ("version", "machine")}
        bed = {"size_mm": [235, 235], "height_mm": 250, "center_origin": False,
               "negative_cutter_limit": 2, "negative_cutter_shapes": list(CURA_NEGATIVE_CUTTER_SHAPES),
               "brush_modes": ["seam", "support"], "seam_cutters": True, "rounded_seam_cutters": True}
        installer.return_value = dict(identity, engine="cura", status="preview_only",
                                      source_receipt_sha256="a" * 64, bed=bed)
        endpoint = self.endpoint + "placement/"
        self.assertEqual(self.client.post(endpoint, identity, content_type="application/json").status_code, 200)
        for key in ("negative_cutter_shapes", "seam_cutters"):
            with self.subTest(key=key):
                installer.return_value["bed"] = {k: v for k, v in bed.items() if k != key}
                self.assertEqual(self.client.post(endpoint, identity, content_type="application/json").status_code, 422)

    @patch.dict("os.environ", {"MAKERVAULT_CURA_PREVIEW_SLICING": "1"})
    @patch("core.slicer_cura_preview_api.installer_request")
    def test_placement_requires_all_prerequisites_for_rounded_seam_with_infill(self, installer):
        from core.slicer_cura_preview_contract import CURA_NEGATIVE_CUTTER_SHAPES

        self.client.force_login(self.admin)
        identity = {key: SELECTION[key] for key in ("version", "machine")}
        bed = {"size_mm": [235, 235], "height_mm": 250, "center_origin": False,
               "negative_cutter_limit": 2, "negative_cutter_shapes": list(CURA_NEGATIVE_CUTTER_SHAPES),
               "brush_modes": ["seam", "support"], "seam_cutters": True, "rounded_seam_cutters": True,
               "infill_modifier": True, "rounded_cutters_infill": True, "seam_infill": True,
               "seam_cutters_infill": True, "rounded_seam_cutters_infill": True}
        installer.return_value = dict(identity, engine="cura", status="preview_only",
                                      source_receipt_sha256="a" * 64, bed=bed)
        endpoint = self.endpoint + "placement/"
        response = self.client.post(endpoint, identity, content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIs(response.json()["bed"]["rounded_seam_cutters_infill"], True)
        for key in ("rounded_seam_cutters", "rounded_cutters_infill", "seam_cutters_infill"):
            with self.subTest(key=key):
                installer.return_value["bed"] = {k: v for k, v in bed.items() if k != key}
                self.assertEqual(self.client.post(endpoint, identity, content_type="application/json").status_code, 422)

    def plate_payload(self, *items):
        return dict(SELECTION, plate_objects=list(items))

    def model(self, x, y, **changes):
        return dict({"asset_id": str(self.asset.pk), "instance_id": str(uuid.uuid4()),
                     "x_mm": x, "y_mm": y, "rotation_deg": 0,
                     "scale_percent": 100, "color": "#77aa99"}, **changes)

    @patch.dict("os.environ", {"MAKERVAULT_CURA_PREVIEW_SLICING": "1"})
    @patch("core.slicer_cura_preview_api._preview_on_worker")
    @patch("core.slicer_cura_preview_api._approved_plate")
    def test_prepared_plate_keeps_per_model_geometry_and_does_not_create_assets(self, plate, worker):
        plate.return_value = ("a" * 64, {"size_mm": [235., 235.], "height_mm": 250., "center_origin": False})
        fixture = Path(__file__).resolve().parents[3] / "slicer_worker/fixtures/tetrahedron.stl"
        self.asset.file.save("prepared-cura-fixture.stl", ContentFile(fixture.read_bytes()), save=True)
        self.client.force_login(self.admin)
        worker.return_value = {"segment_count": 2}
        response = self.client.post(self.endpoint, self.plate_payload(
            self.model(-50, -33), self.model(48, 37, rotation_deg=37, scale_percent=70),
        ), content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["bed"]["size_mm"], [235, 235])
        models = worker.call_args.args[2]
        self.assertEqual(len(models), 2)
        self.assertNotEqual(models[0], models[1])
        first, second = (struct.unpack_from("<12fH", model, 84)[3] for model in models)
        self.assertLess(first, 80)
        self.assertGreater(second, 150)
        self.assertEqual(FileAsset.objects.count(), 2)
        self.assertFalse(SliceJob.objects.exists())

    @patch.dict("os.environ", {"MAKERVAULT_CURA_PREVIEW_SLICING": "1"})
    @patch("core.slicer_cura_preview_api._preview_on_worker")
    @patch("core.slicer_cura_preview_api._approved_plate")
    def test_prepared_plate_does_not_ignore_unowned_or_painted_models(self, plate, worker):
        plate.return_value = ("a" * 64, {"size_mm": [235., 235.], "height_mm": 250., "center_origin": False})
        self.client.force_login(self.admin)
        for row in (self.model(0, 0, asset_id=str(self.private.pk)),
                    self.model(0, 0, paint_asset_id=str(uuid.uuid4())),
                    self.model(0, 0, z_mm=2)):
            response = self.client.post(self.endpoint, self.plate_payload(row),
                                        content_type="application/json")
            self.assertEqual(response.status_code, 422)
        worker.assert_not_called()

    @patch.dict("os.environ", {"MAKERVAULT_CURA_PREVIEW_SLICING": "1"})
    @patch("core.slicer_cura_preview_api._preview_on_worker")
    @patch("core.slicer_cura_preview_api._approved_plate")
    def test_negative_cutters_are_separate_from_owned_printable_models(self, plate, worker):
        bed = {"size_mm": [235, 235], "height_mm": 250, "center_origin": False,
               "negative_cutter_limit": 2}
        plate.return_value = ("a" * 64, bed)
        fixture = Path(__file__).resolve().parents[3] / "slicer_worker/fixtures/tetrahedron.stl"
        self.asset.file.save("cura-negative-preview.stl", ContentFile(fixture.read_bytes()), save=True)
        self.client.force_login(self.admin)
        worker.return_value = {"segment_count": 2, "cura_negative_cutter_count": 1}
        model = self.model(-35, -27)
        volume = dict(id=str(uuid.uuid4()), kind="negative", shape="box", width_mm=5, depth_mm=4,
                      height_mm=2, x_mm=-35, y_mm=-27, z_mm=3, settings={}, coordinate_space="world",
                      rotation_xyz_deg=[0, 0, 0], scale_xyz_percent=[100, 100, 100])
        payload = dict(self.plate_payload(model), negative_volumes=[volume])
        accepted = self.client.post(self.endpoint, payload, content_type="application/json")
        self.assertEqual(accepted.status_code, 200, accepted.content)
        self.assertEqual(accepted.json()["preview"]["cura_negative_cutter_count"], 1)
        self.assertEqual(len(worker.call_args.args[2]), 1)
        cutter, = worker.call_args.kwargs["cutters"]
        self.assertEqual(struct.unpack_from("<I", cutter, 80)[0], 12)
        first = struct.unpack_from("<12fH", cutter, 84)
        self.assertEqual(first[3:6], (80.0, 88.5, 2.0))
        self.assertFalse(SliceJob.objects.exists())
        self.assertEqual(FileAsset.objects.count(), 2)

        worker.reset_mock()
        for changed in ([], [volume, volume], [dict(volume, shape="torus")],
                        [dict(volume, kind="modifier", settings={"wall_loops": "3"})]):
            rejected = self.client.post(self.endpoint, dict(payload, negative_volumes=changed),
                                        content_type="application/json")
            self.assertEqual(rejected.status_code, 422, rejected.content)
        bed.pop("negative_cutter_limit")
        self.assertEqual(self.client.post(self.endpoint, payload, content_type="application/json").status_code, 422)
        worker.assert_not_called()

        bed["infill_modifier"] = True
        density = dict(volume, id=str(uuid.uuid4()), kind="modifier", settings={"sparse_infill_density": 60})
        infill = dict(self.plate_payload(model), infill_volume=density)
        worker.return_value = {"segment_count": 2, "cura_infill_modifier_density": 60}
        accepted = self.client.post(self.endpoint, infill, content_type="application/json")
        self.assertEqual(accepted.status_code, 200, accepted.content)
        self.assertEqual(accepted.json()["preview"]["cura_infill_modifier_density"], 60)
        geometry, percent = worker.call_args.kwargs["infill"]
        self.assertEqual((struct.unpack_from("<I", geometry, 80)[0], percent), (12, 60))
        torus = dict(infill, infill_volume=dict(density, shape="torus"))
        self.assertEqual(self.client.post(self.endpoint, torus, content_type="application/json").status_code, 422)
        from core.slicer_cura_preview_contract import CURA_INFILL_MODIFIER_SHAPES
        bed["infill_modifier_shapes"] = list(CURA_INFILL_MODIFIER_SHAPES)
        self.assertEqual(self.client.post(self.endpoint, torus, content_type="application/json").status_code, 200)
        self.assertEqual(struct.unpack_from("<I", worker.call_args.kwargs["infill"][0], 80)[0], 1024)
        worker.reset_mock()
        for settings in ({"wall_loops": 3}, {"sparse_infill_density": 0.02}, {"sparse_infill_density": 60, "wall_loops": 3}):
            bad = dict(infill, infill_volume=dict(density, settings=settings))
            denied = self.client.post(self.endpoint, bad, content_type="application/json")
            self.assertEqual(denied.status_code, 422)
            if "wall_loops" in settings:
                self.assertIn("Cura does not support regional wall loops", denied.json()["error"])
        worker.assert_not_called()
        mixed = dict(infill, negative_volumes=[volume])
        # A signed printer must advertise both volume roles independently.
        self.assertEqual(self.client.post(self.endpoint, mixed, content_type="application/json").status_code, 422)
        bed["negative_cutter_limit"] = 2
        duplicate = dict(mixed, infill_volume=dict(density, id=volume["id"]))
        self.assertEqual(self.client.post(self.endpoint, duplicate, content_type="application/json").status_code, 422)
        worker.assert_not_called()
        result = self.client.post(self.endpoint, mixed, content_type="application/json")
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(len(worker.call_args.kwargs["cutters"]), 1)
        self.assertEqual(worker.call_args.kwargs["infill"][1], 60)

    @patch.dict("os.environ", {"MAKERVAULT_CURA_PREVIEW_SLICING": "1"})
    @patch("core.slicer_cura_preview_api._preview_on_worker")
    @patch("core.slicer_cura_preview_api._approved_plate")
    def test_qualified_brush_regenerates_sidecars_from_owned_mask(self, plate, worker):
        from core.slicer_paint_assets import store_paint
        from core.tests.test_slicer_cura_brush_regions import CuraBrushRegionsTests
        from slicer_worker.cura_brush_sidecars import validate_cura_brush_pair

        probe = CuraBrushRegionsTests()
        probe.setUp()
        bed = {"size_mm": [235, 235], "height_mm": 250, "center_origin": False,
               "brush_modes": ["seam", "support"]}
        plate.return_value = ("a" * 64, bed)
        self.asset.file.save("cura-brush.stl", ContentFile(probe.source), save=True)
        self.client.force_login(self.admin)
        brush = probe.paint()
        owned = store_paint(self.admin, self.asset.pk, {"support_paint": brush})
        start = self.model(-23, -24, paint_asset_id=str(owned.pk))
        payload = dict(self.plate_payload(start), brush={"mode": "support", "auto_supports": True})
        worker.return_value = {"segment_count": 2, "cura_brush_modes": ["support"]}
        accepted = self.client.post(self.endpoint, payload, content_type="application/json")
        self.assertEqual(accepted.status_code, 200, accepted.content)
        stl, = worker.call_args.args[2]
        uv, png, mode, automatic = worker.call_args.kwargs["brush"]
        self.assertEqual((mode, automatic), ("support", True))
        self.assertEqual(validate_cura_brush_pair(stl, uv, png), "support")
        self.assertEqual(accepted.json()["preview"]["cura_brush_modes"], ["support"])
        self.assertFalse(SliceJob.objects.exists())
        self.assertEqual(FileAsset.objects.count(), 3)

        # Both brushes cover the same patch: neither channel may replace the other.
        combined_mask = store_paint(self.admin, self.asset.pk, {"support_paint": brush, "seam_paint": brush})
        combined = dict(self.plate_payload(dict(start, paint_asset_id=str(combined_mask.pk))),
                        brush={"mode": "seam+support", "auto_supports": True})
        worker.return_value = {"segment_count": 2, "cura_brush_modes": ["seam", "support"]}
        result = self.client.post(self.endpoint, combined, content_type="application/json")
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(result.json()["preview"]["cura_brush_modes"], ["seam", "support"])
        stl, = worker.call_args.args[2]
        uv, png, mode, automatic = worker.call_args.kwargs["brush"]
        self.assertEqual((mode, automatic), ("seam+support", True))
        self.assertEqual(validate_cura_brush_pair(stl, uv, png), "seam+support")
        self.assertFalse(SliceJob.objects.exists())

        worker.reset_mock()
        for change in (dict(brush={"mode": "seam+support", "auto_supports": True}),
                       dict(brush={"mode": "seam", "auto_supports": True}),
                       dict(brush={"mode": "support", "auto_supports": "true"}),
                       dict(brush={"mode": "support", "auto_supports": True, "png": "bytes"}),
                       dict(plate_objects=[dict(start, paint_asset_id=str(uuid.uuid4()))]),
                       dict(plate_objects=[dict(start, asset_id=str(self.private.pk))]),
                       dict(plate_objects=[self.model(0, 0, support_paint=brush, seam_paint=brush)])):
            bad = self.client.post(self.endpoint, dict(payload, **change), content_type="application/json")
            self.assertEqual(bad.status_code, 422, bad.content)
        worker.assert_not_called()

    @patch.dict("os.environ", {"MAKERVAULT_CURA_PREVIEW_SLICING": "1"})
    @patch("core.slicer_cura_preview_api._preview_on_worker")
    @patch("core.slicer_cura_preview_api._approved_plate")
    def test_colour_brush_uses_explicit_native_tools_not_swatch_colour_or_printer_bay(self, plate, worker):
        from core.tests.test_slicer_cura_brush_regions import CuraBrushRegionsTests
        from slicer_worker.cura_brush_sidecars import validate_cura_brush_pair

        probe = CuraBrushRegionsTests()
        probe.setUp()
        bed = {"size_mm": [330, 240], "height_mm": 300, "center_origin": False,
               "tools": 2, "colour_brush": True}
        plate.return_value = ("a" * 64, bed)
        self.asset.file.save("cura-colour.stl", ContentFile(probe.source), save=True)
        self.client.force_login(self.admin)
        paint = {**probe.paint(), "palette": [{"color": "#58b5e4", "label": "Imported preview colour",
                                             "printer_id": str(uuid.uuid4()), "slot_id": "untrusted", "slot_index": 0}]}
        model = self.model(-20, -24, colour_paint=paint)
        payload = dict(self.plate_payload(model), machine="ultimaker_s5", material_2=SELECTION["material"],
                       brush={"mode": "colour", "auto_supports": False, "swatches": [{"slot": 0, "tool": 1}]})
        worker.return_value = {"segment_count": 8, "cura_brush_modes": ["extruder"],
                               "cura_painted_tool_walls": [4, 4]}
        result = self.client.post(self.endpoint, payload, content_type="application/json")
        self.assertEqual(result.status_code, 200, result.content)
        stl, = worker.call_args.args[2]
        uv, png, mode, automatic = worker.call_args.kwargs["brush"]
        self.assertEqual((mode, automatic), ("extruder", False))
        self.assertEqual(validate_cura_brush_pair(stl, uv, png, colour=True), "extruder")
        self.assertEqual(result.json()["preview"]["cura_painted_tool_walls"], [4, 4])
        self.assertFalse(SliceJob.objects.exists())

        support = dict(payload, plate_objects=[dict(model, support_paint=probe.paint())],
                       brush=dict(payload["brush"], mode="colour+support", auto_supports=True))
        rejected = self.client.post(self.endpoint, support, content_type="application/json")
        self.assertEqual(rejected.status_code, 422, rejected.content)
        bed["colour_support"] = True
        worker.return_value = {"segment_count": 8, "cura_brush_modes": ["extruder", "support"]}
        allowed = self.client.post(self.endpoint, support, content_type="application/json")
        self.assertEqual(allowed.status_code, 200, allowed.content)
        stl, = worker.call_args.args[2]
        uv, png, mode, automatic = worker.call_args.kwargs["brush"]
        self.assertEqual((mode, automatic), ("extruder+support", True))
        self.assertEqual(validate_cura_brush_pair(stl, uv, png, colour=True), "extruder+support")
        self.assertEqual(allowed.json()["preview"]["cura_brush_modes"], ["extruder", "support"])

        worker.reset_mock()
        wrong_material = self.client.post(self.endpoint, dict(support, material_2="materials/other.xml.fdm_material"),
                                          content_type="application/json")
        self.assertEqual(wrong_material.status_code, 422, wrong_material.content)
        for swatches in ([], [{"slot": 0, "tool": 0}], [{"slot": 0, "tool": True}],
                         [{"slot": 0, "tool": 2}], [{"slot": 1, "tool": 1}]):
            denied = self.client.post(self.endpoint, dict(payload, brush=dict(payload["brush"], swatches=swatches)),
                                      content_type="application/json")
            self.assertEqual(denied.status_code, 422, denied.content)
        with_tower = dict(payload, prime_tower={"x": 60, "y": 60})
        mixed = self.client.post(self.endpoint, with_tower, content_type="application/json")
        self.assertEqual(mixed.status_code, 422, mixed.content)
        worker.assert_not_called()
        bed.update(tower_width_mm=40, colour_tower=True)
        allowed = self.client.post(self.endpoint, with_tower, content_type="application/json")
        self.assertEqual(allowed.status_code, 200, allowed.content)
        self.assertEqual(worker.call_args.args[0]["prime_tower"], {"x": 60, "y": 60})

    @patch.dict("os.environ", {"MAKERVAULT_CURA_PREVIEW_SLICING": "1"})
    @patch("core.slicer_cura_preview_api._preview_on_worker")
    @patch("core.slicer_cura_preview_api._approved_plate")
    def test_tower_intent_goes_only_to_the_qualified_preview_worker(self, plate, worker):
        bed = {"size_mm": [330, 240], "height_mm": 300, "center_origin": False,
               "tools": 2, "tower_width_mm": 40}
        plate.return_value = ("a" * 64, bed)
        fixture = Path(__file__).resolve().parents[3] / "slicer_worker/fixtures/tetrahedron.stl"
        self.asset.file.save("prepared-cura-tower.stl", ContentFile(fixture.read_bytes()), save=True)
        self.client.force_login(self.admin)
        worker.return_value = {"segment_count": 2, "cura_prime_tower_evidence": [51, 53]}
        items = [self.model(-50, -33), self.model(48, 37)]
        payload = dict(self.plate_payload(*items), machine="ultimaker_s5",
                       material_2="materials/generic_tough_pla.xml.fdm_material",
                       tool_assignments=[{"instance_id": row["instance_id"], "tool": i}
                                         for i, row in enumerate(items)],
                       prime_tower={"x": 140, "y": 90})
        good = self.client.post(self.endpoint, payload, content_type="application/json")
        self.assertEqual(good.status_code, 200, good.content)
        self.assertEqual(worker.call_args.args[0]["prime_tower"], payload["prime_tower"])
        self.assertEqual(good.json()["preview"]["cura_prime_tower_evidence"], [51, 53])
        self.assertFalse(SliceJob.objects.exists())
        self.assertEqual(FileAsset.objects.count(), 2)
        same = self.client.post(self.endpoint, dict(payload, material_2=payload["material"]),
                                content_type="application/json")
        self.assertEqual(same.status_code, 200, same.content)
        self.assertEqual(worker.call_args.args[0]["material_2"], payload["material"])
        self.assertEqual(worker.call_args.args[0]["tools"], [0, 1])
        worker.reset_mock()
        one_tool = dict(payload, tool_assignments=[
            {"instance_id": row["instance_id"], "tool": 1} for row in items])
        denied = self.client.post(self.endpoint, one_tool, content_type="application/json")
        self.assertEqual(denied.status_code, 422, denied.content)
        worker.assert_not_called()
        del one_tool["prime_tower"]
        allowed = self.client.post(self.endpoint, one_tool, content_type="application/json")
        self.assertEqual(allowed.status_code, 200, allowed.content)
        self.assertEqual(worker.call_args.args[0]["tools"], [1, 1])
        worker.reset_mock()
        for invalid in (None, {"x": 140, "y": False}):
            bad = self.client.post(self.endpoint, dict(payload, prime_tower=invalid),
                                   content_type="application/json")
            self.assertEqual(bad.status_code, 422, bad.content)
        bed.pop("tower_width_mm")
        unavailable = self.client.post(self.endpoint, payload, content_type="application/json")
        self.assertEqual(unavailable.status_code, 422, unavailable.content)
        worker.assert_not_called()


class CuraPreviewResultTests(SimpleTestCase):
    @patch("core.slicer_cura_preview_api.approved_worker_image")
    @patch("core.slicer_cura_preview_api.worker_settings", return_value=("http://worker", "a" * 40))
    @patch("core.slicer_cura_preview_api._session")
    def test_only_integrity_bound_preview_gcode_reaches_the_visualisation(self, session, worker, image):
        digest = "sha256:" + "f" * 64
        image.return_value = ("worker@" + digest, digest)
        response = MagicMock(status_code=200)
        connection = session.return_value.__enter__.return_value
        connection.post.return_value.__enter__.return_value = response
        gcode = b";TYPE:WALL-OUTER\nG1 X2 Y2 Z0.12 E1\n"
        data = dict(SELECTION, scope="cura-preview-v1", engine="cura", preview_only=True,
                    receipt="a" * 64, gcode_sha256=sha256(gcode).hexdigest(),
                    gcode=base64.b64encode(gcode).decode("ascii"))
        response.iter_content.return_value = [json.dumps(data).encode()]
        result = _preview_on_worker(SELECTION, "a" * 64, STL)
        self.assertEqual(result["feature_counts"], {"WALL-OUTER": 1})
        self.assertEqual(connection.post.call_args.args[0], "http://worker/v1/cura-preview")
        for change in ({"receipt": "b" * 64}, {"preview_only": False},
                       {"gcode_sha256": "d" * 64}, {"material": "materials/other.xml.fdm_material"}):
            response.iter_content.return_value = [json.dumps(dict(data, **change)).encode()]
            with self.assertRaises(ValueError):
                _preview_on_worker(SELECTION, "a" * 64, STL)


    @patch("core.slicer_cura_preview_api.approved_worker_image")
    @patch("core.slicer_cura_preview_api.worker_settings", return_value=("http://worker", "a" * 40))
    @patch("core.slicer_cura_preview_api._session")
    def test_worker_must_match_independently_verified_nozzle_hashes(self, session, worker, image):
        digest = "sha256:" + "f" * 64
        image.return_value = ("worker@" + digest, digest)
        response = MagicMock(status_code=200)
        connection = session.return_value.__enter__.return_value
        connection.post.return_value.__enter__.return_value = response
        recipe = dict(SELECTION, variant_path="variants/nozzle.inst.cfg", variant_quality_path="quality/tool.inst.cfg")
        nozzle = {"resource": recipe["variant_path"], "sha256": "b" * 64, "diameter_mm": .6,
                  "tool_quality_resource": recipe["variant_quality_path"], "tool_quality_sha256": "c" * 64}
        raw = b";TYPE:WALL-OUTER\nG1 X2 Y2 Z0.2 E1\n"
        data = dict(recipe, scope="cura-nozzle-placed-preview-v1", engine="cura", preview_only=True,
                    receipt="a" * 64, gcode_sha256=sha256(raw).hexdigest(),
                    gcode=base64.b64encode(raw).decode("ascii"))
        for changed in ({"sha256": "d" * 64}, {"tool_quality_sha256": "d" * 64}, {"diameter_mm": .4}):
            response.iter_content.return_value = [json.dumps(dict(data, nozzle=nozzle | changed)).encode()]
            with self.subTest(changed=changed), self.assertRaisesRegex(ValueError, "different signed nozzle recipe"):
                _preview_on_worker(recipe, "a" * 64, (STL,), expected_nozzle=nozzle, _return_gcode=True)
        response.iter_content.return_value = [json.dumps(dict(data, nozzle=nozzle)).encode()]
        self.assertEqual(_preview_on_worker(recipe, "a" * 64, (STL,), expected_nozzle=nozzle, _return_gcode=True).raw, raw)
        self.assertNotIn("expected_nozzle", connection.post.call_args.kwargs["json"])

    @patch("core.slicer_cura_preview_api.approved_worker_image")
    @patch("core.slicer_cura_preview_api.worker_settings", return_value=("http://worker", "a" * 40))
    @patch("core.slicer_cura_preview_api._session")
    def test_native_output_budget_reports_split_plate_instead_of_profile_error(self, session, worker, image):
        from core.slicer_cura_preview_api import CuraPlateRejected

        digest = "sha256:" + "f" * 64
        image.return_value = ("worker@" + digest, digest)
        response = session.return_value.__enter__.return_value.post.return_value.__enter__.return_value
        response.status_code = 422
        response.iter_content.return_value = [b'{"reason":"cura-output-budget"}']
        with self.assertRaisesRegex(CuraPlateRejected, "fewer models per plate"):
            _preview_on_worker(SELECTION, "a" * 64, STL)


    @patch("core.slicer_cura_preview_api.approved_worker_image")
    @patch("core.slicer_cura_preview_api.worker_settings", return_value=("http://worker", "a" * 40))
    @patch("core.slicer_cura_preview_api._session")
    def test_filament_diameter_rejection_is_not_reported_as_nozzle_failure(self, session, worker, image):
        from core.slicer_cura_preview_api import CuraPlateRejected

        digest = "sha256:" + "f" * 64
        image.return_value = ("worker@" + digest, digest)
        response = session.return_value.__enter__.return_value.post.return_value.__enter__.return_value
        response.status_code = 422
        response.iter_content.return_value = [b'{"reason":"cura-filament-diameter"}']
        with self.assertRaisesRegex(CuraPlateRejected, "filament profile.*separate from the nozzle"):
            _preview_on_worker(SELECTION, "a" * 64, STL)


class CuraDualEvidenceTests(SimpleTestCase):
    def test_colour_support_tower_uses_the_exact_single_or_pair_capability(self):
        from core.slicer_cura_preview_api import _check_cura_colour_brush_options

        selection = dict(SELECTION, material_2=SELECTION["material"], prime_tower={"x": 55, "y": 60})
        bed = {"tower_width_mm": 40, "colour_tower": True, "colour_pair": True,
               "colour_pair_tower": True, "colour_pair_support": True}
        for count in (1, 2):
            with self.assertRaisesRegex(ValueError, "prime tower"):
                _check_cura_colour_brush_options(selection, bed, "colour+support", model_count=count)
        single = dict(bed, colour_support_tower=True)
        _check_cura_colour_brush_options(selection, single, "colour+support")
        with self.assertRaisesRegex(ValueError, "prime tower"):
            _check_cura_colour_brush_options(selection, single, "colour+support", model_count=2)
        pair = dict(single, colour_pair_support_tower=True)
        _check_cura_colour_brush_options(selection, pair, "colour+support", model_count=2)
        with self.assertRaisesRegex(ValueError, "same signed material"):
            _check_cura_colour_brush_options(dict(selection, material_2="different"), pair,
                                             "colour+support", model_count=2)

    def test_larger_colour_and_support_requires_its_own_signed_limit(self):
        from core.slicer_cura_preview_api import _check_cura_colour_brush_options

        selection = dict(SELECTION, material_2=SELECTION["material"])
        older = {"colour_pair": True, "colour_pair_support": True, "multi_model_colour_limit": 12}
        _check_cura_colour_brush_options(selection, older, "colour+support", model_count=2)
        with self.assertRaisesRegex(ValueError, "this many models"):
            _check_cura_colour_brush_options(selection, older, "colour+support", model_count=3)
        bed = dict(older, multi_model_colour_support_limit=12)
        _check_cura_colour_brush_options(selection, bed, "colour+support", model_count=12)
        with self.assertRaises(ValueError):
            _check_cura_colour_brush_options(selection, bed, "colour+support", model_count=13)

    def test_preview_normalizes_verified_cura_offsets_and_keeps_model_order(self):
        from core.slicer_cura_preview_api import _apply_dual_preview_evidence
        model = {"segments": [[178, 150, 180, 154, .12, "WALL-OUTER", None, 1]]}
        data = {"placed_tool_offsets": [[0, 0], [22, 0]], "placed_tool_evidence": [
            {"tool": 1, "outer_wall_moves": 45}, {"tool": 0, "outer_wall_moves": 32},
        ]}
        _apply_dual_preview_evidence(model, data, [1, 0])
        self.assertEqual(model["segments"][0][:4], [200, 150, 202, 154])
        with self.assertRaises(ValueError):
            _apply_dual_preview_evidence(model, data, [0, 1])

    def test_assignments_are_keyed_by_current_instance_not_row_order(self):
        from core.slicer_cura_preview_api import _ordered_tool_assignments
        a, b = (str(uuid.uuid4()) for _ in range(2))
        items = [{"instance_id": a}, {"instance_id": b}]
        self.assertEqual(_ordered_tool_assignments(items, [{"instance_id": b, "tool": 0},
                                                               {"instance_id": a, "tool": 1}]), [1, 0])
        self.assertEqual(_ordered_tool_assignments(items[:1], [{"instance_id": a, "tool": 1}]), [1])
        one_tool = [{"instance_id": a, "tool": 0}, {"instance_id": b, "tool": 0}]
        self.assertEqual(_ordered_tool_assignments(items, one_tool), [0, 0])
        with self.assertRaisesRegex(ValueError, "both"):
            _ordered_tool_assignments(items, one_tool, require_both=True)
        for assignments in ([{"instance_id": a, "tool": 0}, {"instance_id": a, "tool": 1}],
                            [{"instance_id": a, "tool": 0}, {"instance_id": b, "tool": True}]):
            with self.assertRaises(ValueError):
                _ordered_tool_assignments(items, assignments)

    def test_reordered_assignments_support_repeating_tools_without_dropping_model_identity(self):
        from core.slicer_cura_preview_api import _ordered_tool_assignments
        ids = [str(uuid.uuid4()) for _ in range(4)]
        items = [{"instance_id": key} for key in ids]
        tools = [1, 0, 0, 1]
        assignments = [dict(instance_id=key, tool=tool) for key, tool in zip(ids, tools)][::-1]
        self.assertEqual(_ordered_tool_assignments(items, assignments), tools)
        for bad in (assignments[:-1], [*assignments[:3], assignments[0]]):
            with self.assertRaises(ValueError):
                _ordered_tool_assignments(items, bad)

    def test_griffin_print_time_is_recognized_only_in_a_native_cura_header(self):
        from core.slicer_preview import generated_preview
        self.assertEqual(generated_preview(
            ";FLAVOR:Griffin\n;PRINT.TIME:665\n;Generated with Cura_SteamEngine 5.14.0\n"
        )["estimated_time_seconds"], 665)
        self.assertIsNone(generated_preview(";PRINT.TIME:665\n")["estimated_time_seconds"])
