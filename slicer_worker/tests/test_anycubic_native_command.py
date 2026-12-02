"""Anycubic native adapter reuses Orca's safety checks, not its CLI quirks."""
import json
import tempfile
from pathlib import Path
from unittest import TestCase

from slicer_worker.orca_runner import orca_command
from slicer_worker.runner import WorkerError


class AnycubicNativeCommandTests(TestCase):
    def test_pinned_single_material_stl_uses_tested_anycubic_flags(self):
        with tempfile.TemporaryDirectory() as name:
            work = Path(name)
            executable = work / "AnycubicSlicerNext"
            executable.write_bytes(b"fixture executable")
            executable.chmod(0o700)
            source = Path(__file__).resolve().parents[1] / "fixtures/tetrahedron.stl"
            (work / "input.stl").write_bytes(source.read_bytes())
            for filename, kind in (("printer.json", "machine"),
                                   ("process.json", "process"),
                                   ("filament.json", "filament")):
                (work / filename).write_text(json.dumps({"type": kind, "name": kind}))
            command = orca_command(executable, work, native_family="anycubic")
            self.assertEqual(command[0], str(executable))
            self.assertEqual(command[command.index("--slice") + 1], "0")
            self.assertIn("--ensure-on-bed", command)
            self.assertNotIn("--load-defaultfila", command)
            self.assertIn("--load-settings", command)
            self.assertIn("--load-filaments", command)
            old = orca_command(executable, work)
            self.assertEqual(old[old.index("--slice") + 1], "1")
            self.assertIn("--load-defaultfila", old)
            self.assertNotIn("--ensure-on-bed", old)

    def test_unrecognized_native_family_is_rejected(self):
        with tempfile.TemporaryDirectory() as name:
            with self.assertRaises(WorkerError):
                orca_command(Path(name) / "missing", Path(name),
                             native_family="../../host")
