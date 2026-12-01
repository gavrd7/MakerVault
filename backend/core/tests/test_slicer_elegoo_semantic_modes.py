"""Native seam-mode mapping mirrors upstream Elegoo priority without regressing U1.

Elegoo's SeamPlacer prioritises central enforcers under aligned mode.
This verifies only the process mapping; left-face native deposition remains
subject to independent official-binary testing.
"""
from django.test import SimpleTestCase

from core.slicer_snapmaker_semantic_process import apply_semantic_modes


class NativeElegooSemanticModeTests(SimpleTestCase):
    def test_elegoo_seam_preserves_native_aligned_priority(self):
        process = {"seam_position": "back", "wall_loops": "3"}
        apply_semantic_modes(process, [{}], {"seam_paint"},
                             seam_preference="aligned")
        self.assertEqual(process["seam_position"], "aligned")
        self.assertEqual(process["wall_loops"], "3")

    def test_existing_snapmaker_default_is_unchanged(self):
        process = {}
        apply_semantic_modes(process, [{}], {"seam_paint"})
        self.assertEqual(process["seam_position"], "random")

    def test_invalid_native_mode_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "seam preference"):
            apply_semantic_modes({}, [{}], {"seam_paint"},
                                 seam_preference="arbitrary")
