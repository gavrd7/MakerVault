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
