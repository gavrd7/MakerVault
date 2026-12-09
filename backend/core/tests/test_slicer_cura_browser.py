"""Opt-in Chromium + real Django + signed Cura round-trip on loopback."""
import base64
from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest import skipUnless
from unittest.mock import patch
import uuid

from celery.contrib.testing.worker import start_worker
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.middleware.csrf import _get_new_csrf_string
from django.test import Client, LiveServerTestCase, override_settings

from core.models import FileAsset, Printer, PrinterGcodeSubmission, SliceJob
from core.slicer_execution import process_queued_job
from makervault.celery import app as celery_app
from .cura_test_transport import native_transport
from .test_slicer_cura_jobs import ENABLE, JOBS, SELECTION

ROOT = Path(__file__).resolve().parents[3]
STAGING_HANDOFF = os.getenv("MAKERVAULT_CURA_BROWSER_HANDOFF")


def run_browser(fixture, scenario):
    if not STAGING_HANDOFF:
        result = subprocess.run(
            ["node", "tests/browser/cura-workbench-smoke.mjs", "--live"],
            cwd=ROOT / "frontend", text=True, capture_output=True, timeout=180,
            check=False, input=json.dumps(fixture),
        )
        return result.returncode, result.stdout + result.stderr

    # The outer test runner launches Chromium in a disposable container
    # sharing this test server's loopback. No ports or app secrets are exported.
    handoff = Path(STAGING_HANDOFF)
    ready = handoff / f"{scenario}.json"
    pending = ready.with_suffix(".pending")
    done = ready.with_suffix(".done")
    if ready.exists() or done.exists():
        raise RuntimeError("Cura browser staging requires a fresh handoff directory.")
    pending.write_text(json.dumps(fixture), encoding="utf-8")
    pending.rename(ready)
    deadline = monotonic() + 200
    while monotonic() < deadline:
        if done.is_file():
            status = done.read_text(encoding="ascii").strip()
            return int(status), f"See the isolated {scenario} Chromium output above."
        sleep(.2)
    raise TimeoutError(f"The isolated {scenario} Chromium test did not report back.")


@skipUnless((os.environ.get("MAKERVAULT_CURA_TEST_STORE") or STAGING_HANDOFF) and
            os.environ.get("MAKERVAULT_CURA_TEST_BROWSER") == "1", "opt-in signed Cura browser test")
# LiveServer's convenience media handler bypasses Django views for relative
# media URLs. Disable it at startup; use the real /media/ view inside each test.
@override_settings(MEDIA_URL="http://127.0.0.1/media/", SESSION_COOKIE_SECURE=False,
                   CSRF_COOKIE_SECURE=False, ALLOWED_HOSTS=["127.0.0.1", "testserver"])
