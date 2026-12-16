import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from slicer_worker import cura_version_store as store
from slicer_worker.runner import WorkerError


class CuraVersionStoreTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    @staticmethod
    def stage(version, target, **kwargs):
        target.mkdir()
        (target / store.RECEIPT_NAME).write_bytes(version.encode())

    @staticmethod
    def qualify(runtime, version, **kwargs):
        return dict(schema_version=1, version=version,
                    fixture_sha256=store._FIXTURE_SHA256,
                    source_receipt_sha256=kwargs["expected_receipt_sha256"],
                    status="baseline_qualified", candidate_only=True,
                    gcode_sha256="a"*64, gcode_bytes=100, deposition_moves=20)

    @patch.object(store, "verify_cura_source_receipt")
    def test_multiple_versions_and_idempotent_publication(self, verify):
        with patch.object(store, "_stage_official_cura_candidate", side_effect=self.stage) as stage:
            with patch.object(store, "qualify_cura_runtime", side_effect=self.qualify):
                for version in ("5.14.0", "5.15.0", "5.14.0"):
                    runtime, report = store.publish_cura_version(self.root, version)
                    self.assertEqual(runtime, self.root / version / version)
                    self.assertEqual(report["source_receipt_sha256"],
                                     hashlib.sha256(version.encode()).hexdigest())
                    self.assertTrue(report["candidate_only"])
                self.assertEqual(stage.call_count, 2)
        self.assertEqual(verify.call_count, 3)

    @patch.object(store, "_stage_official_cura_candidate", side_effect=stage)
    @patch.object(store, "qualify_cura_runtime", side_effect=WorkerError("failed"))
    def test_failure_does_not_publish(self, qualify, stage):
        with self.assertRaises(WorkerError):
            store.publish_cura_version(self.root, "5.14.0")
        self.assertFalse((self.root / "5.14.0").exists())
        self.assertEqual([p.name for p in self.root.iterdir()], [".publish.lock"])

    def test_invalid_version_and_writable_store_rejected(self):
        with self.assertRaises(WorkerError):
            store.publish_cura_version(self.root, "../5.14.0")
        self.root.chmod(0o777)
        with self.assertRaises(WorkerError):
            store.publish_cura_version(self.root, "5.14.0")

    @patch.object(store, "verify_cura_source_receipt", side_effect=WorkerError("tampered"))
    def test_invalid_existing_version_is_not_overwritten(self, verify):
        version = "5.14.0"
        with patch.object(store, "_stage_official_cura_candidate", side_effect=self.stage):
            with patch.object(store, "qualify_cura_runtime", side_effect=self.qualify):
                with self.assertRaises(WorkerError):
                    store.publish_cura_version(self.root, version)
        self.assertFalse((self.root / version).exists())


class CuraVersionInventoryTests(CuraVersionStoreTests):
    @patch.object(store, "verify_cura_source_receipt")
    def test_inventory_is_sorted_and_candidate_only(self, verify):
        with patch.object(store, "_stage_official_cura_candidate", side_effect=self.stage):
            with patch.object(store, "qualify_cura_runtime", side_effect=self.qualify):
                for version in ("5.15.0", "5.14.0"):
                    store.publish_cura_version(self.root, version)
        items = store.list_qualified_cura_versions(self.root)
        self.assertEqual([row["version"] for row in items], ["5.14.0", "5.15.0"])
        self.assertTrue(all(row["candidate_only"] for row in items))
        self.assertTrue(all(row["status"] == "baseline_qualified" for row in items))

    @patch.object(store, "verify_cura_source_receipt")
    def test_corrupt_report_and_untrusted_version_are_not_eligible(self, verify):
        with patch.object(store, "_stage_official_cura_candidate", side_effect=self.stage):
            with patch.object(store, "qualify_cura_runtime", side_effect=self.qualify):
                store.publish_cura_version(self.root, "5.14.0")
        path = self.root / "5.14.0" / "qualification.json"
        path.unlink()
        path.write_text('{"status":"baseline_qualified"}')
        items = store.list_qualified_cura_versions(self.root)
        self.assertEqual(items, ({"version": "5.14.0", "status": "invalid", "candidate_only": True},))
        with self.assertRaises(WorkerError):
            store.read_qualified_cura_version(self.root, "5.14.0")

    @patch.object(store, "verify_cura_source_receipt")
    def test_unexpected_report_key_and_wrong_baseline_are_rejected(self, verify):
        import json
        with patch.object(store, "_stage_official_cura_candidate", side_effect=self.stage):
            with patch.object(store, "qualify_cura_runtime", side_effect=self.qualify):
                store.publish_cura_version(self.root, "5.14.0")
        path = self.root / "5.14.0" / "qualification.json"
        original = json.loads(path.read_text())
        for change in (dict(extra="not reviewed"), dict(fixture_sha256="0" * 64)):
            item = {**original, **change}
            path.unlink()
            path.write_text(json.dumps(item))
            with self.assertRaises(WorkerError):
                store.read_qualified_cura_version(self.root, "5.14.0")

    @patch.object(store, "verify_cura_source_receipt")
    def test_opt_in_publishes_readonly_runtime_without_activating_it(self, verify):
        import os
        self.root = self.root / "cura-versions"
        self.root.mkdir(mode=0o700)
        with (patch.object(store, "_stage_official_cura_candidate", side_effect=self.stage),
              patch.object(store, "qualify_cura_runtime", side_effect=self.qualify),
              patch("slicer_worker.combined_service.INSTALLER_UID", os.geteuid())):
            store.publish_cura_version(self.root, "5.14.0")
            self.assertEqual(self.root.stat().st_mode & 0o777, 0o700)
            runtime, report = store.publish_cura_version(self.root, "5.14.0", share_with_worker=True)
            self.assertEqual(self.root.stat().st_mode & 0o777, 0o711)
            self.assertEqual((runtime.parent/"qualification.json").stat().st_mode & 0o777, 0o444)
            self.assertEqual(store.read_worker_cura_version(self.root, "5.14.0"), (runtime, report))
            (runtime / store.RECEIPT_NAME).chmod(0o666)
            with self.assertRaises(WorkerError):
                store.read_worker_cura_version(self.root, "5.14.0")
        self.assertFalse((self.root.parent / "active.json").exists())


