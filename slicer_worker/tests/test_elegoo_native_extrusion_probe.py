"""Proof that Elegoo native multi-object acceptance rejects missing deposition."""
import unittest

from scripts.probe_elegoo_native import verify_independent_object_extrusion


def fixture(*, both=True, relative_e=False):
    lines = ["G90", "M83" if relative_e else "M82", "G92 E0"]
    e = 0.0
    for center in ((85, 155) if both else (85,)):
        for index in range(40):
            e += 0.1
            lines.append(f"G1 X{center + (index % 5)} Y{70 + index // 5} E{0.1 if relative_e else e:.4f}")
    return ("\n".join(lines) + "\n").encode()


class ElegooNativeDepositionTests(unittest.TestCase):
    def test_two_spatially_separated_positive_extrusion_groups(self):
        for relative in (False, True):
            with self.subTest(relative_e=relative):
                proof = verify_independent_object_extrusion(fixture(relative_e=relative))
                self.assertEqual(proof["independent_objects_with_positive_e"], 2)
                self.assertGreater(proof["separation_mm"], 50)
                self.assertGreater(proof["left_moves"], 20)
                self.assertGreater(proof["right_moves"], 20)

    def test_single_object_cannot_be_mistaken_for_two_models(self):
        with self.assertRaisesRegex(ValueError, "insufficient separated"):
            verify_independent_object_extrusion(fixture(both=False))

    def test_travel_moves_do_not_prove_object_extrusion(self):
        data = fixture(both=False) + b"G0 X155 Y80\n" + b"G1 X156 Y80\n" * 50
        with self.assertRaisesRegex(ValueError, "insufficient separated"):
            verify_independent_object_extrusion(data)
