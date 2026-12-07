"""The staged real-binary acceptance command cannot enable the worker service."""
from pathlib import Path
from unittest.mock import patch
import unittest

from slicer_worker.cura_acceptance import run_staged_acceptance, _parse_mesh_assignments, _parse_native_mesh_roles
from slicer_worker.cura_runtime_manifest import CuraStagingRuntime


class CuraAcceptanceTests(unittest.TestCase):
    @patch("slicer_worker.cura_acceptance.run_cura_offline")
    @patch("slicer_worker.cura_acceptance.read_staged_cura_runtime")
    def test_staged_contract_supplies_all_pinned_runtime_fields(self, reader, run):
        reader.return_value = CuraStagingRuntime(
            version="5.14.0", binary=Path("/staging/CuraEngine"),
            binary_sha256="a" * 64, resources=Path("/staging/resources"),
            machine_id="printer", definition_sha256="b" * 64,
            parent_hashes={"fdmprinter.def.json": "c" * 64},
            source="Ultimaker/Cura", source_tag="5.14.0",
        )
        run.return_value = {
            "status": "completed", "bytes": 500,
            "audit": {"motion_lines": 10, "candidate_extrusions": 5},
        }
        result = run_staged_acceptance("/staging", "/scratch")
        self.assertTrue(result["candidate_only"])
        self.assertEqual(result["version"], "5.14.0")
        self.assertEqual(result["audit"]["candidate_extrusions"], 5)
        options = run.call_args.kwargs
        self.assertEqual(options["definition"], "printer.def.json")
        self.assertEqual(options["parent_hashes"], {"fdmprinter.def.json": "c" * 64})
        self.assertEqual(options["binary_sha256"], "a" * 64)
        self.assertEqual(options["definition_sha256"], "b" * 64)
        self.assertEqual(options["settings"]["machine_extruder_count"], 1)

    @patch("slicer_worker.cura_acceptance.run_cura_offline")
    @patch("slicer_worker.cura_acceptance.read_staged_cura_runtime")
    def test_multi_model_extruder_count_reaches_verified_worker(self, reader, run):
        reader.return_value = CuraStagingRuntime(
            version="5.14.0", binary=Path("/staging/CuraEngine"),
            binary_sha256="a" * 64, resources=Path("/staging/resources"),
            machine_id="ultimaker_s5", definition_sha256="b" * 64,
            parent_hashes={}, source="Ultimaker/Cura", source_tag="5.14.0",
        )
        run.return_value = {
            "status": "completed", "bytes": 1234,
            "audit": {"motion_lines": 45, "candidate_extrusions": 22},
        }
        result = run_staged_acceptance(
            "/staging", "/scratch", machine_id="ultimaker_s5",
            extruder_count=2, extra_models=(("model_1.stl", 1),),
        )
        self.assertEqual(result["models"], 2)
        self.assertEqual(result["extruders"], 2)
        reader.assert_called_once_with(Path("/staging"), machine_id="ultimaker_s5")
        self.assertEqual(run.call_args.kwargs["extruder_count"], 2)
        self.assertEqual(run.call_args.kwargs["extra_models"], (("model_1.stl", 1),))
        self.assertEqual(run.call_args.kwargs["settings"]["machine_extruder_count"], 2)

    def test_only_bounded_local_mesh_assignments_accepted(self):
        self.assertEqual(
            _parse_mesh_assignments(["model_1.stl:0", "model_2.stl:1"]),
            (("model_1.stl", 0), ("model_2.stl", 1)),
        )
        for bad in (
            ["../model_1.stl:0"], ["input.stl:0"],
            ["model_1.stl:../1"], ["model_1.stl:-1"],
            ["model_1xstl:0"], ["model_1.stl:1"] * 12,
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                _parse_mesh_assignments(bad)

    @patch("slicer_worker.cura_acceptance.run_cura_offline")
    @patch("slicer_worker.cura_acceptance.read_staged_cura_runtime")
    def test_native_infill_walls_support_controls_are_bounded_and_forwarded(self, reader, run):
        reader.return_value = CuraStagingRuntime(
            version="5.14.0", binary=Path("/staging/CuraEngine"),
            binary_sha256="a" * 64, resources=Path("/staging/resources"),
            machine_id="creality_ender3", definition_sha256="b" * 64,
            parent_hashes={}, source="Ultimaker/Cura", source_tag="5.14.0",
        )
        run.return_value = {
            "status": "completed", "bytes": 1000,
            "audit": {"motion_lines": 20, "candidate_extrusions": 9},
        }
        result = run_staged_acceptance(
            "/staging", "/scratch", machine_id="creality_ender3",
            layer_height=0.16, infill_density=40, wall_count=3, supports=True,
        )
        settings = run.call_args.kwargs["settings"]
        self.assertEqual(settings, {
            "layer_height": 0.16, "machine_extruder_count": 1,
            "infill_sparse_density": 40, "wall_line_count": 3,
            "support_enable": True,
        })
        self.assertEqual(result["controls"]["infill_sparse_density"], 40)
        self.assertTrue(result["candidate_only"])

    @patch("slicer_worker.cura_acceptance.run_cura_offline")
    @patch("slicer_worker.cura_acceptance.read_staged_cura_runtime")
    def test_invalid_native_controls_fail_before_runtime_admission(self, reader, run):
        for options in (
            {"layer_height": float("nan")},
            {"layer_height": 0},
            {"layer_height": 1.0},
            {"infill_density": -1},
            {"infill_density": 101},
            {"infill_density": float("inf")},
            {"wall_count": -1},
            {"wall_count": 21},
            {"wall_count": True},
            {"supports": "on"},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                run_staged_acceptance("/staging", "/scratch", **options)
        reader.assert_not_called()
        run.assert_not_called()

    def test_native_mesh_roles_are_bounded_and_path_scoped(self):
        self.assertEqual(
            _parse_native_mesh_roles([
                "model_1.stl:cutting_mesh", "model_2.stl:infill_mesh"
            ]),
            {"model_1.stl": {"cutting_mesh": True},
             "model_2.stl": {"infill_mesh": True}},
        )
        for values in (
            ["input.stl:cutting_mesh"],
            ["../model_1.stl:cutting_mesh"],
            ["model_1.stl:machine_start_gcode"],
            ["model_1.stl:cutting_mesh", "model_1.stl:infill_mesh"],
            ["model_1.stl:cutting_mesh"] * 12,
            ["model_1xstl:cutting_mesh"],
        ):
            with self.subTest(values=values), self.assertRaises(ValueError):
                _parse_native_mesh_roles(values)


class CuraSealedSelectionTests(unittest.TestCase):
    @patch("slicer_worker.cura_acceptance.run_cura_offline")
    @patch("slicer_worker.cura_acceptance.derive_cura_machine_contract")
    def test_source_sealed_runtime_derives_machine_without_writing_manifests(self, derive, run):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "source-receipt.json").write_text("{}")
            derive.return_value = CuraStagingRuntime(
                version="5.14.0", binary=root / "CuraEngine",
                binary_sha256="a" * 64, resources=root / "resources",
                machine_id="creality_ender3", definition_sha256="b" * 64,
                parent_hashes={}, source="Ultimaker/Cura", source_tag="5.14.0",
            )
            run.return_value = {"status": "completed", "bytes": 120,
                                "audit": {"candidate_extrusions": 4}}
            report = run_staged_acceptance(root, root, machine_id="creality_ender3")
            self.assertEqual(report["version"], "5.14.0")
            derive.assert_called_once_with(root, "creality_ender3")
            self.assertFalse((root / "runtime-manifests").exists())