class CuraPreviewSelectionTests(CuraVersionStoreTests):
    @patch.object(store, "verify_cura_source_receipt")
    def test_explicit_selection_and_rollback_keep_both_versions(self, verify):
        self.assertIsNone(store.read_cura_preview_selection(self.root))
        with (patch.object(store, "_stage_official_cura_candidate", side_effect=self.stage),
              patch.object(store, "qualify_cura_runtime", side_effect=self.qualify)):
            for version in ("5.14.0", "5.15.0"):
                store.publish_cura_version(self.root, version)
        self.assertIsNone(store.read_cura_preview_selection(self.root))
        for version in ("5.15.0", "5.14.0"):
            selected = store.select_cura_preview_version(self.root, version)
            self.assertEqual(selected["version"], version)
            self.assertTrue(selected["candidate_only"])
            self.assertEqual(store.read_cura_preview_selection(self.root), selected)
        with self.assertRaises(WorkerError):
            store.select_cura_preview_version(self.root, "5.16.0")
        self.assertEqual(store.read_cura_preview_selection(self.root), selected)
        self.assertEqual(len(store.list_qualified_cura_versions(self.root)), 2)
        self.assertFalse((self.root / "active.json").exists())

    @patch.object(store, "verify_cura_source_receipt")
    def test_profile_inventory_verifies_selected_version_once_per_request(self, verify):
        import json
        from slicer_worker.cura_profile_service import read_installed_cura_profiles

        root = self.root / "cura-versions"
        root.mkdir(mode=0o700)
        with (patch.object(store, "_stage_official_cura_candidate", side_effect=self.stage),
              patch.object(store, "qualify_cura_runtime", side_effect=self.qualify)):
            for version in ("5.14.0", "5.15.0"):
                store.publish_cura_version(root, version)
        selected = store.select_cura_preview_version(root, "5.15.0")
        payload = {"engine": "cura", "action": "versions"}
        verify.reset_mock()
        result = read_installed_cura_profiles(self.root, payload)
        self.assertEqual(result["selection"], selected)
        self.assertCountEqual([call.args[1] for call in verify.call_args_list],
                              ["5.14.0", "5.15.0"])

        (root / "preview-selection.json").write_text(json.dumps({
            **selected, "source_receipt_sha256": "0" * 64,
        }))
        verify.reset_mock()
        next_result = read_installed_cura_profiles(self.root, payload)
        self.assertEqual(next_result["versions"], result["versions"])
        self.assertIsNone(next_result["selection"])
        self.assertCountEqual([call.args[1] for call in verify.call_args_list],
                              ["5.14.0", "5.15.0"])
        with self.assertRaises(WorkerError):
            store.read_cura_preview_selection(root)

        (root / "preview-selection.json").write_text(json.dumps(selected))
        verified_payload = read_installed_cura_profiles(self.root, payload)
        self.assertEqual(verified_payload["selection"], selected)

        def invalid_receipt(runtime, version, **kwargs):
            if version == "5.15.0":
                raise WorkerError("receipt no longer verifies")

        verify.side_effect = invalid_receipt
        corrupted = read_installed_cura_profiles(self.root, payload)
        self.assertIsNone(corrupted["selection"])
        self.assertEqual(corrupted["versions"][1]["status"], "invalid")

    @patch.object(store, "verify_cura_source_receipt")
    def test_tampered_selection_fails_closed(self, verify):
        import json
        with (patch.object(store, "_stage_official_cura_candidate", side_effect=self.stage),
              patch.object(store, "qualify_cura_runtime", side_effect=self.qualify)):
            store.publish_cura_version(self.root, "5.14.0")
        selected = store.select_cura_preview_version(self.root, "5.14.0")
        path = self.root / "preview-selection.json"
        for change in ({"candidate_only": False}, {"source_receipt_sha256": "0" * 64},
                       {"version": "../5.14.0"}):
            path.write_text(json.dumps({**selected, **change}))
            with self.assertRaises(WorkerError):
                store.read_cura_preview_selection(self.root)
