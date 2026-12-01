"""Native seam-mode process mapping remains source-verified and isolated.

Upstream Elegoo offers aligned and random, but the official CC2 native
back/right face A/B qualified random while aligned failed source-local
back-face acceptance. MakerVault's production path therefore uses random;
aligned remains available only for explicit offline research.
"""
from django.test import SimpleTestCase

from core.slicer_snapmaker_semantic_process import apply_semantic_modes


class NativeElegooSemanticModeTests(SimpleTestCase):
    def test_elegoo_production_uses_native_verified_random(self):
        process = {"seam_position": "back", "wall_loops": "3"}
        apply_semantic_modes(process, [{}], {"seam_paint"})
        self.assertEqual(process["seam_position"], "random")
        self.assertEqual(process["wall_loops"], "3")

    def test_aligned_is_research_only_explicit_override(self):
        process = {"seam_position": "back"}
        apply_semantic_modes(process, [{}], {"seam_paint"},
                             seam_preference="aligned")
        self.assertEqual(process["seam_position"], "aligned")

    def test_existing_snapmaker_default_is_unchanged(self):
        process = {}
        apply_semantic_modes(process, [{}], {"seam_paint"})
        self.assertEqual(process["seam_position"], "random")

    def test_invalid_native_mode_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "seam preference"):
            apply_semantic_modes({}, [{}], {"seam_paint"},
                                 seam_preference="arbitrary")
