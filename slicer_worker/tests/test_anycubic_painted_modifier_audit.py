"""A purge tower or native tool selection cannot qualify painted modifier output."""
import unittest

from slicer_worker.anycubic_painted_modifier_audit import (
    audit_anycubic_painted_modifier_model,
)
from slicer_worker.runner import WorkerError
from slicer_worker.tests.test_anycubic_painted_modifier_validator import painted_modifier


def gcode(*, painted_on_model=True, other_tool=False):
    rows = ["G90", "M83"]
    for tool in (0, 1, *((2,) if other_tool else ())):
        rows.append(f"T{tool}")
        x = 1 if tool != 1 or painted_on_model else 40
        rows.append(f"G0 X{x} Y2 Z5")
        for step in range(12):
            x = (2 if step % 2 else 3) if tool != 1 or painted_on_model else (
                42 if step % 2 else 43)
            rows.append(f"G1 X{x} Y2 Z5 E0.1")
    return ("\n".join(rows) + "\n").encode()


class AnycubicPaintedModifierGcodeTests(unittest.TestCase):
    def test_both_real_tools_deposit_inside_original_printable_part(self):
        result = audit_anycubic_painted_modifier_model(gcode(), painted_modifier())
        self.assertEqual(result["source_positive_e_moves_by_tool"], {0: 12, 1: 12})
        self.assertFalse(result["physical_ace_mapping_verified"])
        self.assertFalse(result["modifier_effect_qualified"])

    def test_painted_tool_on_wipe_tower_does_not_count(self):
        with self.assertRaisesRegex(WorkerError, "painted source tools"):
            audit_anycubic_painted_modifier_model(
                gcode(painted_on_model=False), painted_modifier())

    def test_extra_tool_deposit_inside_model_is_rejected(self):
        with self.assertRaisesRegex(WorkerError, "Unexpected native tool"):
            audit_anycubic_painted_modifier_model(
                gcode(other_tool=True), painted_modifier())

    def test_foreign_tool_purge_outside_source_or_stationary_is_rejected(self):
        clean = gcode()
        for injected in (
            b"T2\nG0 X40 Y40 Z5\nG1 X41 Y40 Z5 E0.1\n",
            b"T2\nG0 X40 Y40 Z5\nG1 E0.1\n",
        ):
            with self.subTest(injected=injected), self.assertRaisesRegex(
                    WorkerError, "Unexpected native tool"):
                audit_anycubic_painted_modifier_model(
                    clean + injected, painted_modifier())

    def test_nonextruding_or_invalid_data_cannot_pass(self):
        for raw in (b"G90\nT0\nT1\nG0 X4 Y4 Z4\n", b"\xff",
                    b"G90\nM83\nG1 X2 Y2 Z5 E0.1\n"):
            with self.subTest(raw=raw), self.assertRaises(WorkerError):
                audit_anycubic_painted_modifier_model(raw, painted_modifier())
        with self.assertRaises(WorkerError):
            audit_anycubic_painted_modifier_model(gcode(), b"not a 3mf")
