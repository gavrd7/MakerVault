"""Cura offline output auditing with bounded streaming."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from slicer_worker.cura_gcode_audit import audit_cura_offline_gcode
from slicer_worker.runner import WorkerError


class CuraGcodeAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "output.gcode"

    def test_printing_motion_fixture(self):
        self.path.write_bytes(b";CuraEngine\nG28\nG0 X1 Y2\nG1 X10 Y12 E0.5\nG1 X20 Y15 E0.7\n")
        report = audit_cura_offline_gcode(self.path)
        self.assertEqual(report["candidate_extrusions"], 2)
        self.assertEqual(report["motion_lines"], 3)

    def test_comment_or_travel_only_is_not_deposition(self):
        for payload in (b";G1 X1 Y1 E3\n", b"G0 X1 Y1\nG1 X10 Y10 F1200\n",
                        b"G1 E5 F1000\n", b""):
            with self.subTest(payload=payload), self.assertRaises(WorkerError):
                self.path.write_bytes(payload)
                audit_cura_offline_gcode(self.path)

    def test_nul_after_first_64k_rejected(self):
        self.path.write_bytes(
            b"; harmless\n" * 8000 + b"G1 X10 Y10 E1\n" + b";NUL\x00\n"
        )
        with self.assertRaises(WorkerError):
            audit_cura_offline_gcode(self.path)

    def test_symlink_output_rejected(self):
        target = Path(self.temp.name) / "target.gcode"
        target.write_bytes(b"G1 X1 Y1 E1\n")
        self.path.symlink_to(target)
        with self.assertRaises(WorkerError):
            audit_cura_offline_gcode(self.path)

    def test_oversized_line_rejected(self):
        self.path.write_bytes(b";" + b"a" * (128 * 1024 + 1) + b"\nG1 X10 Y10 E1\n")
        with self.assertRaises(WorkerError):
            audit_cura_offline_gcode(self.path)

    def test_g0_and_g00_count_but_g10_does_not(self):
        self.path.write_bytes(
            b"G0 X0 Y0\nG00 X1 Y2\nG01 X2 Y3 E0.5\nG10 X4 Y5 E2\n"
        )
        report = audit_cura_offline_gcode(self.path)
        self.assertEqual(report["motion_lines"], 3)
        self.assertEqual(report["candidate_extrusions"], 1)
