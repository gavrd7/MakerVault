import json
from unittest import TestCase

from slicer_worker.anycubic_offline_readiness import (
    CAPACITY_LEGS, CAPACITY_KEYS, extended_report, parse_extended_report,
    full_offline_readiness,
)
from slicer_worker.anycubic_feature_suite_report import SUITES
from slicer_worker.anycubic_native_effects import EFFECT_SUITE_NAMES
from slicer_worker.native_suite_evidence import native_suite_receipt


class AnycubicOfflineReadinessTests(TestCase):
    def test_full_acceptance_distinct_from_baseline_and_physical_printing(self):
        extended = extended_report("2.0.0.7",
                                   capacity=dict.fromkeys(CAPACITY_LEGS, True),
                                   flush_multiplier=True, independent_support=True,
                                   tower_flush_research={"directional": True, "multiplier": True, "low_volume": False, "source_local_contract": True})
        self.assertEqual(parse_extended_report(json.dumps(extended).encode(),
                                              expected_version="2.0.0.7"), extended)
        pieces = dict(baseline=True, feature_suites=dict.fromkeys(SUITES.values(), True),
                      effect_suites=dict.fromkeys(EFFECT_SUITE_NAMES.values(), True),
                      extended=extended)
        self.assertTrue(full_offline_readiness(**pieces))
        for field in ("feature_suites", "effect_suites"):
            for suite in pieces[field]:
                with self.subTest(suite=suite):
                    self.assertFalse(full_offline_readiness(**{
                        **pieces, field: {**pieces[field], suite: False}}))
                    self.assertFalse(full_offline_readiness(**{
                        **pieces, field: {k: v for k, v in pieces[field].items() if k != suite}}))
        for leg in CAPACITY_KEYS:
            self.assertFalse(full_offline_readiness(**{
                **pieces, "extended": {**extended,
                    "capacity": {**extended["capacity"], leg: False}}}))
        self.assertFalse(full_offline_readiness(**{
            **pieces, "extended": {**extended, "flush_multiplier": False}}))
        self.assertFalse(full_offline_readiness(**{**pieces, "extended": {**extended, "independent_support": False}}))
        for key in ("directional", "multiplier", "source_local_contract"):
            self.assertFalse(full_offline_readiness(**{**pieces, "extended": {**extended,
                "tower_flush_research": {**extended["tower_flush_research"], key: False}}}))
        self.assertFalse(full_offline_readiness(**{**pieces, "baseline": False}))
        self.assertFalse(full_offline_readiness(**{**pieces, "extended": None}))

    def test_missing_and_stale_legs_cannot_qualify_a_binary(self):
        report = extended_report("2.0.0.7", capacity=dict.fromkeys(CAPACITY_LEGS, True),
                                 flush_multiplier=False, independent_support=True,
                                 tower_flush_research={"directional": True, "multiplier": True, "low_volume": False, "source_local_contract": True})
        for changed in (
            {**report, "version": "2.0.0.8"},
            {**report, "schema": True},
            {**report, "flush_multiplier": 1},
            {**report, "capacity": {}},
            {**report, "capacity": {**report["capacity"], "5-tools-tower-on": "true"}},
        ):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                parse_extended_report(json.dumps(changed).encode(), expected_version="2.0.0.7")
        for state in (False, True):
            receipt = native_suite_receipt(
                "anycubicslicernext", "2.0.0.7", "a" * 64,
                {"anycubic-expanded-materials-5-8": state})
            self.assertEqual(receipt["features"]["expanded_material_gcode"],
                             "passed" if state else "failed")
            self.assertEqual(receipt["features"]["printer_submission"], "not_tested")

    def test_nine_to_sixteen_evidence_is_independent(self):
        eight = native_suite_receipt("anycubicslicernext", "2.0.0.7", "a"*64,
            {"anycubic-expanded-materials-5-8": True})
        self.assertEqual(eight["features"]["full_material_gcode"], "not_tested")
        full = native_suite_receipt("anycubicslicernext", "2.0.0.7", "a"*64,
            {"anycubic-expanded-materials-5-8": True,
             "anycubic-expanded-materials-9-16": False})
        self.assertEqual(full["features"]["expanded_material_gcode"], "passed")
        self.assertEqual(full["features"]["full_material_gcode"], "failed")
