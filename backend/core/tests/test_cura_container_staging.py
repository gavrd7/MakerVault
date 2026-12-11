"""Opt-in acceptance using real MakerVault, PostgreSQL, Redis and slicer images."""

import hashlib
import os
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest import skipUnless

from celery.contrib.testing.worker import start_worker
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection
from django.test import Client, TransactionTestCase, override_settings

from core.models import FileAsset, Printer, PrinterGcodeSubmission, SliceJob
from core.slicer_engine_installer_client import installer_request
from core.slicer_preview import generated_preview
from makervault.celery import app as celery_app

from . import test_slicer_cura_jobs as fixtures

JOBS, SELECTION = fixtures.JOBS, fixtures.SELECTION


@skipUnless(os.environ.get("MAKERVAULT_CURA_CONTAINER_ACCEPTANCE") == "1",
            "opt-in matched Cura container test")
class SignedCuraContainerTests(TransactionTestCase):
    # Reuse the signed fixtures, but never the mocked dispatch/native transport.
    item = fixtures.CuraJobTests.item
    make_asset = fixtures.CuraJobTests.make_asset
    volume = staticmethod(fixtures.CuraJobTests.volume)
    colour_fixture = fixtures.CuraJobTests.colour_fixture
    colour_selection = staticmethod(fixtures.CuraJobTests.colour_selection)

    def test_end_to_end_modifiers_and_colour_support_tower(self):
        from scripts.check_cura_positive_modifier import CENTER, _box_stl, _inside_length

        self.assertEqual(connection.vendor, "postgresql")
        self.assertEqual(connection.settings_dict["HOST"], "postgres")
        self.assertEqual(celery_app.conf.broker_url, "redis://redis:6379/14")
        self.assertFalse(celery_app.conf.task_always_eager)
        self.assertEqual(os.environ["MAKERVAULT_SLICER_WORKER_URL"], "http://makervault-slicer:8088")
        self.assertEqual(os.environ["MAKERVAULT_SLICER_INSTALLER_URL"], "http://makervault-slicer:8091")
        self.assertNotEqual(os.environ["MAKERVAULT_SLICER_WORKER_TOKEN"],
                            os.environ["MAKERVAULT_SLICER_INSTALLER_TOKEN"])

        User = get_user_model()
        self.owner = User.objects.create_user(username="staging-cura-owner")
        self.owner.user_permissions.add(Permission.objects.get(content_type__app_label="core", codename="add_fileasset"))
        other = User.objects.create_superuser(username="staging-cura-outsider")
        self.client.force_login(self.owner)
        foreign = Client()
        foreign.force_login(other)
        ender = Printer.objects.create(owner=self.owner, name="Isolated Ender", model="Ender-3")
        s5 = Printer.objects.create(owner=self.owner, name="Isolated S5", model="Ultimaker S5")

        with TemporaryDirectory(prefix="cura-staging-media-") as media, override_settings(MEDIA_ROOT=media), \
                start_worker(celery_app, pool="solo", perform_ping_check=False, shutdown_timeout=100):
            self.raw = _box_stl((0, 0, 6), (42, 32, 12))
            model = dict(self.item(self.make_asset(self.owner, "regional-box.stl"), CENTER[0]), y_mm=CENTER[1])
            cutter = self.volume("negative", CENTER[0] + 8, CENTER[1])
            infill = self.volume("modifier", CENTER[0] + 8, CENTER[1], width=18, depth=18, height=7,
                                 settings={"sparse_infill_density": 80})
            receipt, dimensions = self.placement(SELECTION)
            baseline = self.slice(ender, SELECTION, receipt, [model], foreign, plate_volumes=[cutter])
            edited = self.slice(ender, SELECTION, receipt, [model], foreign, plate_volumes=[cutter, infill])
            x, y = CENTER[0] + dimensions[0] / 2, CENTER[1] + dimensions[1] / 2

            def deposition(rows, dx, dy, radius, features):
                box = (x + dx - radius, y + dy - radius, x + dx + radius, y + dy + radius)
                return sum(_inside_length(row, box) for row in rows
                           if row[5] in features and 3.8 <= row[4] <= 8.2)

            self.assertLess(deposition(edited, 8, 0, 2.4, {"WALL-OUTER", "WALL-INNER", "SKIN", "FILL"}), .01)
            before, after = [deposition(rows, 14, 4, 1.8, {"FILL"}) for rows in (baseline, edited)]
            self.assertGreater(before, 100)
            self.assertGreater(after, 1.5 * before)
            unchanged = [deposition(rows, -11, 10, 2.4, {"FILL"}) for rows in (baseline, edited)]
            self.assertAlmostEqual(*unchanged, delta=1)
            print(f"Ender cutter and infill: interior {before:.1f} -> {after:.1f} mm; exterior {unchanged}")

            selection = self.colour_selection()
            self.assertEqual(self.placement(selection)[0], receipt)
            paths = self.slice(s5, selection, receipt, [self.colour_fixture(variant="enforcer")], foreign,
                               brush={"mode": "colour+support", "auto_supports": False,
                                      "swatches": [{"slot": 0, "tool": 1}]},
                               prime_tower={"x": 55, "y": 60})
            walls = [row for row in paths if row[5] == "WALL-OUTER" and row[7] == 1]
            support = [row for row in paths if row[5].startswith("SUPPORT")]
            self.assertGreater(len(walls), 50)
            self.assertGreater(len(support), 100)
            self.assertTrue(all(row[7] == 0 and 0 < row[4] <= 8.2 for row in support))
            tower_tools = {row[7] for row in paths if row[5] == "PRIME-TOWER"}
            self.assertEqual(tower_tools, {0, 1})
            print(f"S5 colour/support/tower: {len(walls)} T1 wall moves, {len(support)} T0 support moves")
            self.assertFalse(PrinterGcodeSubmission.objects.exists())

    def placement(self, selection):
        body = installer_request("POST", "/cura-profiles", {
            "engine": "cura", "action": "placement", "version": selection["version"],
            "machine": selection["machine"],
        })
        expected = os.environ["MAKERVAULT_CURA_CONTAINER_RECEIPT"]
        self.assertEqual(body["source_receipt_sha256"], expected)
        return expected, body["bed"]["size_mm"]

    def slice(self, printer, selection, receipt, models, foreign, **edits):
        created = self.client.post(JOBS, {
            "engine": "cura", "printer_id": str(printer.pk), "cura_selection": selection,
            "source_receipt": receipt, "plate_objects": models, **edits,
        }, content_type="application/json")
        self.assertEqual(created.status_code, 201, created.content)
        job_id = created.json()["job"]["id"]
        started = self.client.post(JOBS + job_id + "/start/", {}, content_type="application/json")
        self.assertEqual(started.status_code, 202, started.content)
        job = SliceJob.objects.get(pk=job_id)
        deadline = monotonic() + 100
        while job.status in {"queued", "running"} and monotonic() < deadline:
            sleep(.2)
            job.refresh_from_db()
        self.assertEqual(job.status, "completed", job.message)
        asset = job.output_asset
        self.assertEqual((asset.category, asset.owner_id), ("gcode", self.owner.pk))
        self.assertEqual(asset.metadata["cura_source_receipt"], receipt)
        self.assertIs(asset.metadata["printer_submission_verified"], False)
        route = f"/api/files/{asset.pk}/gcode/"
        download = self.client.get(route + "source/")
        self.assertEqual(download.status_code, 200, route)
        raw = b"".join(download.streaming_content) if download.streaming else download.content
        self.assertEqual(hashlib.sha256(raw).hexdigest(), asset.sha256)
        preview = self.client.get(route + "inspect/")
        self.assertEqual(preview.status_code, 200, route)
        data = preview.json()
        self.assertIs(data["cura_offline"], True)
        summary = data["analysis"]["slicer_preview"]
        options = {"z": summary["layers"][2]}
        exact = self.client.get(route + "layer/", options)
        self.assertEqual(exact.status_code, 200, route)
        self.assertTrue(exact.json()["segments"])
        for endpoint in ("inspect/", "source/", "layer/"):
            self.assertEqual(foreign.get(route + endpoint, options).status_code, 404, endpoint)

        if selection["machine"] == "ultimaker_s5":
            self.assertEqual(asset.metadata["cura_visualisation"]["tool_offsets"], [[0, 0], [22, 0]])
            self.assertIn(b";FLAVOR:Griffin", raw)
        else:
            self.assertIn(b";FLAVOR:Marlin", raw)
            thumb = self.client.get(JOBS + job_id + "/thumbnail/")
            self.assertEqual(thumb.status_code, 200, "Ender job thumbnail")
            self.assertTrue(asset.metadata["embedded_thumbnail_sizes"])

        native = generated_preview(raw.decode())
        self.assertTrue(native["complete"])
        self.assertFalse(native["sampled"])
        print(f"{selection['machine']}: receipt {receipt}; private G-code SHA-256 {asset.sha256}")
        return native["segments"]
