"""The official native feature suite must never infer untested effects."""
import json
from unittest import TestCase

from slicer_worker.anycubic_feature_suite_report import (
    SUITES, combined_feature_effect, feature_report, parse_feature_report)
from slicer_worker.native_suite_evidence import native_suite_receipt


class AnycubicFeatureSuiteReportTests(TestCase):
    def test_full_report_retains_failed_painted_negative_as_failed_only(self):
        results = {name: True for name in SUITES}
        results["negative_volumes"] = False
        results["combined_features"] = False
        report = feature_report("2.0.0.7", **results)
        suites = parse_feature_report(
            json.dumps(report).encode(), expected_version="2.0.0.7")
        evidence = native_suite_receipt(
            "anycubicslicernext", "2.0.0.7", "a" * 64, {
                "anycubic-kobra-x-worker-stl": True,
                **suites,
            })
        self.assertEqual(set(suites), set(SUITES.values()))
        for name in results:
            self.assertEqual(evidence["features"][name],
                             "passed" if results[name] else "failed")
        self.assertFalse(evidence["complete_feature_parity"])

    def test_omitted_changed_unexpected_or_string_results_fail_closed(self):
        good = feature_report("2.0.0.7", **{name: False for name in SUITES})
        for changed in (
            {**good, "version": "2.0.0.8"},
            {**good, "engine": "orcaslicer"},
            {**good, "schema": True},
            {**good, "features": {**good["features"], "extra": True}},
            {**good, "features": {name: False for name in SUITES
                                  if name != "negative_volumes"}},
            {**good, "features": {**good["features"], "negative_volumes": "false"}},
        ):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                parse_feature_report(json.dumps(changed).encode(),
                                     expected_version="2.0.0.7")
        for invalid in (b"", b"not json", b"{" * 4097, b"\xff"):
            with self.subTest(invalid=invalid[:20]), self.assertRaises(ValueError):
                parse_feature_report(invalid, expected_version="2.0.0.7")
        with self.assertRaises(ValueError):
            feature_report("2.0.0.7", multi_material_gcode=True)

    def test_combined_success_requires_every_component_and_painted_tool(self):
        complete = {name: True for name in SUITES}
        self.assertTrue(feature_report("2.0.0.7", **complete)
                        ["features"]["combined_features"])
        for missing in SUITES:
            if missing == "combined_features":
                continue
            with self.subTest(missing=missing), self.assertRaises(ValueError):
                feature_report("2.0.0.7", **{**complete, missing: False})
        for missing in ("multi_material_gcode",):
            with self.subTest(missing=missing), self.assertRaises(ValueError):
                feature_report("2.0.0.7", **{**complete,
                    "combined_features": False, missing: False,
                    "colour_painting": True})



    def test_combined_evidence_requires_independent_multi_model_support_and_all_legs(self):
        individual = {name: True for name in SUITES if name != "combined_features"}
        legs = {(False, False, True): True, (True, False, True): True,
                (True, True, True): True, (True, True, False): True}
        data = dict(individual=individual, multi_paint=legs,
                    two_model_support=True, object_density=True,
                    combined_colour_layers=True, paint_combinations=[True] * 10,
                    semantic_effects=True)
        self.assertTrue(combined_feature_effect(**data))
        for change in (
            {"two_model_support": False}, {"two_model_support": 1},
            {"multi_paint": {}},
            {"multi_paint": {key: True for key in legs if key != (True, True, False)}},
            {"multi_paint": {**legs, (True, True, True): False}},
            {"individual": {**individual, "positive_modifiers": False}},
            {"paint_combinations": []},
            {"paint_combinations": [True] * 9 + [False]},
        ):
            with self.subTest(change=change):
                self.assertFalse(combined_feature_effect(**{**data, **change}))
