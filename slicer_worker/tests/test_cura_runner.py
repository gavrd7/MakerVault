"""Offline CuraEngine runner contracts: no installed Cura executable needed."""
from hashlib import sha256
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from slicer_worker.cura_runner import cura_offline_command, run_cura_offline
from slicer_worker.runner import WorkerError


def _single_triangle():
    # Three finite nonzero vertices; valid little-endian binary STL.
    return (b"\x00" * 80 + struct.pack("<I", 1)
            + struct.pack("<12fH", 0., 0., 1.,
                          0., 0., 0., 10., 0., 0., 0., 10., 0., 0))


class CuraRunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.scratch = base / "scratch"
        self.scratch.mkdir()
        self.resources = base / "resources"
        (self.resources / "definitions").mkdir(parents=True)
        self.binary = base / "CuraEngine"
        self.binary.write_bytes(b"test-runner-fixture-not-an-executable")
        self.binary.chmod(0o700)
        self.definition = self.resources / "definitions" / "test.def.json"
        self.definition.write_bytes(b'{"version":2,"name":"Test machine"}')
        (self.scratch / "input.stl").write_bytes(_single_triangle())
        self.options = dict(
            definition="test.def.json",
            definition_sha256=sha256(self.definition.read_bytes()).hexdigest(),
            binary_sha256=sha256(self.binary.read_bytes()).hexdigest(),
        )

    def _command(self, **overrides):
        options = {**self.options, **overrides}
        return cura_offline_command(
            self.binary, self.scratch, self.resources, **options,
        )

    def test_single_model_pinned_cli_plan(self):
        argv = self._command(settings={"layer_height": 0.2, "support_enable": False})
        self.assertEqual(argv[:4], [str(self.binary), "slice", "--force-read-parent", "-j"])
        self.assertEqual(argv[4], str(self.definition))
        self.assertIn("layer_height=0.2", argv)
        self.assertIn("support_enable=false", argv)
        self.assertEqual(argv[-4:], ["-l", str(self.scratch / "input.stl"),
                                     "-o", str(self.scratch / "output.gcode")])

    def test_tampered_binary_or_definition_is_refused(self):
        with self.assertRaises(WorkerError):
            self._command(binary_sha256="0" * 64)
        with self.assertRaises(WorkerError):
            self._command(definition_sha256="0" * 64)

    def test_script_and_unknown_settings_are_refused(self):
        for settings in ({"machine_start_gcode": "G28"},
                         {"support_enable": "false\nG28"},
                         {"layer_height": float("nan")},
                         {"wall_line_count": []},
                         {"slicer_exec": "rm"}):
            with self.subTest(settings=settings), self.assertRaises(WorkerError):
                self._command(settings=settings)

    def test_symlinked_resource_is_refused(self):
        alternate = self.resources / "other.def.json"
        alternate.write_bytes(self.definition.read_bytes())
        self.definition.unlink()
        self.definition.symlink_to(alternate)
        with self.assertRaises(WorkerError):
            self._command()

    def test_invalid_stl_is_refused(self):
        (self.scratch / "input.stl").write_bytes(b"not an STL")
        with self.assertRaises(WorkerError):
            self._command()

    @patch("slicer_worker.cura_runner.subprocess.Popen")
    def test_runner_produces_bounded_offline_output(self, popen):
        def finish(*_args, **_kwargs):
            (self.scratch / "output.gcode").write_bytes(b";CuraEngine\nG1 X10 Y20 E1\n")
            return (None, None)
        popen.return_value.communicate.side_effect = finish
        popen.return_value.returncode = 0
        with self.binary.open("rb") as inherited:
            result = run_cura_offline(self.binary, self.scratch, self.resources,
                                      _runtime_lease_fd=inherited.fileno(), **self.options)
            self.assertEqual(popen.call_args.kwargs["pass_fds"], (inherited.fileno(),))
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["bytes"], len(b";CuraEngine\nG1 X10 Y20 E1\n"))
        self.assertEqual(popen.call_args.kwargs["env"]["CURA_ENGINE_SEARCH_PATH"],
                         str(self.resources / "definitions"))

    @patch("slicer_worker.cura_runner.subprocess.Popen")
    def test_failed_binary_is_rejected_without_logs(self, popen):
        popen.return_value.communicate.return_value = (None, None)
        popen.return_value.returncode = 1
        with self.assertRaisesRegex(WorkerError, "offline slice failed"):
            run_cura_offline(self.binary, self.scratch, self.resources, **self.options)

    def test_previous_output_requires_new_scratch(self):
        (self.scratch / "output.gcode").write_bytes(b"old")
        with self.assertRaises(WorkerError):
            self._command()

    def test_two_objects_and_separate_native_extruders(self):
        (self.scratch / "model_1.stl").write_bytes(_single_triangle())
        argv = self._command(
            extruder_count=2, extra_models=(("model_1.stl", 1),),
        )
        self.assertEqual(
            argv[-8:],
            ["-e0", "-l", str(self.scratch / "input.stl"),
             "-e1", "-l", str(self.scratch / "model_1.stl"),
             "-o", str(self.scratch / "output.gcode")],
        )

    def test_duplicate_or_unsafe_models_are_rejected(self):
        (self.scratch / "model_1.stl").write_bytes(_single_triangle())
        for extra in (
            (("input.stl", 0),),
            (("model_1.stl", 0), ("model_1.stl", 0)),
            (("../model_1.stl", 0),),
            (("model_1.stl", 2),),
            (("model_1.stl", True),),
        ):
            with self.subTest(extra=extra), self.assertRaises(WorkerError):
                self._command(extruder_count=2, extra_models=extra)

    def test_invalid_settings_keys_and_extruder_count(self):
        for settings in (
            {1: 20},
            {"machine_extruder_count": 2},
            {"machine_extruder_count": True},
        ):
            with self.subTest(settings=settings), self.assertRaises(WorkerError):
                self._command(settings=settings)
        valid = self._command(extruder_count=2, settings={"machine_extruder_count": 2})
        self.assertIn("machine_extruder_count=2", valid)

    def test_inherited_machine_requires_hash_checked_parent(self):
        self.definition.write_bytes(
            b'{"version":2,"name":"Test machine","inherits":"fdmprinter"}'
        )
        leaf_hash = sha256(self.definition.read_bytes()).hexdigest()
        with self.assertRaisesRegex(WorkerError, "Unverified Cura inherited definition"):
            self._command(definition_sha256=leaf_hash)
        parent = self.resources / "definitions" / "fdmprinter.def.json"
        parent.write_bytes(b'{"version":2,"name":"Base machine"}')
        parent_hash = sha256(parent.read_bytes()).hexdigest()
        argv = self._command(
            definition_sha256=leaf_hash,
            parent_hashes={"fdmprinter.def.json": parent_hash},
        )
        self.assertEqual(argv[4], str(self.definition))
        with self.assertRaises(WorkerError):
            self._command(
                definition_sha256=leaf_hash,
                parent_hashes={"fdmprinter.def.json": "0" * 64},
            )

    def test_inherited_definition_cycle_is_rejected(self):
        self.definition.write_bytes(
            b'{"version":2,"name":"Test machine","inherits":"fdmprinter"}'
        )
        parent = self.resources / "definitions" / "fdmprinter.def.json"
        parent.write_bytes(b'{"version":2,"name":"Base machine","inherits":"test"}')
        with self.assertRaisesRegex(WorkerError, "inheritance cycle"):
            self._command(
                definition_sha256=sha256(self.definition.read_bytes()).hexdigest(),
                parent_hashes={"fdmprinter.def.json": sha256(parent.read_bytes()).hexdigest(),
                               "test.def.json": sha256(self.definition.read_bytes()).hexdigest()},
            )

    def test_scoped_extruder_settings_precede_input_meshes(self):
        (self.scratch / "model_1.stl").write_bytes(_single_triangle())
        argv = self._command(
            extruder_count=2,
            extra_models=(("model_1.stl", 1),),
            settings={"layer_height": 0.2, "machine_extruder_count": 2},
            extruder_settings={
                0: {"material_print_temperature": 210},
                1: {"material_print_temperature": 220},
            },
        )
        self.assertLess(argv.index("layer_height=0.2"), argv.index("-e0"))
        self.assertLess(argv.index("material_print_temperature=210"),
                        argv.index("material_print_temperature=220"))
        self.assertLess(argv.index("material_print_temperature=220"),
                        argv.index(str(self.scratch / "input.stl")))
        self.assertIn(str(self.scratch / "model_1.stl"), argv)

    def test_invalid_extruder_overrides_are_rejected(self):
        for scoped in (
            {2: {"material_print_temperature": 210}},
            {"0": {"material_print_temperature": 210}},
            {True: {"material_print_temperature": 210}},
            {0: {"machine_extruder_count": 1}},
            {0: {"machine_start_gcode": "G28"}},
            {0: {"material_print_temperature": float("nan")}},
        ):
            with self.subTest(scoped=scoped), self.assertRaises(WorkerError):
                self._command(extruder_count=2, extruder_settings=scoped)

    @patch("slicer_worker.cura_runner.subprocess.Popen")
    def test_machine_and_extruder_search_paths_remain_within_official_bundle(self, popen):
        (self.resources / "extruders").mkdir()
        def finish(*_args, **_kwargs):
            (self.scratch / "output.gcode").write_bytes(b"G1 X10 Y10 E1\n")
            return (None, None)
        popen.return_value.communicate.side_effect = finish
        popen.return_value.returncode = 0
        run_cura_offline(self.binary, self.scratch, self.resources, **self.options)
        self.assertEqual(
            popen.call_args.kwargs["env"]["CURA_ENGINE_SEARCH_PATH"],
            str(self.resources / "definitions") + ":" + str(self.resources / "extruders"),
        )

    def test_untrusted_extruder_search_path_is_rejected(self):
        elsewhere = self.scratch / "external-extruders"
        elsewhere.mkdir()
        (self.resources / "extruders").symlink_to(elsewhere, target_is_directory=True)
        with self.assertRaises(WorkerError):
            run_cura_offline(self.binary, self.scratch, self.resources, **self.options)

    def test_native_mesh_modifier_scope_after_geometry(self):
        (self.scratch / "model_1.stl").write_bytes(_single_triangle())
        argv = self._command(
            extra_models=(("model_1.stl", 0),),
            mesh_settings={"model_1.stl": {"cutting_mesh": True}},
        )
        idx = argv.index(str(self.scratch / "model_1.stl"))
        self.assertEqual(argv[idx + 1:idx + 3], ["-s", "cutting_mesh=true"])
        self.assertEqual(argv[-2:], ["-o", str(self.scratch / "output.gcode")])

    def test_native_negative_cutter_remains_nonprinting_after_carving(self):
        (self.scratch / "model_1.stl").write_bytes(_single_triangle())
        argv = self._command(
            _preserve_placement=True, extra_models=(("model_1.stl", 0),),
            mesh_settings={"model_1.stl": {"cutting_mesh": True, "anti_overhang_mesh": True}},
        )
        idx = argv.index(str(self.scratch / "model_1.stl"))
        self.assertNotIn("cutting_mesh=true", argv[:idx])
        self.assertEqual(argv[idx + 9:idx + 13], ["-s", "anti_overhang_mesh=true", "-s", "cutting_mesh=true"])

    def test_native_infill_region_emits_fixed_spacing_in_only_the_modifier_scope(self):
        (self.scratch / "model_1.stl").write_bytes(_single_triangle())
        for percent, pattern, distance in ((0, "grid", "0"), (60, "grid", "1.333333"), (100, "lines", "0.4")):
            argv = self._command(
                _preserve_placement=True, extra_models=(("model_1.stl", 0),),
                _infill_region_density=percent,
            )
            idx = argv.index(str(self.scratch / "model_1.stl"))
            self.assertNotIn("infill_mesh=true", argv[:idx])
            self.assertIn("infill_mesh=true", argv[idx:])
            self.assertIn("wall_line_count=0", argv[idx:])
            self.assertIn("top_layers=0", argv[idx:])
            self.assertIn("bottom_layers=0", argv[idx:])
            self.assertIn(f"infill_pattern={pattern}", argv[idx:])
            self.assertIn(f"infill_line_distance={distance}", argv[idx:])

    def test_printable_object_support_uses_only_its_mesh_context(self):
        (self.scratch / "model_1.stl").write_bytes(_single_triangle())
        argv = self._command(
            _preserve_placement=True, extra_models=(("model_1.stl", 0),),
            mesh_settings={"model_1.stl": {"support_enable": False, "wall_line_count": 4}},
        )
        start = argv.index(str(self.scratch / "model_1.stl"))
        self.assertNotIn("support_enable=false", argv[:start])
        self.assertIn("support_enable=false", argv[start:])
        self.assertIn("wall_line_count=4", argv[start:])
        for invalid in ({"support_enable": "false"}, {"support_enable": 0},
                        {"support_enable": True, "cutting_mesh": True},
                        {"support_enable": True, "support_structure": "tree"}):
            with self.subTest(invalid=invalid), self.assertRaises(WorkerError):
                self._command(
                    _preserve_placement=True, extra_models=(("model_1.stl", 0),),
                    mesh_settings={"model_1.stl": invalid},
                )

    def test_printable_shell_counts_are_bounded_and_scoped_after_the_exact_mesh(self):
        (self.scratch / "model_1.stl").write_bytes(_single_triangle())
        counts = {"top_layers": 0, "bottom_layers": 2, "initial_bottom_layers": 2}
        placed = {"_preserve_placement": True, "extra_models": (("model_1.stl", 0),)}
        argv = self._command(**placed, mesh_settings={"model_1.stl": counts})
        start = argv.index(str(self.scratch / "model_1.stl"))
        for key, value in counts.items():
            self.assertNotIn(f"{key}={value}", argv[:start])
            self.assertIn(f"{key}={value}", argv[start:])
        for invalid in ({"bottom_layers": 2}, {"initial_bottom_layers": 2},
                        {"bottom_layers": 0, "initial_bottom_layers": 2},
                        {"top_layers": True}, {"top_layers": 21}, {"top_layers": 0, "cutting_mesh": True}):
            with self.subTest(invalid=invalid), self.assertRaises(WorkerError):
                self._command(**placed, mesh_settings={"model_1.stl": invalid})

    def test_invalid_native_mesh_modifier_inputs_rejected(self):
        (self.scratch / "model_1.stl").write_bytes(_single_triangle())
        for modifiers in (
            {"unknown.stl": {"cutting_mesh": True}},
            {"../model_1.stl": {"cutting_mesh": True}},
            {"model_1.stl": {"machine_start_gcode": "G28"}},
            {"model_1.stl": {"cutting_mesh": "true"}},
            {"model_1.stl": {"cutting_mesh": 1}},
            {"model_1.stl": {"cutting_mesh": True, "infill_mesh": True}},
            {"model_1.stl": {"cutting_mesh": True, "anti_overhang_mesh": True}},
            {"model_1.stl": {}},
        ):
            with self.subTest(modifiers=modifiers), self.assertRaises(WorkerError):
                self._command(
                    extra_models=(("model_1.stl", 0),),
                    mesh_settings=modifiers,
                )
