import json
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from slicer_worker import cura_removal_journal as journal
from slicer_worker.runner import WorkerError


class CuraRemovalJournalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.version = "5.14.0"
        self.receipt = "a" * 64
        self.token = str(uuid.uuid4())
        self.identity = dict(version=self.version, receipt=self.receipt, token=self.token)
        self.path = self.root / (".cura-removal-" + self.token + ".json")
        self.quarantine = self.root / (".cura-retired-" + self.token)
        self.addCleanup(patch.stopall)
        patch.object(journal, "_store", side_effect=lambda root, version: root).start()

    def record(self, status):
        journal._write(self.root, self.path, {**self.identity, "status": status})

    def status(self):
        return journal.removal_status(self.root, **self.identity)["status"]

    def test_unknown_does_not_mutate(self):
        self.assertEqual(self.status(), "unknown")
        self.assertFalse(self.path.exists())

    def test_duplicate_terminal_request_never_retires_again(self):
        self.record("removed")
        with patch.object(journal, "retire_cura_version") as retire:
            self.assertEqual(journal.request_removal(self.root, **self.identity)["status"], "removed")
            retire.assert_not_called()

    def test_interrupted_before_rename_restores_selection(self):
        self.record("pending")
        (self.root / self.version).mkdir()
        self.quarantine.mkdir(mode=0o700)
        selection = {"version": self.version, "source_receipt_sha256": self.receipt,
                     "candidate_only": True}
        (self.quarantine / "selection.json").write_text(json.dumps(selection))
        with patch("slicer_worker.cura_version_store.read_qualified_cura_version",
                   return_value=(None, {"source_receipt_sha256": self.receipt})):
            self.assertEqual(self.status(), "busy")
        self.assertEqual(json.loads((self.root / "preview-selection.json").read_text()), selection)
        self.assertTrue((self.root / self.version).is_dir())

    def test_pending_cleanup_refused(self):
        self.record("pending")
        self.quarantine.mkdir(mode=0o700)
        with self.assertRaises(WorkerError):
            journal.cleanup_retired_version(self.root, **self.identity)
        self.assertTrue(self.quarantine.exists())

    def test_terminal_cleanup_preserves_published_version_and_journal(self):
        self.record("removed")
        self.quarantine.mkdir(mode=0o700)
        (self.quarantine / self.version).mkdir()
        (self.root / self.version).mkdir()
        journal.cleanup_retired_version(self.root, **self.identity)
        self.assertFalse(self.quarantine.exists())
        self.assertTrue((self.root / self.version).is_dir())
        self.assertEqual(self.status(), "removed")

    def test_symlink_quarantine_refused(self):
        self.record("removed")
        published = self.root / self.version
        published.mkdir()
        self.quarantine.symlink_to(published, target_is_directory=True)
        with self.assertRaises(WorkerError):
            journal.cleanup_retired_version(self.root, **self.identity)
        self.assertTrue(published.is_dir())

    def test_real_retirement_respects_worker_lease_and_preserves_other_version(self):
        from slicer_worker.cura_runtime_lock import cura_runtime_lease
        root = self.root / "cura-versions"
        root.mkdir()
        (root / self.version).mkdir()
        other = root / "5.13.0"
        other.mkdir()
        selection = {"version": self.version, "source_receipt_sha256": self.receipt,
                     "candidate_only": True}
        (root / "preview-selection.json").write_text(json.dumps(selection))
        with patch("slicer_worker.cura_version_store.read_qualified_cura_version",
                   return_value=(None, {"source_receipt_sha256": self.receipt})):
            with cura_runtime_lease(root, self.version):
                result = journal.request_removal(root, **self.identity)
                self.assertEqual(result["status"], "busy")
                self.assertTrue((root / self.version).is_dir())
                self.assertTrue((root / "preview-selection.json").exists())
            identity = {**self.identity, "token": str(uuid.uuid4())}
            result = journal.request_removal(root, **identity)
            self.assertEqual(result["status"], "removed")
            self.assertFalse((root / self.version).exists())
            self.assertFalse((root / "preview-selection.json").exists())
            journal.cleanup_retired_version(root, **identity)
            self.assertTrue(other.is_dir())
            self.assertEqual(journal.removal_status(root, **identity)["status"], "removed")
