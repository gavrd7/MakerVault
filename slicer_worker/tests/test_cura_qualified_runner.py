"""Installed Cura candidate execution must preserve source admission."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from slicer_worker import combined_service, cura_qualified_runner as tested
from slicer_worker.cura_runtime_lock import CuraRuntimeBusy, cura_runtime_lease
from slicer_worker.runner import WorkerError


class CuraQualifiedRunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        owner = patch.object(combined_service, "INSTALLER_UID", os.geteuid())
        owner.start()
        self.addCleanup(owner.stop)
        self.root = Path(self.temp.name) / "cura-versions"
        self.runtime = self.root / "5.14.0" / "5.14.0"
        self.runtime.mkdir(parents=True)
        self.scratch = self.root / "scratch"
        self.record = {
            "status": "baseline_qualified",
            "candidate_only": True,
            "source_receipt_sha256": "a" * 64,
        }

    def test_adaptive_variation_is_bounded_by_nominal_and_nozzle(self):
        for layer, nozzle, expected in ((.2, .4, .08), (.27, .4, .05), (.06, .4, .02), (.18, .3, .06)):
            variation = tested.adaptive_schedule_variation(layer, nozzle)
            self.assertEqual(variation, expected)
            self.assertGreaterEqual(layer - variation, .04 - 1e-10)
            self.assertLessEqual(layer + variation, nozzle * .8 + 1e-10)
        for layer, nozzle in ((.04, .4), (.32, .4), (.04, .05), (True, .4), (.2, float("inf"))):
            with self.subTest(layer=layer, nozzle=nozzle), self.assertRaises(tested.CuraAdaptiveProfileError):
                tested.adaptive_schedule_variation(layer, nozzle)

    @patch.object(tested, "run_staged_acceptance")
    @patch.object(tested, "read_qualified_cura_version")
    def test_offline_run_is_pre_and_post_verified(self, read, run):
        read.return_value = (self.runtime, self.record.copy())
        def run_with_lease(*args, **kwargs):
            self.assertIsInstance(kwargs["_runtime_lease_fd"], int)
            with self.assertRaises(CuraRuntimeBusy):
                with cura_runtime_lease(self.root, "5.14.0", exclusive=True):
                    self.fail("removal raced with native execution")
            return {"status": "completed", "version": "5.14.0", "candidate_only": True, "bytes": 100}

        run.side_effect = run_with_lease
        result = tested.run_qualified_cura_offline(
            self.root, "5.14.0", self.scratch, machine_id="creality_ender3",
            extruder_count=1, wall_count=3,
        )
        self.assertEqual(read.call_count, 2)
        self.assertEqual(run.call_args.kwargs["machine_id"], "creality_ender3")
        self.assertEqual(run.call_args.kwargs["wall_count"], 3)
        self.assertEqual(run.call_args.args[0], self.runtime)
        self.assertEqual(result["source_receipt_sha256"], "a" * 64)
        self.assertTrue(result["candidate_only"])

    @patch.object(tested, "run_staged_acceptance")
    @patch.object(tested, "read_qualified_cura_version")
    def test_changed_receipt_after_slice_fails_closed(self, read, run):
        changed = {**self.record, "source_receipt_sha256": "b" * 64}
        read.side_effect = [(self.runtime, self.record), (self.runtime, changed)]
        run.return_value = {"version": "5.14.0", "status": "completed",
                            "candidate_only": True}
        with self.assertRaises(WorkerError):
            tested.run_qualified_cura_offline(self.root, "5.14.0", self.scratch)

    @patch.object(tested, "run_staged_acceptance")
    @patch.object(tested, "read_qualified_cura_version", side_effect=WorkerError("tampered"))
    def test_missing_provenance_prevents_native_launch(self, read, run):
        with self.assertRaises(WorkerError):
            tested.run_qualified_cura_offline(self.root, "5.14.0", self.scratch)
        run.assert_not_called()

    @patch.object(tested, "run_staged_acceptance")
    @patch.object(tested, "read_qualified_cura_version")
    def test_unapproved_release_is_refused(self, read, run):
        read.return_value = (self.runtime, {**self.record, "candidate_only": False})
        with self.assertRaises(WorkerError):
            tested.run_qualified_cura_offline(self.root, "5.14.0", self.scratch)
        run.assert_not_called()

    @patch.object(tested, "run_staged_acceptance")
    @patch.object(tested, "read_qualified_cura_version")
    def test_failed_native_result_is_not_reported_as_qualified(self, read, run):
        read.return_value = (self.runtime, self.record)
        run.return_value = {"version": "5.14.0", "status": "failed",
                            "candidate_only": True}
        with self.assertRaises(WorkerError):
            tested.run_qualified_cura_offline(self.root, "5.14.0", self.scratch)

    @patch.object(tested, "run_staged_acceptance")
    @patch.object(tested, "read_worker_cura_version")
    def test_preview_refuses_changed_receipt_before_native_launch(self, read, run):
        read.return_value = (self.runtime, self.record)
        with self.assertRaisesRegex(WorkerError, "source changed"):
            tested.run_qualified_cura_offline(
                self.root, "5.14.0", self.scratch, _preview_receipt="b" * 64,
            )
        run.assert_not_called()

    @patch("slicer_worker.cura_placed_plate.signed_cura_plate")
    @patch("slicer_worker.cura_placed_plate.native_placed_stl", side_effect=[(b"model-0", 12), (b"model-1", 16)])
    @patch.object(tested, "run_staged_acceptance")
    @patch.object(tested, "read_worker_cura_version")
    def test_prepared_transport_keeps_distinct_models_and_rechecks_receipt(self, read, run, convert, bed):
        self.scratch.mkdir()
        read.return_value = (self.runtime, self.record)
        run.return_value = {"status": "completed", "version": "5.14.0", "candidate_only": True}
        result = tested.run_qualified_cura_offline(
            self.root, "5.14.0", self.scratch, machine_id="test",
            _preview_receipt=self.record["source_receipt_sha256"], _placed_models=(b"src1", b"src2"),
        )
        self.assertTrue(result["candidate_only"])
        self.assertEqual(read.call_count, 2)
        self.assertEqual((self.scratch / "input.stl").read_bytes(), b"model-0")
        self.assertEqual((self.scratch / "model_1.stl").read_bytes(), b"model-1")
        self.assertEqual(run.call_args.kwargs["extra_models"], (("model_1.stl", 0),))
        self.assertTrue(run.call_args.kwargs["_preserve_placement"])
        self.assertEqual(convert.call_args.kwargs["remaining_faces"], 99_988)


    @patch.object(tested, "run_staged_acceptance")
    @patch.object(tested, "read_worker_cura_version")
    def test_prepared_nozzle_never_admits_composed_effects_or_unscoped_transport(self, read, run):
        read.return_value = (self.runtime, self.record)
        selection = dict(machine_id="creality_ender3", variant_path="variants/ender.inst.cfg",
                         variant_quality_path="quality/ender.inst.cfg",
                         _placed_models=(b"one",), _preview_receipt=self.record["source_receipt_sha256"],
                         _prepared_nozzle=True)
        for bad in ({"_prepared_nozzle": False}, {"_placed_models": (b"one", b"two", b"three")},
                    {"supports": False}, {"adhesion": "skirt"}, {"_placed_tools": (0,)},
                    {"_placed_cutters": (b"cut",)}, {"_placed_brush": (b"uv", b"png", False)},
                    {"_preview_receipt": "b" * 64}):
            with self.subTest(bad=bad), self.assertRaises(WorkerError):
                tested.run_qualified_cura_offline(self.root, "5.14.0", self.scratch, **(selection | bad))
        run.assert_not_called()
        self.assertFalse(self.scratch.exists())
