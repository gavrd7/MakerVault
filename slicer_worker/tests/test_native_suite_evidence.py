"""A real suite result covers only its asserted native feature effects."""
import unittest

from slicer_worker.engine_registry import SUPPORTED
from slicer_worker.native_suite_evidence import native_suite_receipt, SUITE_COVERAGE


class SuiteEvidenceTests(unittest.TestCase):
    def test_all_seven_engines_have_a_native_fixture_identifier(self):
        self.assertEqual({item[0] for item in SUITE_COVERAGE.values()}, set(SUPPORTED))

    def test_anycubic_3mf_does_not_misreport_unverified_flushing_or_tower(self):
        evidence = native_suite_receipt(
            "anycubicslicernext", "2.0.0.8", "a" * 64, {
                "anycubic-kobra-x-worker-stl": True,
                "anycubic-kobra-x-3mf": True,
            })
        for category in ("single_material_gcode", "multi_material_gcode"):
            self.assertEqual(evidence["features"][category], "passed")
        for category in ("colour_painting", "seam_painting", "support_painting",
                         "fuzzy_painting", "variable_layers",
                         "positive_modifiers", "negative_volumes",
                         "combined_features", "prime_tower_position",
                         "flush_volume_effect", "printer_submission"):
            self.assertEqual(evidence["features"][category], "not_tested")
        self.assertFalse(evidence["complete_feature_parity"])
        self.assertEqual(evidence["version"], "2.0.0.8")

    def test_failed_real_fixture_prevents_green_evidence(self):
        evidence = native_suite_receipt(
            "anycubicslicernext", "2.0.0.8", "b" * 64, {
                "anycubic-kobra-x-worker-stl": True,
                "anycubic-kobra-x-3mf": False,
            })
        self.assertEqual(evidence["features"]["single_material_gcode"], "passed")
        self.assertEqual(evidence["features"]["multi_material_gcode"], "failed")
        self.assertEqual(evidence["features"]["combined_features"], "not_tested")
        evidence = native_suite_receipt(
            "prusaslicer", "2.9.7", "b" * 64,
            {"prusa-native-extrusion": False})
        self.assertEqual(evidence["features"]["single_material_gcode"], "failed")
        self.assertFalse(evidence["complete_feature_parity"])

    def test_painted_negative_failure_does_not_erase_positive_modifier_success(self):
        result = native_suite_receipt(
            "anycubicslicernext", "2.0.0.7", "a" * 64, {
                "anycubic-kobra-x-worker-stl": True,
                "anycubic-kobra-x-3mf": True,
                "anycubic-colour-facets": True,
                "anycubic-positive-modifier-infill": True,
                "anycubic-painted-negative-cutout": False,
                "anycubic-combined-spatial-effects": False,
            })
        self.assertEqual(result["features"]["positive_modifiers"], "passed")
        self.assertEqual(result["features"]["colour_painting"], "passed")
        self.assertEqual(result["features"]["negative_volumes"], "failed")
        self.assertEqual(result["features"]["combined_features"], "failed")
        self.assertEqual(result["features"]["seam_painting"], "not_tested")

    def test_suite_identity_cannot_transfer_to_other_engines(self):
        for bad in (
            {"prusa-native-extrusion": True},
            {"anycubic-kobra-x-3mf": "passed"},
            {"unknown-suite": True},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                native_suite_receipt("orcaslicer", "2.5.3", "c" * 64, bad)
        with self.assertRaises(ValueError):
            native_suite_receipt("orcaslicer", "2.5.3", "c" * 64, {})
        for engine in SUPPORTED:
            suite = next(k for k, x in SUITE_COVERAGE.items() if x[0] == engine)
            self.assertEqual(
                native_suite_receipt(engine, "future.1", "f" * 64, {suite: True})
                ["features"]["single_material_gcode"], "passed")


if __name__ == "__main__":
    unittest.main()
