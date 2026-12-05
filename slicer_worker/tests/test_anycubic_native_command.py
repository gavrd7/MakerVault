"""Anycubic native adapter reuses Orca's safety checks, not its CLI quirks."""
import json
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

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
            binary.write_text("#!/bin/sh\nexit 0\n")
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
            self.assertNotIn("--load-filament-ids", command)
            self.assertIn("--allow-multicolor-oneplate", command)
            self.assertNotIn("--load-defaultfila", command)
            with patch("slicer_worker.orca_runner.validate_worker_3mf"):
                ordinary = orca_command(binary, work)
            self.assertNotIn("--allow-multicolor-oneplate", ordinary)
            self.assertNotIn("--load-filament-ids", ordinary)

    def test_painted_modifier_research_builds_bounded_two_tool_native_command(self):
        import zipfile
        from xml.etree import ElementTree as ET
        from slicer_worker.tests.test_anycubic_painted_modifier_validator import painted_modifier
        from slicer_worker.tests.test_anycubic_native_project import AnycubicNativeProjectTests
        preset = AnycubicNativeProjectTests(
            "test_native_project_preserves_placement_and_palette")
        preset.setUp()
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            executable = work / "anycubic-native"
            executable.write_text("#!/bin/sh\\nexit 0\\n")
            executable.chmod(0o700)
            (work / "input.3mf").write_bytes(painted_modifier())
            for name, blob in (
                ("printer.json", preset.printer),
                ("process.json", preset.process),
                ("filament.json", preset.filaments[0]),
                ("filament-0.json", preset.filaments[0]),
                ("filament-1.json", preset.filaments[1]),
            ):
                (work / name).write_text(json.dumps(blob))
            (work / "native-modifier-project.marker").write_bytes(b"v1")
            (work / "anycubic-modifier-colour-research.marker").write_bytes(b"v1")
            with self.assertRaises(WorkerError):
                orca_command(executable, work, native_family="anycubic",
                             anycubic_project_version="2.0.0.7")
            command = orca_command(
                executable, work, native_family="anycubic",
                anycubic_project_version="2.0.0.7",
                anycubic_modifier_colour_research=True)
            self.assertIn("--allow-multicolor-oneplate", command)
            self.assertNotIn("--load-defaultfila", command)
            self.assertEqual(command[command.index("--slice") + 1], "0")
            self.assertTrue((work / "anycubic-native.3mf").is_file())
            with zipfile.ZipFile(work / "anycubic-native.3mf") as native:
                config = ET.fromstring(native.read("Metadata/model_settings.config"))
                self.assertEqual(
                    [part.get("subtype") for part in config.find("object").findall("part")],
                    ["normal_part", "modifier_part"])
                settings = json.loads(native.read("Metadata/project_settings.config"))
                self.assertEqual(len(settings["filament_colour"]), 2)

    def test_flush_matrix_research_requires_private_exact_marker(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            executable = work / "native-cli"
            executable.write_text("#!/bin/sh\nexit 0\n")
            executable.chmod(0o700)
            marker = work / "anycubic-flush-matrix-research.marker"
            with self.assertRaisesRegex(WorkerError, "flush matrix research"):
                orca_command(
                    executable, work, native_family="anycubic",
                    anycubic_project_version="2.0.0.7",
                    anycubic_flush_matrix_research=True)
            marker.write_bytes(b"unverified")
            with self.assertRaisesRegex(WorkerError, "flush matrix research"):
                orca_command(
                    executable, work, native_family="anycubic",
                    anycubic_project_version="2.0.0.7",
                    anycubic_flush_matrix_research=True)
            marker.write_bytes(b"v1")
            with self.assertRaisesRegex(WorkerError, "flush research marker"):
                orca_command(executable, work, native_family="anycubic")
            marker.unlink()
            marker.symlink_to("/etc/passwd")
            with self.assertRaisesRegex(WorkerError, "flush matrix research"):
                orca_command(
                    executable, work, native_family="anycubic",
                    anycubic_project_version="2.0.0.7",
                    anycubic_flush_matrix_research=True)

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
            # Metadata-contract tests run on all development platforms.
            # Isolated virtual-display selection is tested separately;
            # official runtime tests exercise real Xvfb with the vendor ELF.
            with patch("slicer_worker.orca_runner.anycubic_display_command",
                       side_effect=lambda argv, **_: argv):
                completed = run_orca(
                    binary, work, timeout_seconds=10, native_family="anycubic")
            self.assertEqual(completed["status"], "completed")
            self.assertIn(b"G1", (work / "output.gcode").read_bytes())

    def test_native_runner_uses_private_virtual_display_not_host_x11(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            binary = work / "emulated-native-cli"
            binary.write_text("#!/bin/sh\nexit 0\n")
            binary.chmod(0o700)
            (work / "input.stl").write_bytes(
                (Path(__file__).resolve().parents[1] /
                 "fixtures/tetrahedron.stl").read_bytes())
            for name in ("printer", "filament", "process"):
                (work / (name + ".json")).write_text(
                    json.dumps({"name": name}))
            with patch("slicer_worker.orca_runner.subprocess.Popen",
                       side_effect=OSError("fixed test exit")) as launch:
                with self.assertRaisesRegex(WorkerError, "could not run"):
                    run_orca(binary, work, timeout_seconds=10,
                             native_family="anycubic")
            args, kwargs = launch.call_args
            self.assertEqual(args[0][:4], [
                "/usr/bin/xvfb-run", "-a", "-s",
                "-screen 0 1024x768x24"])
            self.assertEqual(args[0][4], str(binary))
            self.assertEqual(kwargs["env"]["QT_QPA_PLATFORM"], "xcb")
            self.assertEqual(kwargs["env"]["GDK_BACKEND"], "x11")
            self.assertNotIn("DISPLAY", kwargs["env"])
            self.assertEqual(kwargs["cwd"], str(work))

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

    def test_native_project_command_uses_internal_converter_not_uploaded_vendor_archive(self):
        import zipfile
        from slicer_worker.tests.test_anycubic_native_project import fixture
        with tempfile.TemporaryDirectory() as dirname:
            work = Path(dirname)
            binary = work / "native-cli"
            binary.write_text("#!/bin/sh\nexit 0\n")
            binary.chmod(0o700)
            (work/"input.3mf").write_bytes(fixture())
            for name, obj in (
                ("printer", {"name":"Anycubic Test Machine","printer_model":"Test",
                             "printable_height":"250","printable_area":["0x0","250x0","250x250","0x250"],
                             "nozzle_diameter":["0.4"]}),
                ("process", {"name":"0.20mm Standard @Anycubic Test Machine"}),
                ("filament",{"name":"PLA 1","filament_type":["PLA"],"filament_diameter":["1.75"],
                             "filament_colour":["#123456"],"filament_id":"GFPLA"})):
                (work/(name+".json")).write_text(json.dumps(obj))
            for index in (0,1):
                raw = json.loads((work/"filament.json").read_text())
                raw["name"] = "PLA "+str(index+1)
                (work/("filament-"+str(index)+".json")).write_text(json.dumps(raw))
            (work/"filament.json").write_bytes((work/"filament-0.json").read_bytes())
            command = orca_command(binary,work,native_family="anycubic",
                                   anycubic_project_version="2.0.0.7")
            self.assertIn(str(work/"anycubic-native.3mf"),command)
            self.assertNotIn(str(work/"input.3mf"),command)
            with zipfile.ZipFile(work/"anycubic-native.3mf") as archive:
                self.assertIn("Metadata/project_settings.config",archive.namelist())
                self.assertEqual(len([n for n in archive.namelist()
                                      if n.startswith("3D/Objects/")]),2)
            self.assertIn("--allow-multicolor-oneplate",command)
            with self.assertRaises(WorkerError):
                orca_command(binary,work,native_family="orca",
                             anycubic_project_version="2.0.0.7")

    def test_semantic_project_flag_cannot_activate_without_selected_native_version(self):
        with tempfile.TemporaryDirectory() as dirname:
            work = Path(dirname)
            with self.assertRaises(WorkerError):
                orca_command(work/"missing",work,native_family="anycubic",
                             anycubic_semantic_research=True)

    def test_colour_modifier_research_requires_private_marker_and_native_modifier(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            binary = work / "native-cli"
            binary.write_text("#!/bin/sh\nexit 0\n")
            binary.chmod(0o700)
            research = work / "anycubic-modifier-colour-research.marker"
            with self.assertRaisesRegex(WorkerError, "modifier-colour research"):
                orca_command(binary, work, native_family="anycubic",
                             anycubic_project_version="2.0.0.7",
                             anycubic_modifier_colour_research=True)
            research.write_bytes(b"v1")
            with self.assertRaisesRegex(WorkerError, "modifier-colour research"):
                orca_command(binary, work, native_family="anycubic",
                             anycubic_project_version="2.0.0.7",
                             anycubic_modifier_colour_research=True)
            with self.assertRaisesRegex(WorkerError, "modifier-colour research marker"):
                orca_command(binary, work, native_family="anycubic")
            (work / "native-modifier-project.marker").write_bytes(b"v1")
            with self.assertRaisesRegex(WorkerError, "modifier-colour research"):
                orca_command(binary, work, native_family="orca",
                             anycubic_project_version="2.0.0.7",
                             anycubic_modifier_colour_research=True)
            research.unlink()
            research.symlink_to("/etc/passwd")
            with self.assertRaisesRegex(WorkerError, "modifier-colour research"):
                orca_command(binary, work, native_family="anycubic",
                             anycubic_project_version="2.0.0.7",
                             anycubic_modifier_colour_research=True)


    def test_expanded_palette_private_process_and_material_copies(self):
        import runpy
        import sys
        import zipfile
        from slicer_worker.tests.test_anycubic_native_project import AnycubicNativeProjectTests
        script = Path(__file__).resolve().parents[2] / "scripts"
        with patch.object(sys, "path", [str(script), *sys.path]):
            source = runpy.run_path(str(script / "probe_anycubic_kobra_x_3mf.py"))["project_expanded_virtual_tools"]
        presets = AnycubicNativeProjectTests("test_native_project_preserves_placement_and_palette")
        presets.setUp()
        printer = {**presets.printer, "printer_model": "Anycubic Kobra X",
                   "single_extruder_multi_material": "1"}
        for count in range(5, 17):
            with self.subTest(count=count), tempfile.TemporaryDirectory() as directory:
                work = Path(directory)
                binary = work / "native-cli"
                binary.write_text("#!/bin/sh\nexit 0\n")
                binary.chmod(0o700)
                (work / "input.3mf").write_bytes(source(count))
                process = json.dumps(presets.process)
                (work / "printer.json").write_text(json.dumps(printer))
                (work / "process.json").write_text(process)
                filament = presets.filaments[0]
                (work / "filament.json").write_text(json.dumps(filament))
                for i in range(count):
                    (work / f"filament-{i}.json").write_text(json.dumps(filament))
                command = orca_command(binary, work, native_family="anycubic",
                                       anycubic_project_version="2.0.0.7")
                process_path = Path(command[command.index("--load-settings")+1].split(";")[0])
                matrix = json.loads(process_path.read_text())["flush_volumes_matrix"]
                self.assertEqual(matrix, ["0" if i == j else "280"
                                          for i in range(count) for j in range(count)])
                self.assertEqual((work / "process.json").read_text(), process)
                self.assertEqual(json.loads((work / "filament-0.json").read_text()), filament)
                paths = command[command.index("--load-filaments")+1].split(";")
                native = [json.loads(Path(path).read_text()) for path in paths]
                self.assertEqual(len({row["name"] for row in native}), count)
                with zipfile.ZipFile(work / "anycubic-native.3mf") as archive:
                    settings = json.loads(archive.read("Metadata/project_settings.config"))
                self.assertEqual(settings["filament_settings_id"], [row["name"] for row in native])
