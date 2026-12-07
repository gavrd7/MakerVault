"""Native Cura control mapping must remain advisory until verified."""
from django.test import SimpleTestCase

from core.slicer_cura_controls import CURA_CONTROL_CANDIDATES, describe_cura_control


class CuraControlTests(SimpleTestCase):
    def test_basic_settings_remain_candidates(self):
        result = describe_cura_control("infill", ["infill_sparse_density", "infill_pattern"])
        self.assertEqual(result["status"], "candidate")
        self.assertTrue(result["present"])

    def test_missing_key_not_reported_present(self):
        result = describe_cura_control("adaptive_layers", ["adaptive_layer_height_enabled"])
        self.assertFalse(result["present"])

    def test_paint_requires_native_transport_evidence(self):
        for tool in ("colour_paint", "seam_paint", "support_paint", "fuzzy_skin_paint"):
            with self.subTest(tool=tool):
                result = describe_cura_control(tool)
                self.assertEqual(result["status"], "candidate")
                self.assertFalse(result["present"])
                self.assertNotEqual(result["transport"], "setting")

    def test_every_candidate_has_no_verified_status(self):
        for key in CURA_CONTROL_CANDIDATES:
            self.assertNotEqual(describe_cura_control(key)["status"], "verified")

    def test_unknown_tool_explicitly_unmapped(self):
        self.assertEqual(describe_cura_control("unsupported_tool")["status"], "unmapped")
