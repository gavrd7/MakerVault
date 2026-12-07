"""The staged real-binary acceptance command cannot enable the worker service."""
from pathlib import Path
from unittest.mock import patch
import unittest

from slicer_worker.cura_acceptance import run_staged_acceptance, _parse_mesh_assignments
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
