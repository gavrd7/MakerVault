"""Future Anycubic versions require reviewer-promoted exact runtime evidence."""
import unittest
from unittest.mock import patch

from core.slicer_native_version_qualification import (
    ANYCUBIC_3MF_FEATURES, anycubic_native_3mf_qualified,
    anycubic_requested_plate_features,
    anycubic_native_prime_tower_qualified,
)


def status(version="2.0.0.8", sha="a" * 64):
    return {
        "installed_versions": {"anycubicslicernext": [
            {"version": version, "binary_sha256": sha, "active": True}]},
        "compatibility": {"anycubicslicernext": {version: {
            "engine": "anycubicslicernext", "version": version,
            "binary_sha256": sha, "cli_startup": "passed",
            "features": {feature: "passed" for feature in ANYCUBIC_3MF_FEATURES},
        }}},
    }


class ReviewedAnycubicVersionTests(unittest.TestCase):
    def test_two_model_seam_fuzzy_composition_uses_only_real_narrow_receipt(self):
        from core.slicer_native_version_qualification import anycubic_requested_plate_features
        first = {"colour_paint": {"regions": [1]},
                 "seam_paint": {"regions": [1]}}
        second = {"colour_paint": {"regions": [1]},
                  "fuzzy_skin_paint": {"regions": [1]}}
        accepted = set(anycubic_requested_plate_features([first, second]))
        self.assertEqual(accepted, {
            "colour_painting", "seam_painting", "fuzzy_painting",
            "two_model_painted_semantics"})
        matching_first = {**first,
                          "variable_layer_profile": {"bands": [{"z": 5, "height": .1}]}}
        matching_second = {**second,
                           "variable_layer_profile": {"bands": [{"z": 5, "height": .1}]}}
        self.assertEqual(set(anycubic_requested_plate_features([
            matching_first, matching_second])), {
                "colour_painting", "seam_painting", "fuzzy_painting",
                "variable_layers", "two_model_painted_shared_layers"})
        different = [matching_first, {**matching_second,
                     "variable_layer_profile": {"bands": [{"z": 5, "height": .3}]}}]
        self.assertEqual(set(anycubic_requested_plate_features(different)), {
            "colour_painting", "seam_painting", "fuzzy_painting",
            "variable_layers", "two_model_painted_independent_layers"})
        for objects in (
            [second, first],
            [first, {**second, "support_paint": {"regions": [1]}}],
            [first, {**second, "variable_layer_profile": {"bands": [1]}}],
            [{**first, "process_overrides": {"sparse_infill_density": "55"}}, second],
            [first, {**second, "modifier_volumes": [{"kind": "negative"}]}],
        ):
            required = set(anycubic_requested_plate_features(objects))
            self.assertIn("combined_features", required)
            self.assertNotIn("two_model_painted_semantics", required)

    def test_legacy_version_requires_exact_active_runtime(self):
        self.assertFalse(anycubic_native_3mf_qualified("2.0.0.7", status={}))
        self.assertFalse(anycubic_native_3mf_qualified("../../tmp", status={}))

    def test_newer_version_needs_exact_active_sha_and_source_required_features(self):
        self.assertTrue(anycubic_native_3mf_qualified("2.0.0.8", status=status()))
        bad = status()
        bad["compatibility"]["anycubicslicernext"]["2.0.0.8"]["features"][
            "combined_features"] = "not_tested"
        self.assertTrue(anycubic_native_3mf_qualified("2.0.0.8", status=bad))
        self.assertFalse(anycubic_native_3mf_qualified(
            "2.0.0.8", status=bad, required_features=("combined_features",)))
        bad = status()
        bad["installed_versions"]["anycubicslicernext"][0]["active"] = False
        self.assertFalse(anycubic_native_3mf_qualified("2.0.0.8", status=bad))
        bad = status()
        bad["compatibility"]["anycubicslicernext"]["2.0.0.8"][
            "binary_sha256"] = "b" * 64
        self.assertFalse(anycubic_native_3mf_qualified("2.0.0.8", status=bad))
        bad = status()
        bad["installed_versions"]["anycubicslicernext"][0]["version"] = "2.0.0.9"
        self.assertFalse(anycubic_native_3mf_qualified("2.0.0.8", status=bad))

    def test_prime_tower_needs_independent_a_b_proof(self):
        self.assertFalse(anycubic_native_prime_tower_qualified("2.0.0.7", status={}))
        approved = status()
        self.assertFalse(anycubic_native_prime_tower_qualified(
            "2.0.0.8", status=approved))
        approved["compatibility"]["anycubicslicernext"]["2.0.0.8"]["features"][
            "prime_tower_position"] = "passed"
        self.assertTrue(anycubic_native_prime_tower_qualified(
            "2.0.0.8", status=approved))
        approved["compatibility"]["anycubicslicernext"]["2.0.0.8"]["features"][
            "combined_features"] = "not_tested"
        self.assertTrue(anycubic_native_prime_tower_qualified(
            "2.0.0.8", status=approved))
        self.assertFalse(anycubic_native_3mf_qualified(
            "2.0.0.8", status=approved,
            required_features=("negative_volumes",)))
        self.assertFalse(anycubic_native_3mf_qualified(
            "2.0.0.8", status=approved,
            required_features=("nonexistent_feature",)))

    def test_newer_version_preflight_is_limited_to_actual_requested_features(self):
        examples = (
            ([{}], ()),
            ([{"colour_paint": {"regions": [{"slot": 1}]}}], ("colour_painting",)),
            ([{"seam_paint": {"faces": [1]}}], ("seam_painting",)),
            ([{"support_paint": {"regions": [1]}}], ("support_painting",)),
            ([{"fuzzy_skin_paint": {"regions": [1]}}], ("fuzzy_painting",)),
            ([{"variable_layer_profile": {"bands": [1]}}], ("variable_layers",)),
            ([{"modifier_volumes": [{"kind": "modifier"}]}], ("positive_modifiers",)),
            ([{"modifier_volumes": [{"kind": "negative"}]}], ("negative_volumes",)),
            ([{"colour_paint": {"regions": [1]}, "seam_paint": {"regions": [1]}}],
             ("colour_painting", "seam_painting", "semantic_paint_combinations")),
            ([{"colour_paint": {"regions": [1]}, "seam_paint": {"regions": [1]},
               "variable_layer_profile": {"bands": [1]}}],
             ("colour_painting", "seam_painting",
              "semantic_paint_combinations", "variable_layers")),
            ([{"colour_paint": {"regions": [1]}, "seam_paint": {"regions": [1]}},
              {"colour_paint": {"regions": [1]}}],
             ("colour_painting", "combined_features", "seam_painting")),
            ([{"colour_paint": {"regions": [1]},
               "modifier_volumes": [{"kind": "negative"}]}],
             ("colour_painting", "negative_volumes", "painted_negative_region")),
            ([{"colour_paint": {"regions": [1]},
               "modifier_volumes": [{"kind": "modifier"}]}],
             ("colour_painting", "painted_positive_region", "positive_modifiers")),
            ([{"colour_paint": {"regions": [1]}, "seam_paint": {"regions": [1]},
               "modifier_volumes": [{"kind": "negative"}]}],
             ("colour_painting", "combined_features", "negative_volumes", "seam_painting")),
        )
        for plate, requested in examples:
            with self.subTest(requested=requested):
                self.assertEqual(anycubic_requested_plate_features(plate), requested)
                if requested:
                    self.assertFalse(anycubic_native_3mf_qualified(
                        "2.0.0.8", status=status(), required_features=requested))
                    receipt = status()
                    for feature in requested:
                        receipt["compatibility"]["anycubicslicernext"]["2.0.0.8"][
                            "features"][feature] = "passed"
                    self.assertTrue(anycubic_native_3mf_qualified(
                        "2.0.0.8", status=receipt, required_features=requested))
        for invalid in (None, {}, [None], [{"modifier_volumes": [None]}]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                anycubic_requested_plate_features(invalid)

    def test_installer_unreachable_fails_closed(self):
        from core.slicer_engine_installer_client import EngineInstallerUnavailable
        with patch("core.slicer_native_version_qualification.installer_request",
                   side_effect=EngineInstallerUnavailable("offline")):
            self.assertFalse(anycubic_native_3mf_qualified("2.0.0.8"))


    def test_expanded_material_receipt_has_no_legacy_bypass(self):
        from core.slicer_native_version_qualification import anycubic_expanded_materials_qualified
        for version in ("2.0.0.7", "2.0.0.8"):
            receipt = status(version)
            self.assertFalse(anycubic_expanded_materials_qualified(version, status=receipt))
            receipt["compatibility"]["anycubicslicernext"][version]["features"][
                "expanded_material_gcode"] = "passed"
            self.assertTrue(anycubic_expanded_materials_qualified(version, status=receipt))
            receipt["installed_versions"]["anycubicslicernext"][0]["binary_sha256"] = "b" * 64
            self.assertFalse(anycubic_expanded_materials_qualified(version, status=receipt))


    def test_independent_support_receipt_is_not_inferred_from_painting(self):
        from core.slicer_native_version_qualification import anycubic_independent_support_qualified
        receipt = status("2.0.0.7")
        features = receipt["compatibility"]["anycubicslicernext"]["2.0.0.7"]["features"]
        features["support_painting"] = "passed"
        self.assertFalse(anycubic_independent_support_qualified("2.0.0.7", status=receipt))
        features["independent_support_models"] = "passed"
        self.assertTrue(anycubic_independent_support_qualified("2.0.0.7", status=receipt))
        receipt["installed_versions"]["anycubicslicernext"][0]["active"] = False
        self.assertFalse(anycubic_independent_support_qualified("2.0.0.7", status=receipt))

    def test_future_independent_support_requires_same_exact_binary_evidence(self):
        from core.slicer_native_version_qualification import anycubic_independent_support_qualified
        receipt = status("2.0.0.8")
        self.assertFalse(anycubic_independent_support_qualified("2.0.0.8", status=receipt))
        receipt["compatibility"]["anycubicslicernext"]["2.0.0.8"]["features"]["independent_support_models"] = "passed"
        self.assertTrue(anycubic_independent_support_qualified("2.0.0.8", status=receipt))

    def test_full_material_gate_is_not_inferred_from_eight_tool_receipt(self):
        from core.slicer_native_version_qualification import anycubic_full_materials_qualified
        for version in ("2.0.0.7", "2.0.0.8"):
            receipt = status(version)
            features = receipt["compatibility"]["anycubicslicernext"][version]["features"]
            features["expanded_material_gcode"] = "passed"
            self.assertFalse(anycubic_full_materials_qualified(version, status=receipt))
            features["full_material_gcode"] = "passed"
            self.assertTrue(anycubic_full_materials_qualified(version, status=receipt))
            features["expanded_material_gcode"] = "failed"
            self.assertFalse(anycubic_full_materials_qualified(version, status=receipt))

    def test_tower_flush_requires_its_own_exact_receipt_even_on_legacy_version(self):
        from core.slicer_native_version_qualification import anycubic_tower_flush_qualified
        for version in ("2.0.0.7", "2.0.0.8"):
            receipt = status(version)
            features = receipt["compatibility"]["anycubicslicernext"][version]["features"]
            features["flush_volume_effect"] = "passed"
            self.assertFalse(anycubic_tower_flush_qualified(version, status=receipt))
            features["tower_flush_volume_effect"] = "passed"
            self.assertTrue(anycubic_tower_flush_qualified(version, status=receipt))
            receipt["installed_versions"]["anycubicslicernext"][0]["binary_sha256"] = "b"*64
            self.assertFalse(anycubic_tower_flush_qualified(version, status=receipt))
