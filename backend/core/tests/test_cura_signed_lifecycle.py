"""Opt-in signed Cura lifecycle acceptance on a disposable PostgreSQL database."""
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
from unittest import skipUnless
from unittest.mock import patch
from urllib.parse import urlsplit

import requests
from celery.contrib.testing.worker import start_worker
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.db import connection, connections
from django.test import Client, TransactionTestCase, override_settings

from core.models import CuraRuntimeGate, FileAsset, Printer, PrinterGcodeSubmission, SliceJob, SlicerEngineOperation
from makervault.celery import app as celery_app

from .cura_test_transport import loopback
from .test_slicer_cura_jobs import ENABLE, JOBS, SELECTION

CURRENT = SELECTION["version"]
OLDER = "5.13.0"
OPERATIONS = "/api/printing/slicer/engines/operations/"
ROOT = Path(__file__).resolve().parents[3]


@skipUnless(os.getenv("MAKERVAULT_CURA_LIFECYCLE_FIXTURE"), "signed lifecycle fixture not provided")
class SignedCuraLifecycleTests(TransactionTestCase):
    def test_signed_two_release_lifecycle_and_reconciliation(self):
        from core import slicer_engine_installer_client as installer
        from core.slicer_cura_preview_contract import PREVIEW_PATH
        from slicer_worker import (combined_service, cura_installer_adapter, cura_preview_service,
                                   cura_qualified_runner, cura_removal_journal)
        from slicer_worker import cura_signature, engine_installer_service as service, service as worker_service
        from slicer_worker.cura_runtime_lock import CuraRuntimeBusy, cura_runtime_lease

        self.assertEqual(connection.vendor, "postgresql", "use a disposable real PostgreSQL database")
        self.assertIn(connection.settings_dict["HOST"], ("127.0.0.1", "localhost", "::1"))
        broker = urlsplit(celery_app.conf.broker_url)
        self.assertEqual(broker.scheme, "redis", "use a disposable real Redis broker")
        self.assertIn(broker.hostname, ("127.0.0.1", "localhost", "::1"))
        self.assertFalse(celery_app.conf.task_always_eager)
        with celery_app.connection_for_write() as conn:
            conn.ensure_connection(max_retries=0)
            with conn.channel() as channel:
                self.assertEqual(channel.client.dbsize(), 0, "use a fresh Redis test database")
        fixture = Path(os.environ["MAKERVAULT_CURA_LIFECYCLE_FIXTURE"]).resolve()
        keyring = fixture / "trusted.gpg"
        releases = {version: json.loads((fixture / f"{version}.json").read_bytes())
                    for version in (OLDER, CURRENT)}
        self.assertTrue(keyring.is_file())
        worker_token, installer_token = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        digest = "sha256:" + "9" * 64
        active, proceed = Event(), Event()
        removal_paths = []
        lose_ack = Event()

        def official_metadata(url):
            if url == "https://api.github.com/repos/Ultimaker/Cura/releases?per_page=30":
                return list(releases.values())
            base, version = url.rsplit("/", 1)
            self.assertEqual(base, "https://api.github.com/repos/Ultimaker/Cura/releases/tags")
            return releases[version]

        def offline_download(identity, destination, progress):
            # The fixture mirrors only the exact official asset named by the
            # real release parser. Keep delivery offline, but verify size and
            # digest before the real signature/staging/qualification steps.
            url = urlsplit(identity["bundle_url"])
            self.assertEqual((url.scheme, url.hostname), ("https", "github.com"))
            self.assertTrue(url.path.startswith("/Ultimaker/Cura/releases/download/"))
            source = fixture / Path(url.path).name
            self.assertEqual(source.stat().st_size, identity["asset_size"])
            with source.open("rb") as stream:
                self.assertEqual(hashlib.file_digest(stream, "sha256").hexdigest(), identity["bundle_sha256"])
            shutil.copyfile(source, destination)
            progress(100)

        class InstallerHandler(service.Handler):
            def do_GET(self):
                if self.path == "/catalog":
                    return self.respond(503, {"error": "Non-Cura catalogue is outside the isolated test."})
                return super().do_GET()

            def do_POST(self):
                if self.path in ("/cura-remove", "/cura-removal-status"):
                    removal_paths.append(self.path)
                return super().do_POST()

            def respond(self, code, data):
                if (self.path == "/cura-remove" and lose_ack.is_set() and code == 200
                        and data.get("status") == "removed"):
                    lose_ack.clear()
                    self.connection.shutdown(socket.SHUT_RDWR)
                    self.close_connection = True
                    return
                return super().respond(code, data)

        class WorkerHandler(worker_service.Handler):
            def do_GET(self):
                if self.path == "/health":
                    return self._json(200, {"ready": False, "engines": {}})
                return self._json(404, {"error": "Not found."})

            def do_POST(self):
                if self.path != PREVIEW_PATH:
                    return self._json(404, {"error": "Not found."})
                return super().do_POST()

        native = cura_qualified_runner.run_staged_acceptance

        def pause_leased_worker(*args, **kwargs):
            # The authenticated runner has acquired the real runtime lease
            # and admitted the exact receipt before reaching this boundary.
            active.set()
            if not proceed.wait(30):
                raise AssertionError("Test did not release the native worker.")
            return native(*args, **kwargs)

        with TemporaryDirectory(prefix="mv-cura-native-lifecycle-") as tmp, ExitStack() as stack:
            base = Path(tmp)
            store = base / "engine-store"
            store.mkdir(mode=0o700)
            candidates = store / "cura-versions"
            stack.enter_context(override_settings(MEDIA_ROOT=base / "private-media"))
            stack.enter_context(patch.object(service, "STORE", store))
            stack.enter_context(patch.object(service, "OPERATION_FILE", store / "installer-operations.json"))
            stack.enter_context(patch.object(service, "OPERATIONS", {}))
            stack.enter_context(patch.object(service, "TOKEN", installer_token))
            stack.enter_context(patch.object(cura_installer_adapter, "CURA_TRUSTED_KEYRING", keyring))
            # The isolated harness is unprivileged and cannot write /etc.
            # Substitute the host provisioning check, not signature verification.
            stack.enter_context(patch.object(cura_installer_adapter, "managed_cura_preview_available", return_value=True))
            stack.enter_context(patch.object(cura_installer_adapter, "_release_metadata", side_effect=official_metadata))
            stack.enter_context(patch.object(cura_installer_adapter, "_download", side_effect=offline_download))
            if os.getenv("MAKERVAULT_CURA_TEST_GPGV"):
                stack.enter_context(patch.object(cura_signature, "_GPGV", Path(os.environ["MAKERVAULT_CURA_TEST_GPGV"])))
            stack.enter_context(patch.object(combined_service, "INSTALLER_UID", os.geteuid()))
            stack.enter_context(patch.object(cura_preview_service, "ENGINE_STORE", store))
            stack.enter_context(patch.object(cura_preview_service, "WORKER_UID", os.geteuid()))
            stack.enter_context(patch.object(cura_qualified_runner, "run_staged_acceptance",
                                             side_effect=pause_leased_worker))
            stack.enter_context(patch.object(worker_service, "CURA_PREVIEW_SANDBOXED", True))
            stack.enter_context(patch("core.tasks.warm_gcode_preview_task.delay"))
            installer_listener = stack.enter_context(ExitStack())
            installer_origin = installer_listener.enter_context(loopback(InstallerHandler))
            worker_origin = stack.enter_context(loopback(WorkerHandler))
            endpoint = stack.enter_context(patch.object(installer, "_connection",
                                                       return_value=(installer_origin, installer_token)))
            stack.enter_context(patch.dict(os.environ, {
                **ENABLE, "MAKERVAULT_CURA_REMOVAL_ENABLED": "1",
                "MAKERVAULT_SLICER_INSTALLER_URL": installer_origin,
                "MAKERVAULT_SLICER_WORKER_URL": worker_origin,
                "MAKERVAULT_SLICER_WORKER_TOKEN": worker_token, "SLICER_WORKER_TOKEN": worker_token,
                "MAKERVAULT_SLICER_WORKER_IMAGE": digest, "MAKERVAULT_SLICER_ENGINE_IMAGE_DIGEST": digest,
                "MAKERVAULT_SLICER_ENGINES_JSON": "", "MAKERVAULT_GITHUB_TOKEN": "",
            }))
            def restart_client():
                # A new installer listener and fresh Django database/socket
                # clients must recover from their durable artifacts only.
                installer_listener.close()
                service.OPERATIONS.clear()
                service._restore_operations()
                new_origin = installer_listener.enter_context(loopback(InstallerHandler))
                endpoint.return_value = (new_origin, installer_token)
                connections.close_all()
                self.client = Client()
                self.client.force_login(owner)

            user = get_user_model()
            owner = user.objects.create_superuser(username="signed-operator")
            other = user.objects.create_superuser(username="foreign-owner")
            printer = Printer.objects.create(owner=owner, name="Test only", model="Ender-3")
            self.client.force_login(owner)
            with requests.Session() as local:
                local.trust_env = False
                self.assertEqual(local.get(installer_origin + "/status", timeout=3).status_code, 403)
            self.install(OLDER)
            old_receipt = self.operation("activate", OLDER, 200)["selection"]["source_receipt_sha256"]
            self.install(CURRENT, action="update")
            self.assertEqual(self.status()["cura_preview_selected_version"], OLDER)
            receipt = self.operation("activate", CURRENT, 200)["selection"]["source_receipt_sha256"]
            self.assertNotEqual(receipt, old_receipt)
            self.assertEqual(self.operation("rollback", OLDER, 200)["selection"]["source_receipt_sha256"], old_receipt)
            self.operation("activate", CURRENT, 200)
            mesh = FileAsset(owner=owner, category="mesh", name="signed-plate.stl",
                             metadata={"extension": ".stl", "original_name": "signed-plate.stl"})
            mesh.file.save(mesh.name, ContentFile((ROOT / "slicer_worker/fixtures/tetrahedron.stl").read_bytes()))
            data = {"engine": "cura", "printer_id": str(printer.pk), "cura_selection": SELECTION,
                    "plate_objects": [{"asset_id": str(mesh.pk), "instance_id": "de911a6d-6101-47c8-b8f6-a24f8b807f64",
                                       "x_mm": 0, "y_mm": 0, "rotation_deg": 0, "scale_percent": 100,
                                       "color": "#77aa99"}]}
            draft = self.create_draft(data)
            job = self.create_draft(data)
            self.assertEqual(draft["settings"]["cura_offline"]["receipt"], receipt)
            with cura_runtime_lease(candidates, CURRENT):
                self.assertEqual(self.operation("remove", CURRENT, 200)["status"], "busy")
            self.assertEqual(self.status()["cura_preview_selected_version"], CURRENT)
            self.assertFalse(self.status()["cura_pending_removals"])
            # Publish via the unmodified API and real Redis transport.
            # Do not start the consumer until the queued removal check runs.
            start = self.client.post(JOBS + job["id"] + "/start/", {}, content_type="application/json")
            self.assertEqual(start.status_code, 202, start.content)
            self.assertEqual(SliceJob.objects.get(pk=job["id"]).status, "queued")
            mutations = len(removal_paths)
            self.operation("remove", CURRENT, 409)
            self.assertEqual(len(removal_paths), mutations, "queued job never reaches installer removal")

            # Embedded Celery runs the actual registered task in an independent
            # consumer thread with a separate DB connection. Nothing calls the
            # slice consumer directly or substitutes the broker.
            with start_worker(celery_app, pool="solo", perform_ping_check=False, shutdown_timeout=100):
                try:
                    self.assertTrue(active.wait(25), "Redis consumer did not reach the leased native worker")
                    self.assertEqual(SliceJob.objects.get(pk=job["id"]).status, "running")
                    with self.assertRaises(CuraRuntimeBusy), cura_runtime_lease(candidates, CURRENT, exclusive=True):
                        self.fail("the running worker must hold its shared runtime lease")
                    self.operation("remove", CURRENT, 409)
                    self.assertEqual(len(removal_paths), mutations)
                finally:
                    proceed.set()
                deadline = monotonic() + 95
                while monotonic() < deadline:
                    consumed = SliceJob.objects.get(pk=job["id"])
                    if consumed.status not in ("queued", "running"):
                        break
                    sleep(.2)
                self.assertEqual(consumed.status, "completed")

            asset = SliceJob.objects.get(pk=job["id"]).output_asset
            self.assertEqual((asset.owner_id, asset.category), (owner.pk, "gcode"))
            self.assertTrue(asset.metadata["embedded_thumbnail_sizes"])
            self.assertFalse(asset.metadata["printer_submission_verified"])
            source = f"/api/files/{asset.pk}/gcode/"
            thumbnail = JOBS + job["id"] + "/thumbnail/"
            before = (self.read_bytes(source + "source/"), self.read_bytes(thumbnail),
                      self.client.get(source + "inspect/").json()["analysis"]["slicer_preview"])
            self.assertIn(b";FLAVOR:Marlin", before[0])
            self.assertGreater(before[2]["segment_count"], 0)
            layer_args = {"z": before[2]["layers"][1]}
            layer = self.client.get(source + "layer/", layer_args)
            self.assertEqual(layer.status_code, 200, layer.content)
            self.assertTrue(layer.json()["segments"])
            self.assertEqual(hashlib.sha256(before[0]).hexdigest(), asset.sha256)

            lose_ack.set()
            self.operation("remove", CURRENT, 503)
            self.assert_pending(receipt)
            self.assertFalse((candidates / CURRENT).exists())
            restart_client()
            self.assertEqual(self.operation("reconcile", CURRENT, 200)["status"], "removed")
            self.assertEqual(removal_paths[mutations:], ["/cura-remove", "/cura-removal-status"])
            self.assertFalse(self.status()["cura_pending_removals"])
            self.assertIsNone(self.status()["cura_preview_selected_version"])
            self.assertEqual([item["version"] for item in self.status()["cura_preview_versions"]], [OLDER])
            detail = self.client.get(JOBS + draft["id"] + "/").json()["job"]
            self.assertEqual(detail["settings"], draft["settings"])
            self.assertFalse(detail["can_slice"])
            refused = self.client.post(JOBS + draft["id"] + "/start/", {}, content_type="application/json")
            self.assertEqual(refused.status_code, 409, refused.content)
            self.assertEqual(before, (self.read_bytes(source + "source/"), self.read_bytes(thumbnail),
                                      self.client.get(source + "inspect/").json()["analysis"]["slicer_preview"]))
            self.assertEqual(self.client.get(source + "layer/", layer_args).json(), layer.json())
            foreign = Client()
            foreign.force_login(other)
            self.assertEqual(foreign.get(source + "source/").status_code, 404)
            self.assertEqual(foreign.get(thumbnail).status_code, 404)
            self.assertEqual(foreign.get(source + "layer/", layer_args).status_code, 404)
            self.install(CURRENT)
            self.assertIsNone(self.status()["cura_preview_selected_version"])
            self.assertEqual(self.operation("activate", CURRENT, 200)["selection"]["source_receipt_sha256"], receipt)
            self.assertTrue(self.client.get(JOBS + draft["id"] + "/").json()["job"]["can_slice"])

            write = cura_removal_journal._write
            def interrupted_write(root, path, record):
                if record["status"] == "removed":
                    raise OSError("simulated interruption before terminal receipt")
                return write(root, path, record)
            mutations = len(removal_paths)
            with patch.object(cura_removal_journal, "_write", side_effect=interrupted_write):
                self.operation("remove", CURRENT, 503)
            token = self.assert_pending(receipt)
            self.assertTrue((candidates / f".cura-retired-{token}" / CURRENT).is_dir())
            self.assertFalse((candidates / CURRENT).exists())
            restart_client()
            self.assertEqual(self.operation("reconcile", CURRENT, 200)["status"], "removed")
            self.assertEqual(removal_paths[mutations:], ["/cura-remove", "/cura-removal-status"])
            self.assertFalse((candidates / f".cura-retired-{token}").exists())
            self.assertFalse(self.status()["cura_pending_removals"])
            self.assertEqual(self.operation("rollback", OLDER, 200)["selection"]["source_receipt_sha256"], old_receipt)
            self.assertFalse(PrinterGcodeSubmission.objects.exists())
            print(f"Cura signed lifecycle via Redis/Celery and PostgreSQL: official release fixture {OLDER}, {CURRENT}; "
                  f"receipts {old_receipt}, {receipt}; private G-code SHA256 {asset.sha256}; "
                  f"thumbnail SHA256 {hashlib.sha256(before[1]).hexdigest()}")

    def create_draft(self, data):
        response = self.client.post(JOBS, data, content_type="application/json")
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["job"]

    def operation(self, action, version, expected):
        response = self.client.post(OPERATIONS, {
            "engine": "cura", "version": version, "action": action, "release_sha256": "0" * 64,
        }, content_type="application/json")
        self.assertEqual(response.status_code, expected, response.content)
        return response.json()

    def status(self):
        response = self.client.get(OPERATIONS)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def install(self, version, action="install"):
        operation = self.operation(action, version, 202)["operation"]
        db = SlicerEngineOperation.objects.get(pk=operation["id"])
        deadline = monotonic() + 150
        while monotonic() < deadline:
            self.status()
            db.refresh_from_db()
            if db.status in ("completed", "failed", "cancelled"):
                break
            sleep(.3)
        self.assertEqual(db.status, "completed", db.status_message)
        self.assertEqual(db.action, action)
        self.assertIn(version, [entry["version"] for entry in self.status()["cura_preview_versions"]])

    def read_bytes(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, url)
        return b"".join(response.streaming_content) if response.streaming else response.content

    def assert_pending(self, receipt):
        row = CuraRuntimeGate.objects.get(version=CURRENT)
        self.assertEqual(row.removal_receipt, receipt)
        self.assertIsNotNone(row.removal_token)
        self.assertEqual(self.status()["cura_pending_removals"], [CURRENT])
        return row.removal_token
