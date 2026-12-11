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

    def test_cura_514_native_mesh_modifier_protocols(self):
        for control, native_key in (
            ("support_blocker", "anti_overhang_mesh"),
            ("infill_modifier", "infill_mesh"),
            ("negative_volume", "cutting_mesh"),
        ):
            with self.subTest(control=control):
                candidate = describe_cura_control(control, [native_key])
                self.assertEqual(candidate["status"], "candidate")
                self.assertTrue(candidate["present"])
                self.assertEqual(candidate["transport"], "arcus_nonprinting_mesh")

    def test_cura_514_uv_paint_uses_arcus_not_plain_cli_settings(self):
        for control, mode in (
            ("colour_paint", "extruder"),
            ("support_paint", "support"),
            ("seam_paint", "seam"),
        ):
            with self.subTest(control=control):
                candidate = describe_cura_control(control)
                self.assertEqual(candidate["status"], "candidate")
                self.assertEqual(candidate["transport"], "arcus_uv_texture_" + mode)
                self.assertFalse(candidate["present"])


class CuraOfficial514ProcessMappings(SimpleTestCase):
    def test_global_prime_tower_matches_native_cura_514_definition(self):
        self.assertEqual(describe_cura_control(
            "prime_tower", ["prime_tower_enable"],
        )["transport"], "setting")
        self.assertEqual(describe_cura_control(
            "prime_tower_position",
            ["prime_tower_position_x", "prime_tower_position_y"],
        )["present"], True)
        self.assertFalse(describe_cura_control(
            "prime_tower_position", ["prime_tower_position_x"],
        )["present"])
