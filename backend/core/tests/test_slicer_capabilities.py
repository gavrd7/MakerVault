"""Conservative engine capability contracts; upstream similarity is not approval."""
from django.test import SimpleTestCase

from core.slicer_capabilities import (
    FEATURES, annotated_features, native_capabilities, native_compatibility_errors,
)


class SlicerCapabilityTests(SimpleTestCase):
    def test_orca_editor_does_not_claim_native_export(self):
        for version in ("2.4.2", "2.5.0"):
            result = native_capabilities("orcaslicer", version)
            self.assertEqual(set(result), set(FEATURES))
            self.assertTrue(all(item["status"] == "draft_only" for key, item in result.items()
                                if key not in ("variable_layer_profile", "support_paint", "seam_paint", "fuzzy_skin_paint")))
            self.assertEqual(result["support_paint"]["status"],
                             "test_only" if version == "2.5.0" else "draft_only")
            self.assertEqual(result["seam_paint"]["status"],
                             "test_only" if version == "2.5.0" else "draft_only")
            self.assertEqual(result["fuzzy_skin_paint"]["status"],
                             "test_only" if version == "2.5.0" else "draft_only")
            self.assertEqual(result["variable_layer_profile"]["status"],
                             "test_only" if version == "2.5.0" else "draft_only")

    def test_alternate_releases_do_not_inherit_verified_evidence(self):
        for engine, version in (("orcaslicer", "2.5.3"), ("crealityprint", "8.0"),
                                ("prusaslicer", "2.9.8"), ("snapmakerorca", "2.4.2"),
                                ("elegooslicer", "1.5.3.6")):
            caps = native_capabilities(engine, version)
            self.assertTrue(any(item["status"] == "test_only" for item in caps.values()))
            self.assertFalse(any(item["status"] == "verified" for item in caps.values()))
        self.assertTrue(all(item["status"] == "draft_only"
                            for item in native_capabilities("cura", "5.14.0").values()))
        self.assertTrue(all("printer submission remain disabled" in item["reason"]
                            for item in native_capabilities("cura", "5.14.0").values()))

    def test_pinned_prusa_verified_features_and_restricted_offline_painting(self):
        caps = native_capabilities("prusaslicer", "2.9.7")
        self.assertEqual(caps["variable_layer_profile"]["status"], "verified")
        self.assertEqual(caps["colour_paint"]["status"], "test_only")
        self.assertEqual(caps["seam_paint"]["status"], "test_only")
        self.assertIn("T1–T4", caps["colour_paint"]["reason"])
        self.assertIn("front, back, left or right", caps["seam_paint"]["reason"])
        self.assertIn("offline", caps["seam_paint"]["reason"])
        self.assertIn("offline", caps["colour_paint"]["reason"])
        self.assertTrue(all(caps[name]["status"] == "verified" for name in (
            "support_paint", "fuzzy_skin_paint")))
        self.assertEqual(native_capabilities("prusaslicer", "2.9.6")["variable_layer_profile"]["status"],
                         "test_only")

    def test_anycubic_exact_version_without_installed_receipt_is_unverified(self):
        for version in ("2.0.0.7", "2.0.0.8"):
            caps = native_capabilities("anycubicslicernext", version)
            self.assertEqual(set(caps), set(FEATURES))
            self.assertTrue(all(row["status"] == "unverified"
                                for row in caps.values()))
        # A caller flag without exact native feature receipts changes nothing.
        caps = native_capabilities("anycubicslicernext", "2.0.0.7",
                                   reviewed_anycubic_native=True)
        self.assertTrue(all(row["status"] == "unverified"
                            for row in caps.values()))

    def test_reviewed_207_capabilities_require_individual_native_effects(self):
        exact = {"single_material_gcode": "passed", "multi_material_gcode": "passed",
                 "colour_painting": "passed", "support_painting": "passed",
                 "seam_painting": "passed", "fuzzy_painting": "passed",
                 "variable_layers": "passed"}
        caps = native_capabilities("anycubicslicernext", "2.0.0.7",
                                   reviewed_anycubic_native=True,
                                   reviewed_anycubic_features=exact)
        self.assertTrue(all(row["status"] == "test_only"
                            for row in caps.values()))
        self.assertIn("physical ACE", caps["colour_paint"]["reason"])
        not_yet = {**exact, "support_painting": "failed"}
        caps = native_capabilities("anycubicslicernext", "2.0.0.7",
                                   reviewed_anycubic_native=True,
                                   reviewed_anycubic_features=not_yet)
        self.assertEqual(caps["support_paint"]["status"], "unverified")
        self.assertEqual(caps["colour_paint"]["status"], "test_only")
        unqualified_baseline = {**exact, "multi_material_gcode": "not_tested"}
        caps = native_capabilities("anycubicslicernext", "2.0.0.7",
                                   reviewed_anycubic_native=True,
                                   reviewed_anycubic_features=unqualified_baseline)
        self.assertTrue(all(row["status"] == "unverified"
                            for row in caps.values()))

    def test_promoted_anycubic_version_gets_exact_offline_capabilities(self):
        reviewed = native_capabilities(
            "anycubicslicernext", "2.0.0.8",
            reviewed_anycubic_native=True,
            reviewed_anycubic_features={
                "single_material_gcode": "passed",
                "multi_material_gcode": "passed",
                "colour_painting": "passed", "seam_painting": "passed",
                "support_painting": "failed", "fuzzy_painting": "not_tested",
                "variable_layers": "passed",
            })
        self.assertEqual(
            {name for name, item in reviewed.items() if item["status"] == "test_only"},
            {"colour_paint", "seam_paint", "variable_layer_profile"})
        self.assertEqual(reviewed["support_paint"]["status"], "unverified")
        self.assertEqual(reviewed["fuzzy_skin_paint"]["status"], "unverified")
        # Basic native 3MF qualification does not approve any painting by itself.
        self.assertTrue(all(item["status"] == "unverified" for item in
                            native_capabilities("anycubicslicernext", "2.0.0.8",
                                                reviewed_anycubic_native=True).values()))
        self.assertTrue(all(row["status"] == "unverified"
                            for row in native_capabilities(
                                "anycubicslicernext", "2.0.0.8").values()))

    def test_engine_api_advertises_only_active_reviewed_new_version(self):
        from unittest.mock import patch
        from django.test import RequestFactory
        from core.slicer_api import engines
        import json
        request = RequestFactory().get("/api/printing/slicer/engines/")
        request.user = type("User", (), {
            "is_authenticated": True, "is_superuser": False, "has_perm": lambda self, perm: False})()
        with patch("core.slicer_api.verified_installation", return_value={
                "anycubicslicernext": {
                    "version": "2.0.0.8", "binary_sha256": "a" * 64}}), patch(
                "core.slicer_engine_installer_client.installer_request",
                return_value={
                    "installed_versions": {"anycubicslicernext": [{
                        "version": "2.0.0.8", "active": True,
                        "binary_sha256": "a" * 64}]},
                    "compatibility": {"anycubicslicernext": {"2.0.0.8": {
                        "engine": "anycubicslicernext", "version": "2.0.0.8",
                        "binary_sha256": "a" * 64, "cli_startup": "passed",
                        "features": {key: "passed" for key in (
                            "single_material_gcode", "multi_material_gcode",
                            "colour_painting", "seam_painting", "support_painting",
                            "fuzzy_painting", "variable_layers", "positive_modifiers",
                            "negative_volumes", "combined_features")},
                    }}}}):
            response = engines(request)
        self.assertEqual(response.status_code, 200)
        row = next(row for row in json.loads(response.content)["engines"]
                   if row["key"] == "anycubicslicernext")
        self.assertTrue(row["native_3mf_reviewed"])
        self.assertEqual(
            row["feature_capabilities"]["2.0.0.8"]["support_paint"]["status"],
            "test_only")
        self.assertEqual(
            row["feature_capabilities"]["2.0.0.8"]["fuzzy_skin_paint"]["status"],
            "test_only")
        self.assertEqual(
            row["feature_capabilities"]["default"]["support_paint"]["status"],
            "unverified")

    def test_new_anycubic_editor_capabilities_follow_exact_individual_receipt(self):
        from unittest.mock import patch
        from django.test import RequestFactory
        from core.slicer_api import engines
        import json
        request = RequestFactory().get("/api/printing/slicer/engines/")
        request.user = type("User", (), {
            "is_authenticated": True, "is_superuser": False, "has_perm": lambda self, perm: False})()
        status = {
            "installed_versions": {"anycubicslicernext": [{
                "version": "2.0.0.8", "binary_sha256": "a" * 64,
                "active": True}]},
            "compatibility": {"anycubicslicernext": {"2.0.0.8": {
                "engine": "anycubicslicernext",
                "version": "2.0.0.8",
                "binary_sha256": "a" * 64,
                "cli_startup": "passed",
                "features": {
                    "single_material_gcode": "passed",
                    "multi_material_gcode": "passed",
                    "colour_painting": "passed",
                    "seam_painting": "passed",
                    "support_painting": "failed",
                    "fuzzy_painting": "not_tested",
                    "variable_layers": "not_tested",
                    "negative_volumes": "failed",
                },
            }}},
        }
        with patch("core.slicer_api.verified_installation", return_value={
                "anycubicslicernext": {
                    "version": "2.0.0.8", "binary_sha256": "a" * 64}}), patch(
                "core.slicer_engine_installer_client.installer_request",
                return_value=status):
            response = engines(request)
        self.assertEqual(response.status_code, 200)
        engine = next(row for row in json.loads(response.content)["engines"]
                      if row["key"] == "anycubicslicernext")
        caps = engine["feature_capabilities"]["2.0.0.8"]
        self.assertEqual(caps["colour_paint"]["status"], "test_only")
        self.assertEqual(caps["seam_paint"]["status"], "test_only")
        for unsupported in ("support_paint", "fuzzy_skin_paint",
                            "variable_layer_profile"):
            self.assertEqual(caps[unsupported]["status"], "unverified")
        self.assertTrue(engine["native_3mf_reviewed"])

    def test_creality_colour_paint_experimental_only_on_native_73(self):
        caps = native_capabilities("crealityprint", "7.3.1")
        self.assertEqual(caps["colour_paint"]["status"], "test_only")
        for feature in ("support_paint", "seam_paint",
                        "fuzzy_skin_paint", "variable_layer_profile"):
            self.assertEqual(caps[feature]["status"], "test_only")
            self.assertIn("one", caps[feature]["reason"])
        self.assertEqual(
            native_capabilities("crealityprint", "8.0")["colour_paint"]["status"],
            "test_only",
        )

    def test_engine_api_advertises_installed_anycubic_offline_painting(self):
        from unittest.mock import patch
        from django.test import RequestFactory
        from core.slicer_api import engines
        import json
        request = RequestFactory().get("/api/printing/slicer/engines/")
        request.user = type("User",(),{"is_authenticated":True,"is_superuser":False,"has_perm":lambda self, perm: False})()
        with patch("core.slicer_api.verified_installation",return_value={
            "anycubicslicernext":{"version":"2.0.0.7","binary_sha256":"a"*64}
        }):
            response = engines(request)
        self.assertEqual(response.status_code,200)
        rows = json.loads(response.content)["engines"]
        anycubic = next(row for row in rows if row["key"]=="anycubicslicernext")
        caps = anycubic["feature_capabilities"]["2.0.0.7"]
        # Installation identity alone does not qualify native painting: an
        # active exact-binary feature receipt is required for each effect.
        for feature in ("colour_paint", "seam_paint", "support_paint",
                        "fuzzy_skin_paint", "variable_layer_profile"):
            self.assertEqual(caps[feature]["status"], "unverified")
            self.assertIn("active-binary evidence", caps[feature]["reason"])
        self.assertEqual(anycubic["installed_version"], "2.0.0.7")

    def test_engine_api_advertises_installed_creality_colour_paint(self):
        from unittest.mock import patch
        from django.test import RequestFactory
        from core.slicer_api import engines
        import json

        request = RequestFactory().get("/api/printing/slicer/engines/")
        request.user = type("User", (), {"is_authenticated": True, "is_superuser": False, "has_perm": lambda self, perm: False})()
        with patch("core.slicer_api.verified_installation", return_value={
            "crealityprint": {"version": "7.3.1.6378"}
        }):
            response = engines(request)
        self.assertEqual(response.status_code, 200)
        rows = json.loads(response.content)["engines"]
        creality = next(row for row in rows if row["key"] == "crealityprint")
        caps = creality["feature_capabilities"]
        self.assertEqual(caps["7.3.1.6378"]["colour_paint"]["status"], "test_only")
        self.assertEqual(caps["7.3.1"]["colour_paint"]["status"], "test_only")
        self.assertEqual(caps["default"]["colour_paint"]["status"], "unverified")
        self.assertEqual(caps["7.3.1.6378"]["support_paint"]["status"], "test_only")

    def test_detects_used_edits_without_falsely_flagging_empty_metadata(self):
        plates = [
            {"objects": [
                {"colour_paint": {"version": 2, "regions": []},
                 "support_paint": {"regions": [{"slot": 0}]},
                 "variable_layer_profile": {"bands": [{"from_mm": 0, "to_mm": 3}]}},
                {"seam_paint": {"regions": []},
                 "fuzzy_skin_paint": {"regions": [{"slot": 0}]}},
            ]},
            {"objects": [{"colour_paint": {"faces": {"2": 1}}}]},
        ]
        self.assertEqual(annotated_features(plates), [
            "colour_paint", "fuzzy_skin_paint", "support_paint", "variable_layer_profile"
        ])
        issues = native_compatibility_errors("cura", "5.0", plates)
        self.assertEqual(len(issues), 4)
        self.assertTrue(all(row["status"] == "draft_only" for row in issues))
