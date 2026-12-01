"""Painted native T1 must follow a changed source-face mask, not just appear."""
from django.test import SimpleTestCase

from slicer_worker.elegoo_native_colour_face_probe import (
    count_native_painted_face_moves, verify_native_paint_face_swap)
from slicer_worker.runner import WorkerError


def gcode(face):
    y = 100.7 if face == "front" else 119.3
    lines = ["G90", "M83", "T0", "G0 X70 Y110 Z1", "T1",
             f"G0 X69 Y{y:.1f} Z1"]
    for i in range(40):
        lines.append(f"G1 X{70 + (i % 2)} Y{y:.1f} E0.05")
    return ("\n".join(lines) + "\n").encode()


class NativeElegooColourFaceSwapTests(SimpleTestCase):
    def test_native_t1_moves_follow_front_and_back_source_faces(self):
        before = count_native_painted_face_moves(gcode("front"))
        after = count_native_painted_face_moves(gcode("back"))
        self.assertEqual(before["front"], 40)
        self.assertEqual(after["back"], 40)
        proof = verify_native_paint_face_swap(gcode("front"), gcode("back"))
        self.assertTrue(proof["native_face_tool_assignment_verified"])

    def test_t1_in_wrong_model_face_is_rejected(self):
        with self.assertRaises(WorkerError):
            verify_native_paint_face_swap(gcode("front"), gcode("front"))

    def test_tool_changes_and_tower_only_cannot_qualify_faces(self):
        tower = b"G90\nM83\nT0\nG0 X150 Y150 Z1\nT1\n" + (
            b"G1 X151 Y150 E0.05\n" * 40)
        with self.assertRaises(WorkerError):
            verify_native_paint_face_swap(tower, gcode("back"))
