"""Bounded logical tool controls for the Cura candidate offline adapter."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from slicer_worker import cura_acceptance as acceptance
from slicer_worker import cura_qualified_runner as qualified
from slicer_worker.cura_runtime_manifest import CuraStagingRuntime
from slicer_worker.runner import WorkerError


class CuraToolSettingsTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Path(temp.name) / "store"
        (self.store / "5.14.0").mkdir(parents=True)
        self.runtime = CuraStagingRuntime(
            version="5.14.0", binary=Path("/staging/CuraEngine"),
            binary_sha256="a" * 64, resources=Path("/staging/resources"),
            machine_id="ultimaker_s5", definition_sha256="b" * 64,
            parent_hashes={}, source="Ultimaker/Cura", source_tag="5.14.0",
        )

    @patch.object(acceptance, "run_cura_offline")
    @patch.object(acceptance, "read_staged_cura_runtime")
    def test_native_per_tool_material_settings_are_separately_scoped(self, read, run):
        read.return_value = self.runtime
        run.return_value = {"status": "completed", "bytes": 200,
                            "audit": {"candidate_extrusions": 20}}
        report = acceptance.run_staged_acceptance(
            "/staging", "/scratch", extruder_count=2,
            tool_temperatures={0: 200, 1: 220},
            tool_retractions={0: 0.8, 1: 1.2},
        )
        self.assertEqual(run.call_args.kwargs["extruder_settings"], {
            0: {"material_print_temperature": 200, "retraction_amount": 0.8},
            1: {"material_print_temperature": 220, "retraction_amount": 1.2},
        })
        self.assertNotIn("material_print_temperature", run.call_args.kwargs["settings"])
        self.assertEqual(report["tool_settings"][1]["retraction_amount"], 1.2)
        self.assertTrue(report["candidate_only"])

    @patch.object(acceptance, "read_staged_cura_runtime")
    def test_invalid_tool_values_fail_before_staged_runtime_read(self, read):
        for options in (
            {"extruder_count": True}, {"extruder_count": 17},
            {"tool_temperatures": {1: 200}},
            {"tool_temperatures": {True: 200}},
            {"tool_temperatures": {"0": 200}},
            {"tool_temperatures": {0: float("nan")}},
            {"tool_temperatures": {0: 451}},
            {"tool_retractions": {0: -1}},
            {"tool_retractions": {0: 41}},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                acceptance.run_staged_acceptance("/staging", "/scratch", **options)
        read.assert_not_called()

    def test_cli_tool_override_parser_rejects_duplicates_and_escapes(self):
        self.assertEqual(
            acceptance._parse_tool_values(["0:200", "2:215.5"], maximum=450),
            {0: 200.0, 2: 215.5},
        )
        for values in (
            ["0:200", "0:210"], ["16:200"], ["-1:200"],
            ["0:-1"], ["0:451"], ["0:0;G28"], ["0:nan"],
            ["0:200"] * 17,
        ):
            with self.subTest(values=values), self.assertRaises(ValueError):
                acceptance._parse_tool_values(values, maximum=450)

    @patch.object(qualified, "run_staged_acceptance")
    @patch.object(qualified, "read_qualified_cura_version")
    def test_installed_runner_passes_slot_controls_to_cura(self, read, run):
        receipt = {"status": "baseline_qualified", "candidate_only": True,
                   "source_receipt_sha256": "a" * 64}
        read.return_value = (self.store / "5.14.0/5.14.0", receipt)
        run.return_value = {"version": "5.14.0", "status": "completed",
                            "candidate_only": True}
        result = qualified.run_qualified_cura_offline(
            self.store, "5.14.0", Path("/scratch"),
            extruder_count=2, tool_temperatures={0: 200, 1: 215},
        )
        self.assertEqual(run.call_args.kwargs["tool_temperatures"], {0: 200, 1: 215})
        self.assertEqual(read.call_count, 2)
        self.assertEqual(result["engine"], "cura")

    @patch.object(qualified, "run_staged_acceptance")
    @patch.object(qualified, "read_qualified_cura_version",
                  side_effect=WorkerError("unverified runtime"))
    def test_rejected_release_is_never_executed(self, read, run):
        with self.assertRaises(WorkerError):
            qualified.run_qualified_cura_offline(
                self.store, "5.14.0", Path("/scratch"),
                tool_temperatures={0: 200},
            )
        run.assert_not_called()
