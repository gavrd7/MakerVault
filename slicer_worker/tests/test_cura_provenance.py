"""Source-sealed native manifests must not change after Cura qualification."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from slicer_worker import cura_provenance as tested
from slicer_worker.cura_runtime_libraries import REQUIRED_LIBRARIES
from slicer_worker.runner import WorkerError


class CuraManifestTreeReceiptTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "5.14.0"
        self.root.mkdir()
        (self.root / "resources").mkdir()
        (self.root / "resources" / "definitions").mkdir()
        (self.root / "resources" / "definitions" / "fdmprinter.def.json").write_text(
            '{"name":"Base","version":2}',
        )

    def snapshot(self):
        runtime = SimpleNamespace(
            version="5.14.0", loader_mode="system-elf",
            binary_sha256="a" * 64,
            library_hashes={key: "a" * 64 for key in REQUIRED_LIBRARIES},
        )
        with patch.object(tested, "read_staged_cura_runtime", return_value=runtime):
            with patch.object(tested, "read_cura_resource_manifest", return_value={}):
                original_digest = tested._digest
                def digest(path, maximum):
                    # Synthetic signed binary/library fixture digests are
                    # mocked, but resource and manifest trees must hash real
                    # bytes so tampering is observable in the regression.
                    if (path.is_relative_to(self.root / "resources")
                            or path.is_relative_to(self.root / "runtime-manifests")):
                        return original_digest(path, maximum)
                    return ("a" * 64, 10)
                with patch.object(tested, "_digest", side_effect=digest):
                    return tested._snapshot(self.root, "5.14.0")

    def test_no_machine_manifest_is_explicitly_bound(self):
        receipt = self.snapshot()
        self.assertIsNone(receipt["machine_manifest_tree_sha256"])

    def test_new_or_modified_printer_contract_changes_sealed_source(self):
        before = self.snapshot()
        folder = self.root / "runtime-manifests"
        folder.mkdir()
        record = folder / "creality_ender3.json"
        record.write_text('{"machine":"creality_ender3"}')
        after = self.snapshot()
        self.assertNotEqual(before["machine_manifest_tree_sha256"],
                            after["machine_manifest_tree_sha256"])
        record.write_text('{"machine":"another_printer"}')
        changed = self.snapshot()
        self.assertNotEqual(after["machine_manifest_tree_sha256"],
                            changed["machine_manifest_tree_sha256"])

    def test_symlinked_printer_manifest_directory_is_refused(self):
        outside = self.root.parent / "external"
        outside.mkdir()
        (self.root / "runtime-manifests").symlink_to(
            outside, target_is_directory=True,
        )
        with self.assertRaises(WorkerError):
            self.snapshot()

    def test_linked_printer_contract_is_refused(self):
        folder = self.root / "runtime-manifests"
        folder.mkdir()
        (folder / "machine.json").symlink_to(
            self.root / "resources" / "definitions" / "fdmprinter.def.json",
        )
        with self.assertRaises(WorkerError):
            self.snapshot()
