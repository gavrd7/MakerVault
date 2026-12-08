"""Opt-in Chromium + real Django + signed Cura round-trip on loopback."""
import base64
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from unittest import skipUnless
from unittest.mock import patch
import uuid

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.middleware.csrf import _get_new_csrf_string
from django.test import Client, LiveServerTestCase, override_settings

from core.models import FileAsset, Printer, PrinterGcodeSubmission, SliceJob
from core.slicer_execution import process_queued_job
from .cura_test_transport import native_transport
from .test_slicer_cura_jobs import ENABLE, JOBS, SELECTION

ROOT = Path(__file__).resolve().parents[3]


@skipUnless(os.environ.get("MAKERVAULT_CURA_TEST_STORE") and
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

    def test_desktop_batch(self):
        self.round_trip(mobile=False, batch=True)

    def test_desktop_project_archive(self):
        self.round_trip(mobile=False, batch=True, archive=True)

    def test_desktop_two_painted_models(self):
        self.round_trip(mobile=False, painted=2)

    def test_desktop_mixed_painted_and_plain_plate(self):
        self.round_trip(mobile=False, painted=3)

    @patch.dict(os.environ, ENABLE)
    def round_trip(self, *, mobile, batch=False, archive=False, painted=False):
        with TemporaryDirectory(prefix="mv-cura-browser-media-") as media, override_settings(MEDIA_ROOT=media, MEDIA_URL="/media/"):
            User = get_user_model()
            owner = User.objects.create_superuser(username="live-cura-owner")
            other = User.objects.create_superuser(username="other-live-cura-owner")
            printer = Printer.objects.create(owner=owner, name="Live test printer", model="Ender-3")
            raw = (ROOT / "slicer_worker/fixtures/tetrahedron.stl").read_bytes()
            name = "tetrahedron.stl"
            if painted:
                from core.slicer_paint_assets import store_paint
                from scripts.check_cura_brush_preview import _brush, _cube, _stl

                triangles = _cube()
                raw, name = _stl(triangles), "painted-cube.stl"
            asset = FileAsset(owner=owner, name=name, category="mesh", metadata={"extension": ".stl", "original_name": name})
            asset.file.save(asset.name, ContentFile(raw))
            parts = [
                {"asset_id": str(asset.pk), "instance_id": str(uuid.uuid4()), "x_mm": x, "y_mm": -12,
                 "rotation_deg": 17, "scale_percent": 100, "color": "#77aa99"}
                for x in ((-45, 0, 45) if painted == 3 else (-45, 45))
            ]
            intent = {}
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
            with native_transport(SELECTION, manager_status=True) as (receipt, _bed, native_output):
                created = self.client.post(JOBS, {
                    "engine": "cura", "printer_id": str(printer.pk), "cura_selection": SELECTION,
                    "plate_objects": parts, "plate_label": "Workbench plate", **intent,
                }, content_type="application/json")
                self.assertEqual(created.status_code, 201, created.content)
                draft = created.json()["job"]["id"]
                completed = []

                # The real start endpoint commits the queued job before
                # publishing. Run the consumer locally in lieu of a broker.
                def dispatch(*, args, **_limits):
                    completed.append((args[0], process_queued_job(args[0])))

                with patch("core.tasks.execute_slice_job_task.apply_async", side_effect=dispatch):
                    result = subprocess.run(
                        ["node", "tests/browser/cura-workbench-smoke.mjs", "--live"],
                        cwd=ROOT / "frontend", text=True, capture_output=True, timeout=180, check=False,
                        input=json.dumps({
                            "origin": self.live_server_url, "draftId": draft, "mobile": mobile, "batch": batch,
                            "archive": archive,
                            "expectedStl": base64.b64encode(raw).decode("ascii"),
                            "sessionCookie": settings.SESSION_COOKIE_NAME,
                            "cookies": {
                                settings.SESSION_COOKIE_NAME: self.client.cookies[settings.SESSION_COOKIE_NAME].value,
                                settings.CSRF_COOKIE_NAME: _get_new_csrf_string(),
                            },
                        }),
                    )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                if batch:
                    self.assertEqual(len(completed), 2)
                    drafts = SliceJob.objects.filter(owner=owner, status="draft").exclude(pk=draft)
                    self.assertCountEqual([row.settings["plate_label"] for row in drafts],
                                          [] if archive else ["Workbench plate", "Plate 2"])
                    self.assertTrue(all(not row.output_asset_id for row in drafts))
                    for index, (job_id, outcome) in enumerate(completed):
                        self.assertEqual(outcome["status"], "completed", outcome)
                        job = SliceJob.objects.get(pk=job_id, owner=owner)
                        self.assertEqual(job.settings["plate_objects"][0]["instance_id"],
                                         parts[index]["instance_id"])
                        if archive:
                            self.assertNotEqual(job.settings["plate_objects"][0]["asset_id"], str(asset.pk))
                            self.assertEqual(job.input_asset.owner_id, owner.pk)
                        self.assertEqual(job.output_asset.metadata["cura_source_receipt"], receipt)
                        self.assertEqual(len(job.settings["plate_objects"]), 1)
                        self.assertEqual(self.client.get(f"/api/files/{job.output_asset_id}/gcode/inspect/").status_code, 200)
                    self.assertFalse(PrinterGcodeSubmission.objects.exists())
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
                self.assertEqual(persisted.settings["plate_objects"],
                                 [dict(part, modifier_volumes=[]) for part in parts])
                self.assertEqual(drafts.get(pk=draft).settings["plate_objects"], parts)
                job = SliceJob.objects.get(pk=job_id, owner=owner)
                self.assertNotEqual(str(job.pk), draft)
                submitted = job.settings["plate_objects"]
                self.assertEqual([{key: row.get(key) for key in original}
                                  for row, original in zip(submitted, parts, strict=True)], parts)
                self.assertEqual(job.output_asset.metadata["cura_source_receipt"], receipt)
                if painted:
                    self.assertEqual(job.output_asset.metadata["cura_brush_recipe"], intent["brush"])
                    self.assertEqual(job.settings["cura_offline"]["scope"], "cura-offline-multi-model-brush-job-v1")
                    if painted == 3:
                        self.assertNotIn("paint_asset_id", submitted[0])
                    self.assertNotEqual(submitted[-2]["paint_asset_id"], submitted[-1]["paint_asset_id"])
                self.assertEqual(len(native_output), 1)
                self.assertIn(b";MESH:input", native_output[0])
                self.assertIn(b";MESH:model_1", native_output[0])
                path = f"/api/files/{job.output_asset_id}/gcode/"
                download = self.client.get(path + "source/?download=1")
                self.assertEqual(download.status_code, 200)
                downloaded = b"".join(download.streaming_content)
                # Single-tool Cura can prepend MakerVault thumbnails. No
                # executable commands (or other native bytes) may change.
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
                self.assertFalse(PrinterGcodeSubmission.objects.exists())
