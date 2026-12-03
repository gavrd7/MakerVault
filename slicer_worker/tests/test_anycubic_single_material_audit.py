"""Real G-code movement, not comments/purge-only text, proves single STL slicing."""
from unittest import TestCase

from slicer_worker.anycubic_single_material_audit import verify_single_material_deposition
from slicer_worker.runner import WorkerError


class AnycubicSingleMaterialNativeAuditTests(TestCase):
    def test_valid_relative_extrusion_and_absolute_xy(self):
        gcode = ["G90", "M83", "G1 X50 Y50"]
        for index in range(20):
            gcode.append("G1 X%.2f Y50 E0.24" % (50+(index+1)*0.2))
        report = verify_single_material_deposition(("\n".join(gcode)+"\n").encode())
        self.assertEqual(report["deposited_xy_moves"], 20)
        self.assertGreater(report["deposited_xy_distance_mm"], 3)
        self.assertFalse(report["physical_printer_verified"])

    def test_valid_absolute_extrusion_reset_and_relative_xy(self):
        gcode = ["G90", "M82", "G92 E0", "G1 X20 Y20", "G91"]
        for index in range(15):
            gcode.append("G1 X0.4 E%.2f" % ((index+1)*0.18))
        proof = verify_single_material_deposition("\n".join(gcode).encode())
        self.assertEqual(proof["deposited_xy_moves"], 15)

    def test_rejects_comment_text_stationary_purge_retractions_and_travel(self):
        rows = ["; G1 X50 Y50 E100", "G90", "M83", "G1 X10 Y10"]
        rows += ["G1 E1.5"]*100
        rows += ["G1 X10 Y10 E-0.1"]*40
        rows += ["G1 X%.2f Y10" % (10+i*.1) for i in range(50)]
        with self.assertRaisesRegex(WorkerError, "deposited XY"):
            verify_single_material_deposition("\n".join(rows).encode())

    def test_invalid_utf8_nonfinite_and_insufficient_moves_fail(self):
        for raw in (b"\xff", b"G90\nM83\nG1 Xnan Y5 E3\n",
                    b"G90\nM83\nG1 X1 Y2 E0.1\n"):
            with self.subTest(raw=raw), self.assertRaises(WorkerError):
                verify_single_material_deposition(raw)
        with self.assertRaises(WorkerError):
            verify_single_material_deposition(b"G1 X1 E3", minimum_moves=0)
