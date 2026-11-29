"""Front seam U1 G-code evidence must follow source region, not metadata."""
from unittest import TestCase
from unittest.mock import patch

from core.slicer_snapmaker_seam_audit import audit_snapmaker_front_seam
from core.slicer_material_gcode_audit import MaterialGcodeAuditError
from scripts.build_snapmaker_semantic_fixture import make
from core.slicer_prusa_seam_audit import prusa_qualified_seam_direction
from slicer_worker.three_mf_validation import validate_worker_3mf


class SnapmakerU1FrontSeamAuditTests(TestCase):
    def _toolpath(self, front=True):
        lines=["G90", "M82", "G92 E0"]
        amount=0.
        for i in range(48):
            z=2.4+i*.2
            y=100.2 if front or i%5 else 119.8
            if not front:
                y=119.8 if i<30 else 100.2
            lines.extend([
                f"G0 X104 Y{y} Z{z:.3f}",
                "; FEATURE: Outer wall",
                f"G1 X105 Y{y} E{amount+.1:.5f}",
            ])
            amount+=.1
        return ("\n".join(lines)+"\n").encode()

    def test_full_source_front_mask_is_valid_for_native_seam_mapping(self):
        fixture=make("seam",preserve_native_placement=True,full_facet=True)
        self.assertTrue(validate_worker_3mf(fixture))

    @patch("core.slicer_snapmaker_seam_audit._bounds",
           return_value=(100,120,100,120,0,20))
    @patch("core.slicer_snapmaker_seam_audit.prusa_qualified_seam_direction",
           return_value=({"regions":[{"slot":0}]},"front"))
    def test_actual_first_outer_wall_deposition_required_at_front(
            self, _paint, _bounds):
        source=({"seam_paint":{}} ,b"source")
        result=audit_snapmaker_front_seam(
            self._toolpath(front=True),source,bed_width=220,bed_depth=220)
        self.assertEqual(result["front_external_wall_starts"],48)
        self.assertFalse(result["printer_submission_verified"])
        with self.assertRaisesRegex(MaterialGcodeAuditError,"front seam"):
            audit_snapmaker_front_seam(
                self._toolpath(front=False),source,bed_width=220,bed_depth=220)

    @patch("core.slicer_snapmaker_seam_audit._bounds",
           return_value=(100,120,100,120,0,20))
    @patch("core.slicer_snapmaker_seam_audit.prusa_qualified_seam_direction",
           return_value=({"regions":[{"slot":0}]},"back"))
    def test_back_wall_rejected_even_if_extrusion_happens_at_front(
            self, _paint, _bounds):
        with self.assertRaisesRegex(MaterialGcodeAuditError,"front wall"):
            audit_snapmaker_front_seam(self._toolpath(),({},b"source"),
                                       bed_width=220,bed_depth=220)

    @patch("core.slicer_snapmaker_seam_audit._bounds",
           return_value=(100,120,100,120,0,20))
    @patch("core.slicer_snapmaker_seam_audit.prusa_qualified_seam_direction",
           return_value=({"regions":[{"slot":0}]},"front"))
    def test_comment_only_and_no_positive_e_cannot_prove_seam(
            self, _paint, _bounds):
        raw=self._toolpath().replace(b"G1 X105",b"G0 X105")
        with self.assertRaisesRegex(MaterialGcodeAuditError,"front seam"):
            audit_snapmaker_front_seam(raw,({},b"source"),
                                       bed_width=220,bed_depth=220)
