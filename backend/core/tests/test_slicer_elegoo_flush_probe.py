"""A native flushing configuration must change deposited purge, not only JSON."""
from django.test import SimpleTestCase

from slicer_worker.elegoo_native_flush_probe import verify_native_flush_effect
from slicer_worker.runner import WorkerError


def flush_gcode(purge_e=0.05, *, annotated=True, change=True):
    lines = ["G90", "M83", "T0", "G0 X45 Y160 Z1"]
    if annotated:
        lines.append("; FEATURE:Wipe tower")
    for index in range(30):
        lines.append(f"G1 X{45 + index % 2} Y160 E{purge_e}")
    if change:
        lines.append("T1")
    for index in range(30):
        lines.append(f"G1 X{45 + index % 2} Y162 E{purge_e}")
    return ("\n".join(lines) + "\n").encode()


class NativeElegooFlushEffectTests(SimpleTestCase):
    def test_real_deposited_purge_change_passes(self):
        proof = verify_native_flush_effect(
            flush_gcode(.05), flush_gcode(.15))
        self.assertGreater(proof["native_purge_delta_mm"], 1)
        self.assertFalse(proof["firmware_purge_verified"])

    def test_unchanged_purge_fails_even_if_json_was_edited(self):
        with self.assertRaises(WorkerError):
            verify_native_flush_effect(flush_gcode(.05), flush_gcode(.05))

    def test_missing_tower_extrusion_or_toolchanges_fails(self):
        for before, after in (
                (flush_gcode(.05, annotated=False), flush_gcode(.15)),
                (flush_gcode(.05, change=False), flush_gcode(.15)),
                (flush_gcode(.05), flush_gcode(.15, change=False))):
            with self.subTest(case=before[:32]), self.assertRaises(WorkerError):
                verify_native_flush_effect(before, after)
