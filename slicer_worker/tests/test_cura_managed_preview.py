"""Managed Cura preview uses the existing operation queue without activating Cura."""
from io import BytesIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from slicer_worker import cura_installer_adapter, cura_version_store
from slicer_worker import engine_installer_service as installer
from slicer_worker.cura_profile_service import read_installed_cura_profiles
from slicer_worker.runner import WorkerError


class ManagedCuraPreviewTests(unittest.TestCase):
    def request(self, payload, *, authenticated=True):
        raw = json.dumps(payload).encode()
        handler = installer.Handler.__new__(installer.Handler)
        handler.path = "/cura-preview-install"
        handler.headers = {"Content-Length": str(len(raw))}
        handler.rfile = BytesIO(raw)
        handler.authenticated = lambda: authenticated
        replies = []
        handler.respond = lambda code, data: replies.append((code, data))
        handler.do_POST()
        self.assertEqual(len(replies), 1)
        return replies[0]

    @patch.object(installer, "start_cura_preview")
    def test_installer_only_accepts_an_authenticated_exact_version_selector(self, start):
        self.assertEqual(self.request({"version": "5.14.0"}, authenticated=False)[0], 403)
        self.assertEqual(self.request({"version": "5.14.0", "url": "https://example.invalid"})[0], 400)
        start.assert_not_called()
        start.return_value = {"status": "queued"}
        self.assertEqual(self.request({"version": "5.14.0"})[0], 202)
        start.assert_called_once_with("5.14.0")

    @patch.object(cura_installer_adapter, "managed_cura_preview_available", return_value=True)
    def test_exact_tag_gate_and_shared_queue(self, available):
        with (patch.object(installer, "OPERATIONS", {}), patch.object(installer, "_persist_operations"),
              patch.object(installer, "Thread") as launch):
            for version in ("../5.14.0", "v5.14.0", "5.14.0-beta", 5140):
                with self.assertRaises(ValueError):
                    installer.start_cura_preview(version)
            self.assertEqual(installer.OPERATIONS, {})
            op = installer.start_cura_preview("5.14.0")
            self.assertEqual(op["status"], "queued")
            self.assertEqual(op["engine"], "cura")
            launch.assert_called_once_with(target=installer._install_cura_preview,
                                           args=(op["id"], "5.14.0"), daemon=True)
            with self.assertRaises(ValueError):
                installer.start_cura_preview("5.15.0")
            available.return_value = False
            installer.OPERATIONS.clear()
            with self.assertRaises(ValueError):
                installer.start_cura_preview("5.14.0")

    @patch.object(cura_installer_adapter, "managed_cura_preview_available", return_value=True)
    def test_install_publishes_only_to_private_version_store(self, _ready):
        with (tempfile.TemporaryDirectory() as temp, patch.object(installer, "STORE", Path(temp)),
              patch.object(cura_version_store, "publish_cura_version") as publish,
              patch.object(installer, "_write_operation") as status):
            with patch.dict(os.environ):
                os.environ.pop("MAKERVAULT_CURA_PREVIEW_SLICING", None)
                installer._install_cura_preview("operation", "5.14.0")
            root = Path(temp) / "cura-versions"
            self.assertEqual(root.stat().st_mode & 0o777, 0o700)
            publish.assert_called_once_with(root, "5.14.0", restrict_native_network=True, share_with_worker=True)
            self.assertEqual(status.call_args.kwargs["status"], "completed")
            self.assertEqual(list(Path(temp).iterdir()), [root])
            publish.reset_mock()
            with patch.dict(os.environ, {"MAKERVAULT_CURA_PREVIEW_SLICING":"0"}):
                installer._install_cura_preview("off", "5.14.0")
            publish.assert_called_once_with(root, "5.14.0", restrict_native_network=True)
            publish.side_effect = WorkerError("internal fixture details")
            with self.assertLogs(installer.LOGGER, level="ERROR"):
                installer._install_cura_preview("next", "5.15.0")
            self.assertEqual(status.call_args.kwargs["status"], "failed")
            self.assertNotIn("internal fixture details", status.call_args.kwargs["message"])

    def test_empty_preview_inventory_does_not_imply_installer_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            result = read_installed_cura_profiles(temp, {"engine": "cura", "action": "versions"})
            self.assertEqual(result["versions"], ())
            self.assertFalse((Path(temp) / "cura-versions").exists())

    def test_restart_recovers_managed_cura_operation(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(installer, "OPERATIONS", {}):
            journal = Path(temp) / "operations.json"
            operation_id = "3c6532b9-47a7-48cc-b087-290173ad4d56"
            journal.write_text(json.dumps([{"id": operation_id, "engine": "cura",
                "version": "5.14.0", "action": "install", "status": "downloading"}]))
            with patch.object(installer, "OPERATION_FILE", journal):
                installer._restore_operations()
            self.assertEqual(installer.OPERATIONS[operation_id]["status"], "failed")
