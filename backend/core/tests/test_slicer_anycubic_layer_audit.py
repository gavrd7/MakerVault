"""Anycubic independently painted models must each retain native layer heights."""

from unittest import TestCase

from core.slicer_anycubic_layer_audit import audit_anycubic_multi_object_layers
from core.tests.test_slicer_prusa_plate import cube, item


def sources(*, expected_right=.2, include_left=True):
    left = item(x_mm=-35)
    if include_left:
        left["variable_layer_profile"] = {"version": 1, "bands": [
            {"from_mm": 5, "to_mm": 15, "layer_mm": .12}]}
    right = item(x_mm=35, variable_layer_profile={"version": 1, "bands": [
        {"from_mm": 5, "to_mm": 15, "layer_mm": expected_right}]})
    return [(left, cube()), (right, cube())]


def native_gcode(*, left=.12, right=.2):
    # Interleave the two model-local Z schedules as a real shared native
    # plate does. A global Z-only check could mistake either one's layers
    # for those of its neighbour.
    steps = []
    for x, height in ((90, left), (160, right)):
        for index in range(1, int(20 / height)):
            steps.append((round(index * height, 5), x))
    steps.sort()
    lines = ["G90", "M82", "G92 E0"]
    for index, (z, x) in enumerate(steps, 1):
        lines.extend([
            f";Z:{z:.5f}", f"G0 X{x} Y105",
            f"G1 X{x + .4} Y105 E{index * .03:.5f}",
        ])
    return ("\n".join(lines) + "\n").encode()


class AnycubicIndependentLayerAuditTests(TestCase):
    def audit(self, data, models):
        return audit_anycubic_multi_object_layers(
            data, models, bed_width=250, bed_depth=210, base_layer_mm=.2)

    def test_both_independently_extruded_models_keep_their_z_schedules(self):
        result = self.audit(native_gcode(), sources())
        self.assertEqual([round(row["target_layer_mm"], 2) for row in result],
                         [.12, .2])
        self.assertTrue(all(row["verified_steps"] >= 4 for row in result))

    def test_second_model_must_not_borrow_first_models_variable_layers(self):
        with self.assertRaisesRegex(ValueError, "layer schedule"):
            self.audit(native_gcode(), sources(expected_right=.3))

    def test_first_model_must_not_borrow_other_models_variable_layers(self):
        with self.assertRaisesRegex(ValueError, "layer schedule"):
            self.audit(native_gcode(left=.2), sources())

    def test_unmodified_second_model_still_checks_native_base_height(self):
        models = sources()
        models[1][0].pop("variable_layer_profile")
        rows = self.audit(native_gcode(), models)
        self.assertEqual([round(row["target_layer_mm"], 2) for row in rows],
                         [.12, .2])
        with self.assertRaisesRegex(ValueError, "layer schedule"):
            self.audit(native_gcode(right=.3), models)

    def test_unqualified_shapes_and_fake_gcode_are_rejected(self):
        for models in ([], sources(include_left=False)[:1]):
            with self.assertRaisesRegex(ValueError, "two owned models"):
                self.audit(native_gcode(), models)
        with self.assertRaises(ValueError):
            self.audit(b";Z:1\n;Z:2\n;Z:3\n", sources())
