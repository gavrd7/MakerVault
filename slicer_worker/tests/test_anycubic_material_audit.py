"""Model-local Anycubic G-code audit refuses purge-only or misrouted tools."""
from unittest import TestCase

from slicer_worker.anycubic_material_audit import audit_kobra_x_four_object_deposition
from slicer_worker.runner import WorkerError


def four_regions(*, wrong=False):
    rows = ["G90", "M83"]
    for index, x in enumerate((65, 105, 145, 185)):
        rows.append("T%d" % (2 if wrong and index == 3 else index))
        for step in range(10):
            rows.append("G1 X%.3f Y%.3f E0.22" % (x + step * 0.1, 100 + step * 0.1))
    return "\n".join(rows).encode()


class AnycubicSourceLocalDepositionTests(TestCase):
    def test_four_independent_model_footprints_require_matching_tools(self):
        actual = audit_kobra_x_four_object_deposition(four_regions())
        self.assertEqual(actual["model_tool_positive_moves"], (10, 10, 10, 10))
        self.assertFalse(actual["hardware_mapping_verified"])

    def test_wrong_tool_in_fourth_model_fails_even_with_all_tools_selected(self):
        with self.assertRaisesRegex(WorkerError, "exclusive"):
            audit_kobra_x_four_object_deposition(four_regions(wrong=True))

    def test_purge_tower_only_cannot_satisfy_source_model_deposition(self):
        gcode = b"G90\nM83\n" + b"".join(
            ("T%d\n" % n + "G1 X250 Y200 E1\n" * 10).encode()
            for n in range(4)
        )
        with self.assertRaisesRegex(WorkerError, "footprints"):
            audit_kobra_x_four_object_deposition(gcode)
