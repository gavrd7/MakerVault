"""Official Cura 5.14 scalar process controls in candidate-only CLI mappings.

These are genuine upstream Cura setting names. A working command mapping is
not proof of G-code semantics, painting, or physical printer compatibility.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from slicer_worker import cura_acceptance as acceptance
from slicer_worker import cura_qualified_runner as qualified
from slicer_worker.cura_runtime_manifest import CuraStagingRuntime


class CuraNativeProcessControlTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Path(temp.name) / "store"
        (self.store / "5.14.0").mkdir(parents=True)
        self.runtime = CuraStagingRuntime(
            version="5.14.0", binary=Path("/stage/CuraEngine"),
            binary_sha256="a" * 64, resources=Path("/stage/resources"),
            machine_id="ultimaker_s5", definition_sha256="b" * 64,
            parent_hashes={}, source="Ultimaker/Cura", source_tag="5.14.0",
        )

    @patch.object(acceptance, "run_cura_offline")
    @patch.object(acceptance, "read_staged_cura_runtime")
    def test_native_fuzzy_adaptive_tower_and_adhesion_scopes(self, read, run):
        read.return_value = self.runtime
        run.return_value = {"status": "completed", "bytes": 120,
                            "audit": {"candidate_extrusions": 10}}
        result = acceptance.run_staged_acceptance(
            "/stage", "/scratch", extruder_count=2,
            fuzzy_skin=True, adaptive_layers=True, adaptive_variation=0.1,
            adhesion="brim", prime_tower=True, prime_tower_xy=(160, 175),
        )
        settings = run.call_args.kwargs["settings"]
        self.assertEqual(settings["magic_fuzzy_skin_enabled"], True)
        self.assertEqual(settings["adaptive_layer_height_enabled"], True)
        self.assertEqual(settings["adaptive_layer_height_variation"], 0.1)
        self.assertEqual(settings["adhesion_type"], "brim")
        self.assertEqual(settings["prime_tower_enable"], True)
        self.assertEqual(settings["prime_tower_position_x"], 160)
        self.assertEqual(settings["prime_tower_position_y"], 175)
        self.assertEqual(result["controls"]["prime_tower_position_x"], 160)
        self.assertTrue(result["candidate_only"])

    @patch.object(acceptance, "read_staged_cura_runtime")
    def test_invalid_native_process_values_fail_before_engine_lookup(self, reader):
        for params in (
            {"fuzzy_skin": 1},
            {"adaptive_layers": "true"},
            {"adaptive_variation": 0.1},
            {"adaptive_layers": False, "adaptive_variation": 0.1},
            {"adaptive_layers": True, "adaptive_variation": float("nan")},
            {"adaptive_layers": True, "adaptive_variation": 0.5},
            {"adhesion": "G28"},
            {"adhesion": "skirt;touch"},
            {"prime_tower": 1},
            {"prime_tower": True},
            {"extruder_count": 2, "prime_tower_xy": (150, 160)},
            {"extruder_count": 2, "prime_tower": True,
             "prime_tower_xy": (float("inf"), 100)},
            {"extruder_count": 2, "prime_tower": True,
             "prime_tower_xy": (100,)},
            {"extruder_count": 2, "prime_tower": True,
             "prime_tower_xy": (100, -1)},
        ):
            with self.subTest(params=params), self.assertRaises(ValueError):
                acceptance.run_staged_acceptance("/stage", "/scratch", **params)
        reader.assert_not_called()

    @patch.object(qualified, "read_qualified_cura_version")
    @patch.object(qualified, "run_staged_acceptance")
    def test_qualified_installed_runner_forwards_native_controls(self, run, read):
        read.return_value = (self.store / "5.14.0/5.14.0", {
            "candidate_only": True,
            "status": "baseline_qualified",
            "source_receipt_sha256": "a"*64,
        })
        run.return_value = {
            "status": "completed", "version": "5.14.0", "candidate_only": True,
        }
        report = qualified.run_qualified_cura_offline(
            self.store, "5.14.0", "/scratch", extruder_count=2,
            fuzzy_skin=True, adaptive_layers=True,
            adaptive_variation=0.1, adhesion="skirt",
            prime_tower=True, prime_tower_xy=(90, 100),
        )
        self.assertTrue(report["candidate_only"])
        self.assertEqual(read.call_count, 2)
        self.assertEqual(run.call_args.kwargs["prime_tower_xy"], (90, 100))
        self.assertEqual(run.call_args.kwargs["fuzzy_skin"], True)

    @patch.object(acceptance, "run_staged_acceptance")
    def test_operator_cli_accepts_structured_native_controls(self, run):
        run.return_value = {"version": "5.14.0", "status": "completed",
                            "candidate_only": True}
        acceptance.main([
            "--runtime", "/stage", "--scratch", "/scratch", "--extruders", "2",
            "--fuzzy-skin", "on", "--adaptive-layers", "on",
            "--adaptive-variation", "0.12", "--adhesion", "brim",
            "--prime-tower", "on", "--prime-tower-x", "160",
            "--prime-tower-y", "175",
        ])
        self.assertTrue(run.call_args.kwargs["fuzzy_skin"])
        self.assertEqual(run.call_args.kwargs["adaptive_variation"], 0.12)
        self.assertEqual(run.call_args.kwargs["prime_tower_xy"], (160.0, 175.0))
