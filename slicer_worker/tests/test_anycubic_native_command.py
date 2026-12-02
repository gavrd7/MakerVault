"""Anycubic native adapter reuses Orca's safety checks, not its CLI quirks."""
import json
import tempfile
from pathlib import Path
from unittest import TestCase

from slicer_worker.orca_runner import orca_command, run_orca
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

    def test_four_native_tools_use_vendor_qualified_oneplate_flags(self):
        import zipfile
        with tempfile.TemporaryDirectory() as name:
            work = Path(name)
            binary = work / "native-cli"
            binary.write_text("#!/bin/sh\\nexit 0\\n")
            binary.chmod(0o700)
            with zipfile.ZipFile(work / "input.3mf", "w") as archive:
                archive.writestr("3D/3dmodel.model", "<model/>")
                archive.writestr("Metadata/model_settings.config",
                    '<config><object id="1"><metadata key="extruder" value="1"/></object>'
                    '<object id="2"><metadata key="extruder" value="2"/></object></config>')
            for name in ("printer", "process", "filament"):
                (work / (name + ".json")).write_text('{"name":"test"}')
            for index in range(4):
                (work / ("filament-%s.json" % index)).write_text('{"name":"test"}')
            from unittest.mock import patch
            with patch("slicer_worker.orca_runner.validate_worker_3mf"):
                command = orca_command(binary, work, native_family="anycubic")
            self.assertEqual(command[command.index("--load-filament-ids") + 1],
                             "1,2,3,4")
            self.assertIn("--allow-multicolor-oneplate", command)
            self.assertNotIn("--load-defaultfila", command)
            with patch("slicer_worker.orca_runner.validate_worker_3mf"):
                ordinary = orca_command(binary, work)
            self.assertNotIn("--allow-multicolor-oneplate", ordinary)
            self.assertNotIn("--load-filament-ids", ordinary)

    def test_unrecognized_native_family_is_rejected(self):
        with tempfile.TemporaryDirectory() as name:
            with self.assertRaises(WorkerError):
                orca_command(Path(name) / "missing", Path(name),
                             native_family="../../host")

    def test_anycubic_companion_metadata_is_not_mistaken_for_second_gcode(self):
        import json
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            binary = work / "emulated-native-cli"
            binary.write_text(
                "#!/bin/sh\n"
                "mkdir -p orca-output\n"
                "printf 'G90\\\\nG1 X1 Y1 E1\\\\n' > orca-output/plate_1.gcode\n"
                "printf 'unread native metadata' > orca-output/plate_1.gcode.metadata\n"
                "printf '{}' > orca-output/result.json\n"
                "exit 0\n"
            )
            binary.chmod(0o700)
            (work / "input.stl").write_bytes(
                (Path(__file__).resolve().parents[1] / "fixtures/tetrahedron.stl").read_bytes()
            )
            for name in ("printer", "filament", "process"):
                (work / (name + ".json")).write_text(json.dumps({"name": name}))
            completed = run_orca(binary, work, timeout_seconds=10, native_family="anycubic")
            self.assertEqual(completed["status"], "completed")
            self.assertIn(b"G1", (work / "output.gcode").read_bytes())

    def test_orca_still_rejects_anycubic_specific_companion(self):
        import json
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            binary = work / "emulated-native-cli"
            binary.write_text(
                "#!/bin/sh\n"
                "mkdir -p orca-output\n"
                "printf 'G1 X1 Y1 E1\\\\n' > orca-output/plate_1.gcode\n"
                "printf 'native metadata' > orca-output/plate_1.gcode.metadata\n"
                "exit 0\n"
            )
            binary.chmod(0o700)
            (work / "input.stl").write_bytes(
                (Path(__file__).resolve().parents[1] / "fixtures/tetrahedron.stl").read_bytes()
            )
            for name in ("printer", "filament", "process"):
                (work / (name + ".json")).write_text(json.dumps({"name": name}))
            with self.assertRaisesRegex(WorkerError, "exactly one G-code"):
                run_orca(binary, work, timeout_seconds=10)