class CuraLiveBrowserTests(LiveServerTestCase):
    host = "127.0.0.1"

    def test_desktop(self):
        self.round_trip(mobile=False)

    def test_mobile(self):
        self.round_trip(mobile=True)

    def test_desktop_signed_nozzle(self):
        self.round_trip(mobile=False, nozzle=.4, nozzle_seam=True)

    def test_mobile_signed_nozzle(self):
        self.round_trip(mobile=True, nozzle=.6, nozzle_pair=True)

    def test_mobile_signed_nozzle_support(self):
        self.round_trip(mobile=True, nozzle=.6, nozzle_support=True)

    def test_mobile_signed_nozzle_combined(self):
        self.round_trip(mobile=True, nozzle=.4, nozzle_support="seam+support", model_adhesion="none")

    def test_mobile_signed_nozzle_plate_controls(self):
        self.round_trip(mobile=True, nozzle=.6, plate_controls={"adhesion": "none", "auto_supports": True})

    def test_mobile_signed_nozzle_pair_controls(self):
        self.round_trip(mobile=True, nozzle=.6, nozzle_pair=True,
                        plate_controls={"adhesion": "brim", "auto_supports": True})

    def test_desktop_signed_nozzle_seam_adhesion(self):
        self.round_trip(mobile=False, nozzle=.4, nozzle_seam=True, model_adhesion="brim")

    def test_mobile_signed_nozzle_seam_auto_support(self):
        self.round_trip(mobile=True, nozzle=.4, nozzle_seam=True, nozzle_seam_auto=True, model_adhesion="none")

    def test_mobile_signed_plate_support_adhesion(self):
        self.round_trip(mobile=True, nozzle=.4, plate_controls={
            "adhesion": "brim", "auto_supports": False, "brim_width": 6,
            "support_threshold_angle": 65, "support_top_z_distance": .6,
            "support_bottom_z_distance": .4, "support_interface_top_layers": 6,
            "support_interface_bottom_layers": 0, "initial_layer_width_percent": 125,
            "support_interface_top_density": 65, "support_interface_bottom_density": 55,
        })

    def test_mobile_signed_plate_quality_speed(self):
        self.round_trip(mobile=True, nozzle=.4, plate_controls={
            "adhesion": "none", "auto_supports": False, "layer_height": .16, "initial_layer_print_height": .24,
            "outer_wall_speed": 37, "inner_wall_speed": 43, "sparse_infill_speed": 47, "travel_speed": 131,
            "initial_layer_speed": 17, "initial_layer_travel_speed": 87,
            "outer_wall_width_percent": 125, "inner_wall_width_percent": 115, "skin_width_percent": 110,
        })

    def test_mobile_signed_plate_process(self):
        self.round_trip(mobile=True, nozzle=.4, plate_controls={
            "adhesion": "none", "auto_supports": False, "sparse_infill_density": 70,
            "sparse_infill_width_percent": 125,
            "wall_loops": 4, "top_shell_layers": 0, "bottom_shell_layers": 7, "sparse_infill_pattern": "grid",
        })

    def test_mobile_signed_exterior_surfaces(self):
        self.round_trip(mobile=True, nozzle=.4, plate_controls={
            "adhesion": "none", "auto_supports": False,
            "top_surface_pattern": "concentric", "bottom_surface_pattern": "concentric",
        })

    def test_mobile_signed_infill_pattern(self):
        self.round_trip(mobile=True, nozzle=.4,
                        plate_controls={"adhesion": "none", "auto_supports": False, "sparse_infill_pattern": "grid"})

    def test_mobile_signed_seam_position(self):
        self.round_trip(mobile=True, nozzle=.4,
                        plate_controls={"adhesion": "none", "auto_supports": False, "seam_position": "rear"})

    def test_mobile_signed_ironing(self):
        self.round_trip(mobile=True, nozzle=.4,
                        plate_controls={"adhesion": "none", "auto_supports": False, "ironing_type": "topmost"})

    def test_mobile_signed_support_placement(self):
        self.round_trip(mobile=True, nozzle=.4,
                        plate_controls={"adhesion": "none", "auto_supports": True, "support_placement": "buildplate"})

    def test_mobile_signed_raft(self):
        self.round_trip(mobile=True, nozzle=.4,
                        plate_controls={"adhesion": "raft", "auto_supports": False})

    def test_mobile_signed_tree_support(self):
        self.round_trip(mobile=True, nozzle=.4,
                        plate_controls={"adhesion": "none", "auto_supports": True, "support_structure": "tree"})

    def test_mobile_signed_adaptive_layers(self):
        self.round_trip(mobile=True, nozzle=.4,
                        plate_controls={"adhesion": "none", "auto_supports": False, "adaptive_layers": True})

    def test_mobile_signed_object_walls(self):
        self.round_trip(mobile=True, nozzle=.4, nozzle_pair=True, object_walls=5, object_infill=60, object_support="1",
                        object_fuzzy="external", object_shells={"top_shell_layers": 0, "bottom_shell_layers": 2})

    def test_desktop_artillery_signed_nozzle(self):
        self.round_trip(mobile=False, nozzle=.6, nozzle_pair=True, cross_brand=True)

    def test_desktop_batch(self):
        self.round_trip(mobile=False, batch=True)

    def test_desktop_project_archive(self):
        self.round_trip(mobile=False, batch=True, archive=True)

    def test_mobile_mixed_painted_and_plain_plate(self):
        self.round_trip(mobile=True, painted=3)

    def test_desktop_two_painted_models(self):
        self.round_trip(mobile=False, painted=2)

    def test_desktop_mixed_painted_and_plain_plate(self):
        self.round_trip(mobile=False, painted=3)

    def assert_drilled_piece(self, raw):
        import math

        from core.slicer_preview import generated_preview

        preview = generated_preview(raw.decode())
        self.assertTrue(preview["complete"])
        self.assertFalse(preview["sampled"])
        angle = math.radians(37)
        hole_x = 167.5 + (-math.cos(angle) - 2 * math.sin(angle)) * 1.2
        hole_y = 137.5 + (-math.sin(angle) + 2 * math.cos(angle)) * 1.2
        distances, walls = [], []
        for x0, y0, x1, y1, z, feature, *_ in preview["segments"]:
            if not 2 < z < 14 or min(x0, x1) < 144 or feature not in ("WALL-OUTER", "WALL-INNER", "FILL"):
                continue
            dx, dy = x1 - x0, y1 - y0
            if dx == dy == 0:
                continue
            t = max(0, min(1, ((hole_x - x0) * dx + (hole_y - y0) * dy) / (dx * dx + dy * dy)))
            distances.append(math.hypot(x0 + t * dx - hole_x, y0 + t * dy - hole_y))
            if feature == "WALL-OUTER":
                walls.append(math.hypot(x1 - hole_x, y1 - hole_y))
        self.assertTrue(distances)
        self.assertGreater(min(distances), 5)
        self.assertGreater(sum(5.1 < r < 6.1 for r in walls), 100)
        print(f"Signed Cura edited plate: {min(distances):.3f} mm clear radius at the transformed hole.", flush=True)

    def test_desktop_signed_solid_edits(self):
        self.round_trip(mobile=False, nozzle=.4, solid_edits=True)

    @patch.dict(os.environ, ENABLE)
    def round_trip(self, *, mobile, batch=False, archive=False, painted=False, nozzle=None, nozzle_pair=False, nozzle_seam=False, nozzle_support=False, plate_controls=None, model_adhesion=None, cross_brand=False, object_walls=None, object_infill=None, object_support=None, object_fuzzy=None, object_shells=None, nozzle_seam_auto=False, solid_edits=False):
        with TemporaryDirectory(prefix="mv-cura-browser-media-") as media, override_settings(MEDIA_ROOT=media, MEDIA_URL="/media/"):
            User = get_user_model()
            owner = User.objects.create_superuser(username="live-cura-owner")
            other = User.objects.create_superuser(username="other-live-cura-owner")
            printer = Printer.objects.create(owner=owner, name="Live test printer", model="Artillery Sidewinder X1" if cross_brand else "Ender-3")
            raw = (ROOT / "slicer_worker/fixtures/tetrahedron.stl").read_bytes()
            name = "tetrahedron.stl"
            recipe = SELECTION
            if nozzle is not None:
                from scripts.check_cura_nozzle_variant import (
                    QUALITY, MATERIAL, STOCK_VARIANT, STOCK_VARIANT_QUALITY, VARIANT, VARIANT_QUALITY, _cube_fixture,
                )

                variant, tool_quality = (STOCK_VARIANT, STOCK_VARIANT_QUALITY) if nozzle == .4 else (VARIANT, VARIANT_QUALITY)
                recipe = dict(SELECTION, quality=QUALITY, material=MATERIAL,
                              variant_path=variant, variant_quality_path=tool_quality)
                raw, name = _cube_fixture(), "nozzle-cube.stl"
            if cross_brand:
                from scripts.check_cura_cross_brand_nozzles import POSES, PROFILES

                machine = "artillery_sidewinder_x1"
                recipe = dict(recipe, machine=machine, quality=PROFILES[machine][0],
                              variant_path="variants/artillery/artillery_sidewinder_x1_0.6.inst.cfg",
                              variant_quality_path="quality/artillery/PLA/artillery_0.6_PLA_standard.inst.cfg")
            if painted or nozzle_seam or nozzle_support:
                from core.slicer_paint_assets import store_paint
                from scripts.check_cura_brush_preview import _brush, _cantilever, _cube, _stl

                triangles = _cantilever() if nozzle_support or nozzle_seam_auto else _cube()
                raw, name = _stl(triangles), "painted-cube.stl"
            adaptive = (plate_controls or {}).get("adaptive_layers") is True
            tree = (plate_controls or {}).get("support_structure") == "tree"
            raft = (plate_controls or {}).get("adhesion") == "raft"
            floor_support = (plate_controls or {}).get("support_placement") == "buildplate"
            seam_position = (plate_controls or {}).get("seam_position")
            ironing = (plate_controls or {}).get("ironing_type")
            infill_pattern = (plate_controls or {}).get("sparse_infill_pattern")
            exterior_surfaces = any(key in (plate_controls or {}) for key in ("top_surface_pattern", "bottom_surface_pattern"))
            plate_process = "wall_loops" in (plate_controls or {})
            quality_speed = "layer_height" in (plate_controls or {})
            support_adhesion = "brim_width" in (plate_controls or {})
            if plate_process or quality_speed or support_adhesion:
                from scripts.check_cura_nozzle_plate_controls import infill_pattern_fixture

                raw, name = infill_pattern_fixture(), "native-plate-process.stl"
            elif exterior_surfaces:
                from scripts.check_cura_nozzle_plate_controls import support_landing_fixture

                raw, name = support_landing_fixture(), "native-exterior-skin-shelf.stl"
            elif infill_pattern:
                from scripts.check_cura_nozzle_plate_controls import infill_pattern_fixture

                raw, name = infill_pattern_fixture(), "native-infill-pattern.stl"
            elif seam_position:
                from scripts.check_cura_nozzle_plate_controls import seam_position_fixture

                raw, name = seam_position_fixture(), "native-seam-cylinder.stl"
            elif ironing:
                from scripts.check_cura_nozzle_plate_controls import ironing_terrace_fixture

                raw, name = ironing_terrace_fixture(), "native-ironing-terraces.stl"
            elif floor_support:
                from scripts.check_cura_nozzle_plate_controls import support_landing_fixture

                raw, name = support_landing_fixture(), "native-support-placement.stl"
            elif adaptive:
                from scripts.check_cura_layer_schedule import _roof_fixture

                raw, name = _roof_fixture(0, 0, taper=True), "native-adaptive-roof.stl"
            elif plate_controls is not None:
                from scripts.check_cura_brush_preview import _cantilever, _stl
                raw, name = _stl(_cantilever()), "plain-cantilever.stl"
            if solid_edits:
                from scripts.check_cura_positive_modifier import _box_stl

                raw, name = bytes(_box_stl((0, 0, 8), (32, 28, 16))), "editing-block.stl"
            asset = FileAsset(owner=owner, name=name, category="mesh", metadata={"extension": ".stl", "original_name": name})
            asset.file.save(asset.name, ContentFile(raw))
            other_mesh = None
            if nozzle_pair and plate_controls is not None:
                from scripts.check_cura_nozzle_plate_controls import CANTILEVER_POSE, PAIR_CUBE_POSE

                cube_raw = _cube_fixture()
                other_mesh = FileAsset(owner=owner, name="separated-cube.stl", category="mesh",
                                       metadata={"extension": ".stl", "original_name": "separated-cube.stl"})
                other_mesh.file.save(other_mesh.name, ContentFile(cube_raw))
            parts = [
                {"asset_id": str(asset.pk), "instance_id": str(uuid.uuid4()), "x_mm": x, "y_mm": -12,
                 "rotation_deg": 17, "scale_percent": 100, "color": "#77aa99"}
                for x in ((-45, 0, 45) if painted == 3 else (-45, 45))
            ]
            if nozzle is not None:
                positions = POSES if cross_brand else ((-44, -25), (47, 31)) if nozzle_pair else ((78, 75),) if seam_position else ((10, 10),) if nozzle_support or nozzle_seam_auto or plate_controls else ((38, -34),)
                parts = [dict(parts[i], x_mm=x, y_mm=y, rotation_deg=0) for i, (x, y) in enumerate(positions)]
            if solid_edits:
                parts = [dict(parts[0], x_mm=0, y_mm=0, rotation_deg=0)]
            if other_mesh is not None:
                parts = [dict(parts[0], **CANTILEVER_POSE), dict(parts[1], **PAIR_CUBE_POSE, asset_id=str(other_mesh.pk))]
            intent = {"plate_controls": plate_controls} if plate_controls is not None else {}
            if nozzle_seam:
                from scripts.check_cura_nozzle_support_paint import SEAM_LEFT

                mask = SEAM_LEFT if nozzle_seam_auto else {0: (4, 5, 10, 11), 1: (6, 7, 8, 9)}
                parts[0]["paint_asset_id"] = str(store_paint(owner, asset.pk, {
                    "seam_paint": _brush(triangles, mask),
                }).pk)
                intent = {"brush": {"mode": "seam", "auto_supports": nozzle_seam_auto}}
                if model_adhesion is not None:
                    intent["model_adhesion"] = model_adhesion
            if nozzle_support:
                from scripts.check_cura_nozzle_support_paint import SEAM_LEFT

                combined = nozzle_support == "seam+support"
                parts[0]["paint_asset_id"] = str(store_paint(owner, asset.pk, {
                    "support_paint": _brush(triangles, {0: (12, 13)}),
                    **({"seam_paint": _brush(triangles, SEAM_LEFT)} if combined else {}),
                }).pk)
                intent = {"brush": {"mode": "seam+support" if combined else "support", "auto_supports": False}}
                if model_adhesion is not None:
                    intent["model_adhesion"] = model_adhesion
            if painted:
                left = {0: (4, 5, 10, 11), 1: (6, 7, 8, 9)}
                for index, row in enumerate(parts):
                    mask = left if index == (1 if painted == 3 else 0) else {slot ^ 1: faces for slot, faces in left.items()}
                    row["rotation_deg"] = 0
                    if painted == 3 and index == 0:
                        continue
                    row["paint_asset_id"] = str(store_paint(owner, asset.pk, {
                        "seam_paint": _brush(triangles, mask),
                    }).pk)
                intent = {"brush": {"mode": "seam", "auto_supports": False}}
            self.client.force_login(owner)
            model_files = self.client.get("/api/printing/?include_filaments=0").json()["model_files"]
            [model] = [row for row in model_files if row["id"] == str(asset.pk)]
            self.assertEqual(model["filename"], name)
            media_path = self.client.get(model["url"])
            self.assertEqual(media_path.status_code, 200)
            self.assertEqual(b"".join(media_path.streaming_content), raw)
            scenario = "mobile" if mobile else "desktop"
            if solid_edits:
                scenario += "-solid-edits"
            elif nozzle_seam_auto:
                scenario += "-nozzle-seam-auto-support"
            elif support_adhesion:
                scenario += "-plate-support-adhesion"
            elif quality_speed:
                scenario += "-plate-quality-speed"
            elif plate_process:
                scenario += "-plate-process"
            elif exterior_surfaces:
                scenario += "-exterior-surfaces"
            elif infill_pattern:
                scenario += "-infill-pattern"
            elif seam_position:
                scenario += "-seam-position"
            elif ironing:
                scenario += "-ironing"
            elif floor_support:
                scenario += "-support-placement"
            elif tree:
                scenario += "-tree-support"
            elif raft:
                scenario += "-raft"
            elif adaptive:
                scenario += "-adaptive-layers"
            elif object_walls is not None:
                scenario += "-object-walls"
            elif nozzle is not None:
                scenario += "-artillery-nozzle" if cross_brand else "-nozzle-seam-adhesion" if model_adhesion and nozzle_seam else "-nozzle-combined" if nozzle_support == "seam+support" else (
                    "-nozzle-support" if nozzle_support else "-nozzle-pair-controls" if nozzle_pair and plate_controls
                    else "-nozzle-controls" if plate_controls else "-nozzle"
                )
            elif archive:
                scenario += "-archive"
            elif painted:
                scenario += "-mixed-seam" if painted == 3 else "-two-seam"
            elif batch:
                scenario += "-batch"
            if STAGING_HANDOFF:
                self.assertEqual(celery_app.conf.broker_url, "redis://redis:6379/14")
                self.assertFalse(celery_app.conf.task_always_eager)
                receipt = os.environ["MAKERVAULT_CURA_CONTAINER_RECEIPT"]
                transport = nullcontext((receipt, None, None))
            else:
                transport = native_transport(recipe, manager_status=True)
            with transport as (receipt, _bed, native_output):
                created = self.client.post(JOBS, {
                    "engine": "cura", "printer_id": str(printer.pk), "cura_selection": recipe,
                    "plate_objects": parts, "plate_label": "Workbench plate", **intent,
                    **({"source_receipt": receipt} if nozzle is not None else {}),
                }, content_type="application/json")
                self.assertEqual(created.status_code, 201, created.content)
                draft = created.json()["job"]["id"]
                completed = []

                # The real start endpoint commits the queued job before
                # publishing. Run the consumer locally in lieu of a broker.
                def dispatch(*, args, **_limits):
                    completed.append((args[0], process_queued_job(args[0])))

                if STAGING_HANDOFF:
                    consumer = start_worker(celery_app, pool="solo", perform_ping_check=False, shutdown_timeout=100)
                else:
                    consumer = patch("core.tasks.execute_slice_job_task.apply_async", side_effect=dispatch)
                with consumer:
                    status, log = run_browser({
                        "origin": self.live_server_url, "draftId": draft, "mobile": mobile, "batch": batch,
                        "archive": archive, "nozzle": nozzle, "recipe": recipe, "solidEdits": solid_edits,
                        "printerLabel": "Artillery Sidewinder X1 · Artillery" if cross_brand else None,
                        "objectWalls": object_walls, "objectInfill": object_infill, "objectSupport": object_support, "objectFuzzy": object_fuzzy, "objectShells": object_shells,
                        "plateControls": plate_controls or ({"adhesion": model_adhesion,
                            **({"auto_supports": True} if nozzle_seam_auto else {})} if model_adhesion else None),
                        "expectedStl": base64.b64encode(raw).decode("ascii"),
                        **({"companionStl": base64.b64encode(cube_raw).decode("ascii")} if other_mesh is not None else {}),
                        "sessionCookie": settings.SESSION_COOKIE_NAME,
                        "cookies": {
                            settings.SESSION_COOKIE_NAME: self.client.cookies[settings.SESSION_COOKIE_NAME].value,
                            settings.CSRF_COOKIE_NAME: _get_new_csrf_string(),
                        },
                    }, scenario)
                self.assertEqual(status, 0, log)
                if STAGING_HANDOFF:
                    completed = [(str(job.pk), {"status": job.status})
                                 for job in SliceJob.objects.filter(owner=owner).exclude(status="draft")]
                if batch:
                    self.assertEqual(len(completed), 2)
                    drafts = SliceJob.objects.filter(owner=owner, status="draft").exclude(pk=draft)
                    self.assertCountEqual([row.settings["plate_label"] for row in drafts],
                                          [] if archive else ["Workbench plate", "Plate 2"])
                    self.assertTrue(all(not row.output_asset_id for row in drafts))
                    expected_instances = {part["instance_id"]: part for part in parts}
                    seen_instances = []
                    output_ids = set()
                    foreign = Client()
                    foreign.force_login(other)
                    for job_id, outcome in completed:
                        self.assertEqual(outcome["status"], "completed", outcome)
                        job = SliceJob.objects.get(pk=job_id, owner=owner)
                        [restored] = job.settings["plate_objects"]
                        instance = restored["instance_id"]
                        seen_instances.append(instance)
                        self.assertIn(instance, expected_instances)
                        for key in ("x_mm", "y_mm", "rotation_deg", "scale_percent"):
                            self.assertEqual(restored[key], expected_instances[instance][key], key)
                        if archive:
                            self.assertNotEqual(restored["asset_id"], str(asset.pk))
                            self.assertEqual(job.input_asset.owner_id, owner.pk)
                        self.assertEqual(job.output_asset.metadata["cura_source_receipt"], receipt)
                        output_ids.add(job.output_asset_id)
                        path = f"/api/files/{job.output_asset_id}/gcode/"
                        self.assertEqual(self.client.get(path + "inspect/").status_code, 200)
                        self.assertEqual(foreign.get(path + "source/").status_code, 404)
                    self.assertCountEqual(seen_instances, expected_instances.keys())
                    self.assertEqual(len(output_ids), 2)
                    self.assertFalse(PrinterGcodeSubmission.objects.exists())
                    print(f"\nVerified signed Cura browser scenario: {scenario}", flush=True)
                    return
                self.assertEqual(len(completed), 1)
                job_id, outcome = completed[0]
                self.assertEqual(outcome["status"], "completed", outcome)
                drafts = SliceJob.objects.filter(owner=owner, status="draft")
                self.assertEqual(drafts.count(), 2)
                persisted = drafts.exclude(pk=draft).get()
                self.assertEqual(persisted.settings["plate_label"], "Workbench plate")
                self.assertEqual(persisted.settings["cura_offline"]["receipt"], receipt)
                self.assertIsNone(persisted.output_asset_id)
                expected_draft = [dict(part, modifier_volumes=[]) for part in parts]
                if object_walls is not None:
                    expected_draft[-1]["process_overrides"] = {"wall_loops": object_walls}
                    if object_shells is not None:
                        expected_draft[-1]["process_overrides"].update(object_shells)
                    if object_infill is not None:
                        expected_draft[-1]["process_overrides"]["sparse_infill_density"] = object_infill
                if object_support is not None:
                    expected_draft[-1]["process_overrides"]["enable_support"] = object_support
                if object_fuzzy is not None:
                    expected_draft[-1]["process_overrides"]["fuzzy_skin"] = object_fuzzy
                if not solid_edits:
                    self.assertEqual(persisted.settings["plate_objects"], expected_draft)
                self.assertEqual(drafts.get(pk=draft).settings["plate_objects"], parts)
                job = SliceJob.objects.get(pk=job_id, owner=owner)
                self.assertNotEqual(str(job.pk), draft)
                submitted = job.settings["plate_objects"]
                if solid_edits:
                    self.assertEqual(submitted, persisted.settings["plate_objects"])
                    self.assertEqual([(row["x_mm"], row["y_mm"], row["rotation_deg"], row["scale_percent"])
                                      for row in submitted], [(-45, -20, 0, 90), (50, 20, 37, 120)])
                    ids = {row["asset_id"] for row in submitted}
                    self.assertEqual(len(ids), 2)
                    self.assertNotIn(str(asset.pk), ids)
                    self.assertEqual(FileAsset.objects.filter(pk__in=ids, owner=owner,
                        metadata__slicer_temporary=True).count(), 2)
                else:
                    self.assertEqual([{key: row.get(key) for key in original}
                                      for row, original in zip(submitted, parts, strict=True)], parts)
                self.assertEqual(job.output_asset.metadata["cura_source_receipt"], receipt)
                if painted:
                    self.assertEqual(job.output_asset.metadata["cura_brush_recipe"], intent["brush"])
                    self.assertEqual(job.settings["cura_offline"]["scope"], "cura-offline-multi-model-brush-job-v1")
                    if painted == 3:
                        self.assertNotIn("paint_asset_id", submitted[0])
                    self.assertNotEqual(submitted[-2]["paint_asset_id"], submitted[-1]["paint_asset_id"])
                path = f"/api/files/{job.output_asset_id}/gcode/"
                download = self.client.get(path + "source/?download=1")
                self.assertEqual(download.status_code, 200)
                downloaded = b"".join(download.streaming_content)
                # Single-tool Cura can prepend MakerVault thumbnails. No
                # executable commands (or other native bytes) may change.
                self.assertEqual(hashlib.sha256(downloaded).hexdigest(), job.output_asset.sha256)
                self.assertIs(job.output_asset.metadata["printer_submission_verified"], False)
                self.assertIn(b";MESH:input", downloaded)
                if nozzle is None:
                    self.assertIn(b";MESH:model_1", downloaded)
                else:
                    from scripts.check_cura_prepared_nozzle import _native_witness
                    self.assertEqual(b";MESH:model_1" in downloaded, nozzle_pair or solid_edits)
                    self.assertEqual(job.settings["cura_offline"]["selection"], recipe)
                    self.assertEqual(persisted.settings["cura_offline"]["selection"], recipe)
                    self.assertEqual(job.output_asset.metadata["cura_nozzle"]["diameter_mm"], nozzle)
                    self.assertEqual(job.output_asset.metadata["cura_nozzle"], persisted.settings["cura_offline"]["nozzle"])
                    if solid_edits:
                        self.assert_drilled_piece(downloaded)
                    if nozzle_seam:
                        from core.slicer_preview import generated_preview
                        from scripts.check_cura_brush_preview import _seam_starts

                        self.assertEqual(job.output_asset.metadata["cura_brush_recipe"], intent["brush"])
                        scope = "cura-offline-nozzle-seam-adhesion-job-v1" if model_adhesion else "cura-offline-nozzle-seam-job-v1"
                        self.assertEqual(job.settings["cura_offline"]["scope"], scope)
                        if model_adhesion:
                            self.assertEqual(job.output_asset.metadata["cura_model_adhesion"], model_adhesion)
                            self.assertEqual(job.settings["cura_offline"]["model_adhesion"], model_adhesion)
                        if nozzle_seam_auto:
                            from scripts.check_cura_nozzle_support_paint import verify_support_paths

                            self.assertEqual(persisted.settings["cura_offline"]["brush"], intent["brush"])
                            witness = verify_support_paths(downloaded, nozzle, True, adhesion=model_adhesion)
                            self.assertGreaterEqual(witness["seam_starts"]["left"], 54)
                        else:
                            if model_adhesion:
                                from scripts.check_cura_nozzle_seam_adhesion import verify_seam_adhesion

                                verify_seam_adhesion(downloaded, nozzle, model_adhesion)
                            starts = _seam_starts(generated_preview(downloaded.decode()), (155.5, 83.5), minimum=40)
                            self.assertGreaterEqual(starts["left"], 48)
                    if nozzle_support:
                        from scripts.check_cura_nozzle_support_paint import verify_support_paths

                        self.assertEqual(job.output_asset.metadata["cura_brush_recipe"], intent["brush"])
                        mode = intent["brush"]["mode"].replace("+", "-")
                        suffix = "-adhesion" if model_adhesion else ""
                        self.assertEqual(job.settings["cura_offline"]["scope"], f"cura-offline-nozzle-{mode}{suffix}-job-v1")
                        if model_adhesion:
                            self.assertEqual(job.output_asset.metadata["cura_model_adhesion"], model_adhesion)
                            self.assertEqual(job.settings["cura_offline"]["model_adhesion"], model_adhesion)
                        witness = verify_support_paths(downloaded, nozzle, True, adhesion=model_adhesion or "skirt")
                        if nozzle_support == "seam+support":
                            self.assertGreaterEqual(witness["seam_starts"].get("left", 0), 54)
                    elif object_walls is not None:
                        from core.slicer_preview import generated_preview
                        from scripts.check_cura_positive_modifier import _fill, _walls

                        self.assertEqual(job.output_asset.metadata["cura_object_walls"], [None, object_walls])
                        self.assertEqual(job.settings["cura_offline"]["object_walls"], [None, object_walls])
                        segments = generated_preview(downloaded.decode())["segments"]
                        if object_shells is not None:
                            self.assertEqual(job.output_asset.metadata["cura_object_shells"], [None, object_shells])
                            self.assertEqual(job.settings["cura_offline"]["object_shells"], [None, object_shells])
                        if object_infill is not None:
                            self.assertEqual(job.output_asset.metadata["cura_object_infill"], [None, object_infill])
                            fill = [_fill(segments, (109.5 + r["x_mm"], 109.5 + r["y_mm"],
                                                     125.5 + r["x_mm"], 125.5 + r["y_mm"])) for r in parts]
                            self.assertGreater(fill[1], fill[0] * 1.7)
                        if object_support is not None:
                            self.assertEqual(job.output_asset.metadata["cura_object_support"], [None, object_support == "1"])
                            self.assertEqual(job.settings["cura_offline"]["object_support"], [None, object_support == "1"])
                        if object_fuzzy is not None:
                            self.assertEqual(job.output_asset.metadata["cura_object_fuzzy"], [None, True])
                            self.assertEqual(job.settings["cura_offline"]["object_fuzzy"], [None, True])
                        walls = _walls(segments)
                        self.assertGreater(sum(a[0] > 117.5 and b[0] > 117.5 for _, _, a, b in walls),
                                           sum(a[0] < 117.5 and b[0] < 117.5 for _, _, a, b in walls))
                    elif support_adhesion:
                        from scripts.check_cura_nozzle_plate_controls import support_and_adhesion_paths

                        self.assertEqual(job.settings["cura_offline"]["plate_controls"], plate_controls)
                        self.assertEqual(persisted.settings["cura_offline"]["plate_controls"], plate_controls)
                        self.assertEqual(job.output_asset.metadata["cura_plate_controls"], plate_controls)
                        deposition, support_z, brim_width, _ = support_and_adhesion_paths(downloaded)
                        self.assertEqual(support_z, 0)
                        # Wider tracks keep the brim span with fewer native loops.
                        self.assertAlmostEqual(deposition[b"SKIRT"], 1330.0, delta=.2)
                        self.assertAlmostEqual(brim_width, 35.5, delta=.05)
                    elif quality_speed:
                        from scripts.check_cura_nozzle_plate_controls import layer_and_feed_paths, startup_feeds

                        self.assertEqual(job.settings["cura_offline"]["plate_controls"], plate_controls)
                        self.assertEqual(persisted.settings["cura_offline"]["plate_controls"], plate_controls)
                        self.assertEqual(job.output_asset.metadata["cura_plate_controls"], plate_controls)
                        z, feeds, travel = layer_and_feed_paths(downloaded)
                        early, early_travel = startup_feeds(downloaded)
                        self.assertEqual(early[0, b"WALL-OUTER"].most_common(1)[0][0], 17)
                        self.assertEqual(early_travel[0].most_common(1)[0][0], 87)
                        self.assertEqual(z[:4], [.24, .4, .56, .72])
                        self.assertEqual(feeds[b"WALL-OUTER"].most_common(1)[0][0], 37)
                        self.assertEqual(feeds[b"WALL-INNER"].most_common(1)[0][0], 43)
                        self.assertEqual(feeds[b"FILL"].most_common(1)[0][0], 47)
                        self.assertEqual(travel.most_common(1)[0][0], 131)
                    elif plate_process:
                        from scripts.check_cura_nozzle_plate_controls import exterior_surface_paths, infill_pattern_paths

                        self.assertEqual(job.settings["cura_offline"]["plate_controls"], plate_controls)
                        self.assertEqual(persisted.settings["cura_offline"]["plate_controls"], plate_controls)
                        self.assertEqual(job.output_asset.metadata["cura_plate_controls"], plate_controls)
                        _, directions, _ = infill_pattern_paths(downloaded)
                        self.assertEqual(len(directions["right", 4.]), 2)
                        skin, walls = exterior_surface_paths(downloaded)
                        self.assertEqual(sorted(skin), [.2, .4, .6, .8, 1., 1.2, 1.4])
                        self.assertGreater(walls[4., b"WALL-INNER"], 240)
                    elif exterior_surfaces:
                        from scripts.check_cura_nozzle_plate_controls import exterior_orientation, exterior_surface_paths

                        self.assertEqual(job.settings["cura_offline"]["plate_controls"], plate_controls)
                        self.assertEqual(persisted.settings["cura_offline"]["plate_controls"], plate_controls)
                        self.assertEqual(job.output_asset.metadata["cura_plate_controls"], plate_controls)
                        skins, _ = exterior_surface_paths(downloaded)
                        for z in (.2, 3., 10.2, 13.):
                            directions = exterior_orientation(skins[z])
                            self.assertGreater(directions[0], 20, (z, directions))
                            self.assertGreater(directions[90], 20, (z, directions))
                        for z in (.4, 10.4, 12.8):
                            directions = exterior_orientation(skins[z])
                            self.assertGreater(directions[45] + directions[135], 20, (z, directions))
                    elif infill_pattern:
                        from scripts.check_cura_nozzle_plate_controls import infill_pattern_paths

                        self.assertEqual(job.settings["cura_offline"]["plate_controls"], plate_controls)
                        self.assertEqual(persisted.settings["cura_offline"]["plate_controls"], plate_controls)
                        self.assertEqual(job.output_asset.metadata["cura_plate_controls"], plate_controls)
                        fill, directions, walls = infill_pattern_paths(downloaded)
                        self.assertGreater(len(fill), 14)
                        self.assertEqual(len(directions["right", 4.]), 2)
                        self.assertTrue(walls)
                    elif seam_position:
                        from scripts.check_cura_nozzle_plate_controls import seam_position_paths

                        self.assertEqual(job.settings["cura_offline"]["plate_controls"], plate_controls)
                        self.assertEqual(persisted.settings["cura_offline"]["plate_controls"], plate_controls)
                        self.assertEqual(job.output_asset.metadata["cura_plate_controls"], plate_controls)
                        starts, _ = seam_position_paths(downloaded, 117.5)
                        self.assertEqual(len(starts), 60)
                        self.assertTrue(all(abs(dx - (117.5 + parts[0]["x_mm"])) < .1
                                            and dy - (117.5 + parts[0]["y_mm"]) > 14.6
                                            for dx, dy in starts.values()))
                    elif ironing:
                        from scripts.check_cura_nozzle_plate_controls import ironing_paths

                        self.assertEqual(job.settings["cura_offline"]["plate_controls"], plate_controls)
                        self.assertEqual(persisted.settings["cura_offline"]["plate_controls"], plate_controls)
                        self.assertEqual(job.output_asset.metadata["cura_plate_controls"], plate_controls)
                        ironing_moves, walls = ironing_paths(downloaded)
                        self.assertEqual(set(ironing_moves), {("tall", 12.)})
                        self.assertGreater(ironing_moves["tall", 12.], 50)
                        self.assertTrue(walls)
                    elif floor_support:
                        from core.slicer_preview import generated_preview
                        from scripts.check_cura_nozzle_plate_controls import support_landing_paths

                        self.assertEqual(job.settings["cura_offline"]["plate_controls"], plate_controls)
                        self.assertEqual(persisted.settings["cura_offline"]["plate_controls"], plate_controls)
                        self.assertEqual(job.output_asset.metadata["cura_plate_controls"], plate_controls)
                        preview = generated_preview(downloaded.decode())
                        self.assertTrue(preview["complete"])
                        self.assertFalse(preview["sampled"])
                        shelf, bed = support_landing_paths(preview["segments"],
                                                         (117.5 + parts[0]["x_mm"], 117.5 + parts[0]["y_mm"]))
                        self.assertEqual(shelf, 0)
                        self.assertGreater(bed, 100)
                    elif tree:
                        from core.slicer_preview import generated_preview

                        self.assertEqual(job.settings["cura_offline"]["plate_controls"], plate_controls)
                        self.assertEqual(persisted.settings["cura_offline"]["plate_controls"], plate_controls)
                        self.assertEqual(job.output_asset.metadata["cura_plate_controls"], plate_controls)
                        preview = generated_preview(downloaded.decode())
                        self.assertTrue(preview["complete"])
                        self.assertFalse(preview["sampled"])
                        supports = [row for row in preview["segments"] if row[5].startswith("SUPPORT")]
                        self.assertGreater(len(supports), 100)
                        self.assertGreater(len({row[4] for row in supports}), 15)
                        self.assertTrue(any(row[5] in ("SUPPORT-INTERFACE", "SUPPORT-ROOF") for row in supports))
                    elif raft:
                        from core.slicer_preview import generated_preview

                        self.assertEqual(job.settings["cura_offline"]["plate_controls"], plate_controls)
                        self.assertEqual(persisted.settings["cura_offline"]["plate_controls"], plate_controls)
                        self.assertEqual(job.output_asset.metadata["cura_plate_controls"], plate_controls)
                        preview = generated_preview(downloaded.decode())
                        self.assertTrue(preview["complete"])
                        self.assertFalse(preview["sampled"])
                        segments = preview["segments"]
                        wall_z = min(r[4] for r in segments if r[5] == "WALL-OUTER")
                        base = [r for r in segments if r[5].startswith("SUPPORT")]
                        self.assertGreater(len(base), 100)
                        self.assertEqual(len({r[4] for r in base}), 4)
                        self.assertTrue(all(r[4] < wall_z for r in base))
                    elif adaptive:
                        from core.slicer_preview import generated_preview
                        from scripts.check_cura_layer_schedule import _increments

                        self.assertEqual(job.settings["cura_offline"]["plate_controls"], plate_controls)
                        self.assertEqual(persisted.settings["cura_offline"]["plate_controls"], plate_controls)
                        self.assertEqual(job.output_asset.metadata["cura_plate_controls"], plate_controls)
                        preview = generated_preview(downloaded.decode())
                        self.assertTrue(preview["complete"])
                        self.assertFalse(preview["sampled"])
                        z = sorted({r[4] for r in preview["segments"] if r[5] == "WALL-OUTER"})
                        varied = _increments(z)
                        self.assertGreater(len(varied), 1)
                        self.assertTrue(all(.12 <= h <= .28 for h in varied))
                    elif plate_controls:
                        from scripts.check_cura_nozzle_plate_controls import verify_pair_paths, verify_paths

                        self.assertEqual(job.settings["cura_offline"]["plate_controls"], plate_controls)
                        self.assertEqual(job.output_asset.metadata["cura_plate_controls"], plate_controls)
                        verify = verify_pair_paths if nozzle_pair else verify_paths
                        verify(downloaded, nozzle, plate_controls["adhesion"], plate_controls["auto_supports"])
                    elif cross_brand:
                        from scripts.check_cura_cross_brand_nozzles import witness
                        self.assertIs(job.output_asset.metadata["cura_nozzle"]["plain_only"], True)
                        witness(downloaded, recipe["machine"], nozzle, len(parts))
                    elif not nozzle_seam_auto and not solid_edits:
                        # The cantilever path has its own native support and seam witness above.
                        for part in parts:
                            _native_witness(downloaded, nozzle, (117.5 + part["x_mm"], 117.5 + part["y_mm"]),
                                            pair=nozzle_pair)
                if native_output is None:
                    self.assertTrue(downloaded.lstrip().startswith(b"; thumbnail begin"))
                    prefix = downloaded[:downloaded.index(b";FLAVOR:Marlin")]
                else:
                    self.assertEqual(len(native_output), 1)
                    self.assertTrue(downloaded.endswith(native_output[0]))
                    prefix = downloaded[:-len(native_output[0])]
                blocks = re.findall(rb"; thumbnail begin (\d+x\d+) \d+\n(?:; [A-Za-z0-9+/=]+\n)+; thumbnail end\n", prefix)
                self.assertEqual([size.decode("ascii") for size in blocks],
                                 job.output_asset.metadata["embedded_thumbnail_sizes"])
                self.assertTrue(blocks, "the signed Ender fixture embeds Library thumbnails")
                self.assertFalse(re.sub(
                    rb"; thumbnail begin \d+x\d+ \d+\n(?:; [A-Za-z0-9+/=]+\n)+; thumbnail end\n",
                    b"", prefix).strip())
                foreign = Client()
                foreign.force_login(other)
                self.assertEqual(foreign.get(path + "source/").status_code, 404)
                self.assertEqual(foreign.get(path + "inspect/").status_code, 404)
                self.assertEqual(foreign.get(model["url"]).status_code, 404)
                if solid_edits:
                    for edited in FileAsset.objects.filter(pk__in=ids, owner=owner):
                        self.assertEqual(self.client.get(edited.file.url).status_code, 200)
                        self.assertEqual(foreign.get(edited.file.url).status_code, 404)
                self.assertFalse(PrinterGcodeSubmission.objects.exists())
                print(f"\nVerified signed Cura browser scenario: {scenario}", flush=True)
