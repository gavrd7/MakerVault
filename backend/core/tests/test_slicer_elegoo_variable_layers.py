"""Version-neutral offline audit of real native deposited layer heights."""
from django.test import SimpleTestCase
from core.slicer_variable_layers import audit_native_positive_e_variable_layers

BANDS = [{"from_mm": 2, "to_mm": 8, "layer_mm": .12},
         {"from_mm": 11, "to_mm": 17, "layer_mm": .24}]


def movement_fixture(*, variable=True):
    lines = ["G90", "M83"]
    steps = ((2., 41, .12), (11., 23, .24)) if variable else ((2., 75, .2), (11., 30, .2))
    for start, count, inc in steps:
        for i in range(count):
            lines.append(f"G0 Z{start + i * inc:.4f}")
            lines.append(f"G1 X{20 if i % 2 else 21} Y10 E0.1")
    return ("\n".join(lines) + "\n").encode()


class NativePositiveELayerAuditTests(SimpleTestCase):
    def test_exact_independent_band_schedules_are_real_deposited_moves(self):
        result = audit_native_positive_e_variable_layers(
            movement_fixture(), BANDS)
        self.assertEqual(len(result["verified_bands"]), 2)
        self.assertGreaterEqual(
            result["verified_bands"][0]["matching_positive_e_steps"], 20)
        self.assertGreaterEqual(
            result["verified_bands"][1]["matching_positive_e_steps"], 10)

    def test_fixed_layers_are_not_mistaken_for_variable_layers(self):
        with self.assertRaisesRegex(ValueError, "requested layer height"):
            audit_native_positive_e_variable_layers(movement_fixture(variable=False), BANDS)

    def test_z_moves_without_deposition_cannot_approve_a_band(self):
        raw = b"G90\nM83\n" + b"".join(
            f"G0 Z{2 + i * .12:.4f}\n".encode() for i in range(45))
        with self.assertRaisesRegex(ValueError, "lacks deposited"):
            audit_native_positive_e_variable_layers(raw, BANDS)


class NativeElegooCombinedPaintAndVariableLayerEligibilityTests(SimpleTestCase):
    def test_three_real_binary_qualified_single_paint_channels(self):
        from core.slicer_elegoo_combined import eligible_elegoo_paint_layers
        for channel in ("support_paint", "seam_paint", "fuzzy_skin_paint"):
            item = {
                channel: {"version": 2, "regions": [{"slot": 0, "patches": []}]},
                "variable_layer_profile": {"version": 1, "bands": BANDS},
            }
            with self.subTest(channel=channel):
                self.assertEqual(eligible_elegoo_paint_layers(
                    [item], version="1.5.3.5", multimaterial=False), channel)
                for change in (
                    {channel: {"version": 2, "regions": [{"slot": 1}]}},
                    {"colour_paint": {"version": 2, "regions": [{"slot": 0}]}},
                    {"modifier_volumes": [{"kind": "negative"}]},
                    {"process_overrides": {"wall_loops": 3}},
                    {"variable_layer_profile": {"version": 1, "bands": [
                        {"from_mm": 2, "to_mm": 8, "layer_mm": 3.0}]}},
                    {"seam_paint" if channel != "seam_paint" else "support_paint":
                         {"version": 2, "regions": [{"slot": 0}]}},
                ):
                    with self.subTest(change=change):
                        self.assertIsNone(eligible_elegoo_paint_layers(
                            [{**item, **change}], version="1.5.3.5",
                            multimaterial=False))
                self.assertEqual(eligible_elegoo_paint_layers(
                    [item], version="1.5.3.4", multimaterial=False), channel)
                self.assertIsNone(eligible_elegoo_paint_layers(
                    [item], version="1.5.3.5", multimaterial=True))
                self.assertIsNone(eligible_elegoo_paint_layers(
                    [item, item], version="1.5.3.5", multimaterial=False))
