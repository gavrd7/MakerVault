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
