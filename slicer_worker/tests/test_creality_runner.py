"""Creality CLI contract tests do not need an installed Creality binary."""
import json
from hashlib import sha256
import struct
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from slicer_worker.creality_runner import (
    creality_command, run_creality, _cli_failure_reason, _cli_validation_category,
    _require_reviewed_expanded_runtime,
)
from slicer_worker.runner import WorkerError


def one_triangle_stl():
    return b"MakerVault fixture".ljust(80, b" ") + struct.pack("<I", 1) + struct.pack(
        "<12fH", 0, 0, 1, 0, 0, 0, 10, 0, 0, 0, 10, 0, 0
    )


class CrealityCommandTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.binary = self.root / "creality-print"
        self.binary.write_bytes(b"test fixture")
        self.binary.chmod(0o700)
        (self.root / "input.stl").write_bytes(one_triangle_stl())
        for kind in ("printer", "filament", "process"):
            (self.root / (kind + ".json")).write_text(json.dumps({"name": kind}))

    def test_expanded_runtime_binds_the_native_elf_not_just_its_launcher(self):
        from backend.core.slicer_creality_qualification import ReviewedCrealityAsset

        native = self.root / "bin" / "CrealityPrint"
        native.parent.mkdir()
        native.write_bytes(b"reviewed native executable")
        asset = ReviewedCrealityAsset(
            "1234", "0" * 64, sha256(self.binary.read_bytes()).hexdigest(),
            sha256(native.read_bytes()).hexdigest(),
        )
        with patch("backend.core.slicer_creality_qualification.reviewed_creality_assets",
                   return_value=(asset,)):
            _require_reviewed_expanded_runtime(self.binary, "7.3.2")
            native.write_bytes(b"different native executable")
            with self.assertRaisesRegex(WorkerError, "reviewed official engine build"):
                _require_reviewed_expanded_runtime(self.binary, "7.3.2")

    def test_uses_creality_731_accepted_cli_flags(self):
        cmd = creality_command(self.binary, self.root)
        self.assertIn("--load-settings", cmd)
        self.assertIn("--load-filaments", cmd)
        self.assertIn("--need-gcode-file", cmd)
        self.assertNotIn("--load_settings", cmd)
        self.assertNotIn("--load_filaments", cmd)
        self.assertEqual(cmd[-1], str(self.root / "input.stl"))

    def test_placed_single_filament_plate_uses_native_stl_preset_and_keeps_positions(self):
        (self.root / "creality-placed-stl.marker").write_text("v1")
        with patch("slicer_worker.creality_runner.validate_stl") as validate:
            command = creality_command(self.binary, self.root)
        self.assertIn("--load-settings", command)
        self.assertIn("--load-filaments", command)
        self.assertNotIn("--arrange", command)
        self.assertEqual(command[-1], str(self.root / "input.stl"))
        validate.assert_called_once()
        self.assertEqual(validate.call_args.kwargs["max_triangles"], 1_500_000)

    def test_placed_stl_cannot_combine_with_native_project_or_material_map(self):
        (self.root / "creality-placed-stl.marker").write_text("v1")
        (self.root / "creality-material-map.json").write_text("{}")
        with self.assertRaisesRegex(WorkerError, "cannot activate"):
            creality_command(self.binary, self.root)
        (self.root / "creality-material-map.json").unlink()
        (self.root / "creality-placed-stl.marker").write_text("wrong")
        with self.assertRaisesRegex(WorkerError, "Invalid Creality placed"):
            creality_command(self.binary, self.root)

    def test_unsafe_profile_and_inherited_parent_rejected(self):
        (self.root / "process.json").write_text(json.dumps({"post_process": "touch /tmp/unsafe"}))
        with self.assertRaises(WorkerError):
            creality_command(self.binary, self.root)
        (self.root / "process.json").write_text(json.dumps({"inherits": "unbundled-parent"}))
        with self.assertRaises(WorkerError):
            creality_command(self.binary, self.root)

    def test_network_preferences_removed_only_from_temporary_creality_profile(self):
        path = self.root / "printer.json"
        original = {
            "name": "K2", "print_host": "192.0.2.5",
            "printhost_apikey": "not-a-real-token",
            "machine_start_gcode": "G28",
        }
        path.write_text(json.dumps(original))
        cmd = creality_command(self.binary, self.root)
        cleaned = json.loads(path.read_text())
        self.assertNotIn("print_host", cleaned)
        self.assertNotIn("printhost_apikey", cleaned)
        self.assertEqual(cleaned["machine_start_gcode"], "G28")
        self.assertIn("--cli", cmd)
        # The initial source payload remains unchanged in memory.
        self.assertEqual(original["print_host"], "192.0.2.5")

    def test_post_processing_commands_still_rejected(self):
        path = self.root / "printer.json"
        path.write_text(json.dumps({
            "print_host": "192.0.2.5",
            "post_process_scripts": ["touch /tmp/unsafe"],
        }))
        with self.assertRaisesRegex(WorkerError, "blocked post-processing"):
            creality_command(self.binary, self.root)

    def test_cli_diagnostics_are_safe_categories_only(self):
        self.assertEqual(
            _cli_failure_reason(b"qt.qpa.plugin: Could not load the Qt platform plugin"),
            "Creality Print CLI could not initialise its headless Qt platform.")
        self.assertEqual(
            _cli_failure_reason(b"error while loading shared libraries: libXYZ.so"),
            "Creality Print CLI is missing a runtime library.")
        self.assertEqual(
            _cli_failure_reason(b"failed to load settings from secret/private/location"),
            "Creality Print CLI could not load a native preset.")
        self.assertEqual(
            _cli_failure_reason(b"unexpected details with /private/location and token=test"),
            "Creality Print failed to slice using the selected native profiles.")

    def test_creality_cli_parser_diagnostics_are_classified(self):
        self.assertEqual(
            _cli_failure_reason(b"error: Only one CLI command may be specified"),
            "Creality Print CLI received conflicting commands.")
        self.assertEqual(
            _cli_failure_reason(b"error: No CLI command was specified"),
            "Creality Print CLI did not recognise a slicing command.")
        self.assertEqual(
            _cli_failure_reason(b"CLI parameter parsing failed"),
            "Creality Print CLI rejected its command-line parameters.")

    def test_linux_254_is_reported_as_invalid_cli_parameters(self):
        class FakeProcess:
            pid = 123
            returncode = 254
            def communicate(self, timeout=None):
                return None, None
        with patch("slicer_worker.creality_runner.subprocess.Popen",
                   return_value=FakeProcess()):
            with self.assertRaisesRegex(
                WorkerError, "command-line parameters"
            ):
                run_creality(self.binary, self.root)

    def test_native_validation_topic_is_classified_without_raw_details(self):
        self.assertEqual(
            _cli_validation_category(
                b"got error when validate: prime tower is outside the print bed"),
            "prime-tower",
        )
        self.assertEqual(
            _cli_validation_category(
                b"got error when validate: extrusion width is outside range"),
            "line-width",
        )
        self.assertIsNone(_cli_validation_category(
            b"got error when validate: /private/home/secret field XYZ invalid"))
        self.assertIsNone(_cli_validation_category(
            b"Creality Print failed with a generic exit code"))

    def test_linux_205_includes_native_validation_code_without_raw_output(self):
        class FakeProcess:
            pid = 123
            returncode = 205
            def communicate(self, timeout=None):
                return None, None
        with patch("slicer_worker.creality_runner.subprocess.Popen",
                   return_value=FakeProcess()):
            with self.assertRaisesRegex(WorkerError, "native 3MF slicing parameters") as result:
                run_creality(self.binary, self.root)
        self.assertEqual(result.exception.cli_exit_code, 205)

    def test_other_exit_codes_preserve_numeric_status(self):
        class FakeProcess:
            pid = 123
            returncode = 201
            def communicate(self, timeout=None):
                return None, None
        with patch("slicer_worker.creality_runner.subprocess.Popen",
                   return_value=FakeProcess()):
            with self.assertRaises(WorkerError) as result:
                run_creality(self.binary, self.root)
        self.assertEqual(result.exception.cli_exit_code, 201)

    def test_native_creality_3mf_uses_no_external_profiles_or_stl_arrangement(self):
        (self.root / "input.stl").unlink()
        (self.root / "input.3mf").write_bytes(b"bounded test archive")
        (self.root / "creality-native-project.marker").write_text("v1")
        with patch("slicer_worker.creality_runner.validate_creality_project",
                   return_value=True):
            command = creality_command(self.binary, self.root)
        self.assertIn("--need-gcode-file", command)
        self.assertNotIn("--load-settings", command)
        self.assertNotIn("--load-filaments", command)
        self.assertNotIn("--load-filament-ids", command)
        self.assertEqual(command[-1], str(self.root / "input.3mf"))

    def test_two_filament_multi_stl_cli_arguments(self):
        for i in range(2):
            (self.root / f"input-{i}.stl").write_bytes(one_triangle_stl())
            (self.root / f"filament-{i}.json").write_text(
                json.dumps({"name": f"filament-{i}"}))
        (self.root / "creality-material-map.json").write_text(json.dumps({
            "model_count": 2, "filament_count": 2, "tool_ids": [2, 1],
        }))
        command = creality_command(self.binary, self.root)
        self.assertEqual(command[command.index("--load-filament-ids") + 1], "2,1")
        self.assertEqual(
            command[command.index("--load-filaments") + 1],
            str(self.root / "filament-0.json") + ";" +
            str(self.root / "filament-1.json"))
        self.assertEqual(command[-2:], [
            str(self.root / "input-0.stl"), str(self.root / "input-1.stl")])

    def test_missing_multi_stl_or_filament_is_rejected(self):
        for i in range(2):
            (self.root / f"input-{i}.stl").write_bytes(one_triangle_stl())
            (self.root / f"filament-{i}.json").write_text(
                json.dumps({"name": f"filament-{i}"}))
        (self.root / "creality-material-map.json").write_text(json.dumps({
            "model_count": 2, "filament_count": 2, "tool_ids": [1, 2],
        }))
        (self.root / "filament-1.json").unlink()
        with self.assertRaises(WorkerError):
            creality_command(self.binary, self.root)

    def test_real_output_required_before_declaring_success(self):
        class FakeProcess:
            pid = 123
            returncode = 0
            def communicate(self, timeout=None):
                return b"", b""
        with patch("slicer_worker.creality_runner.subprocess.Popen", return_value=FakeProcess()):
            with self.assertRaisesRegex(WorkerError, "output directory"):
                run_creality(self.binary, self.root)

    def test_fixed_success_receipt_for_mock_subprocess(self):
        root = self.root
        class FakeProcess:
            pid = 123
            returncode = 0
            def communicate(self, timeout=None):
                out = root / "creality-output"
                out.mkdir()
                (out / "output.gcode").write_bytes(b"; generated test only\nG1 X1 Y2 E1\n")
                return b"", b""
        with patch("slicer_worker.creality_runner.subprocess.Popen", return_value=FakeProcess()) as spawn:
            result = run_creality(self.binary, self.root)
        self.assertEqual(result["status"], "completed")
        self.assertGreater(result["bytes"], 10)
        self.assertTrue(spawn.call_args.kwargs["start_new_session"])
        self.assertNotIn("SHELL", spawn.call_args.kwargs["env"])
