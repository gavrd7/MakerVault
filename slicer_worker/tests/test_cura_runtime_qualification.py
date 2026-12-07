"""Test the provenance/compatibility boundary without executing a native binary."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from slicer_worker.cura_runtime_qualification import qualify_cura_runtime
from slicer_worker.runner import WorkerError


class CuraRuntimeQualificationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "5.14.0"
        self.root.mkdir()
        self.scratch = self.base / "scratch"
        self.scratch.mkdir()

    def _qualify(self):
        return qualify_cura_runtime(
            self.root, "5.14.0", expected_receipt_sha256="a" * 64,
            scratch_parent=self.scratch,
        )

    @patch("slicer_worker.cura_runtime_qualification.run_staged_acceptance")
    @patch("slicer_worker.cura_runtime_qualification.verify_cura_source_receipt")
    def test_gate_requires_provenance_before_native_launch(self, verify, run):
        verify.side_effect = WorkerError("untrusted runtime")
        with self.assertRaises(WorkerError):
            self._qualify()
        run.assert_not_called()

    @patch("slicer_worker.cura_runtime_qualification.run_staged_acceptance")
    @patch("slicer_worker.cura_runtime_qualification.verify_cura_source_receipt")
    def test_report_is_bound_to_source_and_actual_fixture_deposition(self, verify, run):
        def native(root, workdir, **kwargs):
            self.assertEqual(root, self.root)
            self.assertTrue((workdir / "input.stl").is_file())
            output = b"G90\nM82\nG1 X1 Y1 E1\nG1 X2 Y2 E2\n"
            (workdir / "output.gcode").write_bytes(output)
            return {"version": "5.14.0", "status": "completed",
                    "candidate_only": True, "bytes": len(output)}
        run.side_effect = native
        result = self._qualify()
        self.assertEqual(result["status"], "baseline_qualified")
        self.assertEqual(result["source_receipt_sha256"], "a" * 64)
        self.assertEqual(result["deposition_moves"], 2)
        self.assertTrue(result["candidate_only"])
        self.assertEqual(verify.call_count, 2)
        self.assertEqual(list(self.scratch.iterdir()), [])

        # A runtime that changes during execution cannot receive a receipt.
        verify.side_effect = [None, WorkerError("changed runtime")]
        with self.assertRaises(WorkerError):
            self._qualify()

    @patch("slicer_worker.cura_runtime_qualification.run_staged_acceptance")
    @patch("slicer_worker.cura_runtime_qualification.verify_cura_source_receipt")
    def test_native_travel_or_wrong_tool_is_not_qualified(self, verify, run):
        for output in (b"G1 X1 Y1\n", b"T1\nG1 X1 Y1 E1\n"):
            def native(root, workdir, **kwargs):
                (workdir / "output.gcode").write_bytes(output)
                return {"version": "5.14.0", "status": "completed",
                        "candidate_only": True, "bytes": len(output)}
            run.side_effect = native
            with self.subTest(output=output), self.assertRaises(WorkerError):
                self._qualify()
            self.assertEqual(list(self.scratch.iterdir()), [])
