"""Effects must be sourced from actual native A/B diagnostic outcomes."""
import json
from unittest import TestCase

from slicer_worker.anycubic_native_effects import (
    effect_report, parse_effect_report, native_directional_flush_effect,
)
from slicer_worker.native_suite_evidence import native_suite_receipt


class AnycubicNativeEffectEvidenceTests(TestCase):
    def test_verified_tower_and_failed_directional_flush_remain_distinct(self):
        result = effect_report(
            "2.0.0.7", prime_tower_position=True, flush_volume_effect=False)
        suites = parse_effect_report(json.dumps(result).encode(), expected_version="2.0.0.7")
        self.assertEqual(suites, {
            "anycubic-prime-tower-position": True,
            "anycubic-directional-flush": False,
        })
        receipt = native_suite_receipt(
            "anycubicslicernext", "2.0.0.7", "a" * 64,
            {"anycubic-kobra-x-worker-stl": True,
             "anycubic-kobra-x-3mf": True,
             **suites})
        self.assertEqual(receipt["features"]["prime_tower_position"], "passed")
        self.assertEqual(receipt["features"]["flush_volume_effect"], "failed")
        self.assertEqual(receipt["features"]["colour_painting"], "not_tested")
        self.assertEqual(receipt["features"]["printer_submission"], "not_tested")
        self.assertFalse(receipt["complete_feature_parity"])

    def test_omission_of_separate_effect_tests_never_implies_pass(self):
        receipt = native_suite_receipt(
            "anycubicslicernext", "2.0.0.8", "b" * 64,
            {"anycubic-kobra-x-3mf": True})
        self.assertEqual(receipt["features"]["prime_tower_position"], "not_tested")
        self.assertEqual(receipt["features"]["flush_volume_effect"], "not_tested")

    def test_real_native_flush_effect_requires_two_finite_differentials(self):
        controls = {
            80: {"tower_positive_e_mm": 300.0,
                 "stationary_positive_e_mm": 25.0},
            260: {"tower_positive_e_mm": 300.0,
                  "stationary_positive_e_mm": 25.0},
        }
        self.assertFalse(native_directional_flush_effect(controls))
        self.assertFalse(native_directional_flush_effect({
            **controls, 260: {
                "tower_positive_e_mm": 315.0,
                "stationary_positive_e_mm": 25.0}}))
        self.assertTrue(native_directional_flush_effect({
            **controls, 260: {
                "tower_positive_e_mm": 330.0,
                "stationary_positive_e_mm": 25.0}}))
        self.assertTrue(native_directional_flush_effect({
            **controls, 260: {
                "tower_positive_e_mm": 300.0,
                "stationary_positive_e_mm": 50.0}}))
        self.assertFalse(native_directional_flush_effect({
            **controls, 260: {"tower_positive_e_mm": 200.0,
                             "stationary_positive_e_mm": 25.0}}))
        self.assertFalse(native_directional_flush_effect({
            **controls, 260: {"tower_positive_e_mm": 325.0,
                             "stationary_positive_e_mm": 0.0}}))
        for invalid in (
            {80: controls[80]},
            {80: controls[80], 260: {"tower_positive_e_mm": float("nan"),
                                     "stationary_positive_e_mm": 25}},
            {80: controls[80], 260: {"tower_positive_e_mm": -10,
                                     "stationary_positive_e_mm": 25}},
            {80: controls[80], 260: {"tower_positive_e_mm": 500}},
            {80: controls[80], 260: {"tower_positive_e_mm": True,
                                     "stationary_positive_e_mm": 25}},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                native_directional_flush_effect(invalid)

    def test_bad_identity_and_uncertain_results_fail_closed(self):
        report = effect_report("2.0.0.7", prime_tower_position=True,
                               flush_volume_effect=False)
        variants = [
            {**report, "version": "2.0.0.8"},
            {**report, "engine": "orcaslicer"},
            {**report, "effects": {**report["effects"], "flush_volume_effect": "true"}},
            {**report, "effects": {"prime_tower_position": True}},
            {**report, "schema": True},
        ]
        for bad in variants:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_effect_report(json.dumps(bad).encode(),
                                    expected_version="2.0.0.7")
        for bad in (None, 1, "true"):
            with self.assertRaises(ValueError):
                effect_report("2.0.0.7", prime_tower_position=bad,
                              flush_volume_effect=False)


    def test_directional_cell_requires_correct_order_and_requested_volume(self):
        import math
        from slicer_worker.anycubic_native_effects import native_pair_flush_effect
        from slicer_worker.anycubic_material_audit import audit_directional_fixture_purge
        raw = b"M83\nG1 Z2\nT0\nT1\nG1 X20 Y20\nG1 X21 Y20 E10\n;;; G1 E100\nT0\nG1 X22 Y20 E10\nT1\nG1 X23 Y20 E10\nT0\nG1 X24 Y20 E10\n"
        baseline = audit_directional_fixture_purge(raw)
        self.assertEqual(baseline, {(0, 1): (2, 20.0), (1, 0): (2, 20.0)})
        additional = 180 * 2 / (math.pi * (1.75 / 2) ** 2)
        forward = {**baseline, (0, 1): (2, 20 + additional)}
        self.assertTrue(native_pair_flush_effect(
            baseline, forward, pair=(0, 1), requested_delta_mm3=180))
        self.assertFalse(native_pair_flush_effect(
            baseline, forward, pair=(1, 0), requested_delta_mm3=180))
        self.assertFalse(native_pair_flush_effect(
            baseline, {**forward, (1, 0): (2, 20 + additional)},
            pair=(0, 1), requested_delta_mm3=180))
        self.assertFalse(native_pair_flush_effect(
            baseline, baseline, pair=(0, 1), requested_delta_mm3=180))
