"""Exact-version Elegoo capabilities must follow official native evidence."""
from django.test import SimpleTestCase

from core.slicer_capabilities import native_capabilities


class OfficialElegooCapabilityEvidenceTests(SimpleTestCase):
    def test_isolated_support_masks_are_verified_only_on_accepted_binary(self):
        accepted = native_capabilities("elegooslicer", "1.5.3.5")
        self.assertEqual(accepted["support_paint"]["status"], "verified")
        self.assertIn("1,703", accepted["support_paint"]["reason"])
        self.assertIn("Mixed enforcer", accepted["support_paint"]["reason"])
        for version in ("1.5.3.4", "1.5.3.6", "", "1.5.3.5-modified"):
            with self.subTest(version=version):
                result = native_capabilities("elegooslicer", version)
                self.assertNotEqual(result["support_paint"]["status"], "verified")

    def test_unknown_advanced_native_effects_are_not_claimed_verified(self):
        accepted = native_capabilities("elegooslicer", "1.5.3.5")
        self.assertEqual(accepted["colour_paint"]["status"], "test_only")
        self.assertEqual(accepted["seam_paint"]["status"], "test_only")
        self.assertEqual(accepted["fuzzy_skin_paint"]["status"], "test_only")
        self.assertIn("3,854", accepted["fuzzy_skin_paint"]["reason"])
        self.assertIn("nozzle/model", accepted["fuzzy_skin_paint"]["reason"])
        self.assertEqual(accepted["variable_layer_profile"]["status"], "verified")
