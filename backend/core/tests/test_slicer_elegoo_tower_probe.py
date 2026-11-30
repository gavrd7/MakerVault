"""A native tower setting must move positive-E tower paths, not only JSON."""
from django.test import SimpleTestCase

from slicer_worker.elegoo_native_tower_probe import verify_native_tower_translation
from slicer_worker.runner import WorkerError


def tower_gcode(x, y=160, *, annotated=True, moved=True):
    rows = ["G90", "M83", "T0"]
    if annotated:
        rows.append("; FEATURE:Wipe tower")
    rows.append(f"G0 X{x} Y{y} Z1")
    for index in range(30 if moved else 4):
        rows.append(f"G1 X{x + (index % 2) * 2} Y{y + (index % 3)} E0.05")
    rows.append("T1")
    rows.append(f"G0 X{x} Y{y} Z1")
    for index in range(30 if moved else 4):
        rows.append(f"G1 X{x + (index % 2) * 2} Y{y + (index % 3)} E0.05")
    return ("\n".join(rows) + "\n").encode()


class NativeElegooTowerPositionTests(SimpleTestCase):
    def test_real_tower_extrusion_shifts_by_the_requested_distance(self):
        proof = verify_native_tower_translation(
            tower_gcode(45), tower_gcode(105), delta_x=60)
        self.assertEqual(proof["observed_tower_delta_mm"], [60.0, 0.0])
        self.assertFalse(proof["printer_hardware_verified"])

    def test_ignored_tower_position_fails(self):
        with self.assertRaises(WorkerError):
            verify_native_tower_translation(
                tower_gcode(45), tower_gcode(45), delta_x=60)

    def test_unannotated_or_undeposited_tower_does_not_qualify(self):
        with self.assertRaises(WorkerError):
            verify_native_tower_translation(
                tower_gcode(45, annotated=False),
                tower_gcode(105), delta_x=60)
        with self.assertRaises(WorkerError):
            verify_native_tower_translation(
                tower_gcode(45, moved=False), tower_gcode(105),
                delta_x=60)
