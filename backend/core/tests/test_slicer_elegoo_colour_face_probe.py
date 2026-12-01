"""Painted native T1 must follow a changed source-face mask, not just appear."""
from django.test import SimpleTestCase

from slicer_worker.elegoo_native_colour_face_probe import (
    count_native_painted_face_moves, verify_native_paint_face_swap,
    verify_four_canvas_face_tools)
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


def four_face_gcode(*, reverse=False):
    """Only actual moving material on each required face can pass."""
    lines = ["G90", "M83"]
    for tool, (x, y, axis) in enumerate(
            ((70, 100.7, "X"), (85, 110, "Y"), (70, 119.3, "X")), start=1):
        lines.extend((f"T{tool}", f"G0 X{x - (1 if axis == 'X' else 0)} "
                                  f"Y{y - (1 if axis == 'Y' else 0)} Z1"))
        if reverse and tool == 2:
            lines[-1] = "G0 X100 Y150 Z1"
        for i in range(40):
            if reverse and tool == 2:
                lines.append(f"G1 X{100 + (i % 2)} Y150 E0.05")
            elif axis == "X":
                lines.append(f"G1 X{x + (i % 2)} Y{y} E0.05")
            else:
                lines.append(f"G1 X{x} Y{y + (i % 2)} E0.05")
    return ("\\n".join(lines) + "\\n").encode()


class ElegooFourColourFaceTests(SimpleTestCase):
    def test_four_independent_painted_face_toolpaths(self):
        result = verify_four_canvas_face_tools(four_face_gcode())
        self.assertTrue(result["source_face_tool_assignments_verified"])
        self.assertEqual(
            {value["native_tool"] for value in result["source_face_evidence"].values()},
            {1, 2, 3})

    def test_wrong_face_tool_does_not_qualify_as_four_colour_paint(self):
        with self.assertRaises(WorkerError):
            verify_four_canvas_face_tools(four_face_gcode(reverse=True))
