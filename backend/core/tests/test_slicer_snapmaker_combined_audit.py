"""Real native U1 dual-semantic proof must require both separate effects."""
from unittest import TestCase
import math
import re

from scripts.build_snapmaker_semantic_fixture import make
from core.slicer_snapmaker_combined_audit import audit_snapmaker_support_fuzzy
from core.slicer_material_gcode_audit import MaterialGcodeAuditError


class NativeU1CombinedSemanticTests(TestCase):
    def setUp(self):
        _project, self.source=make("support-fuzzy",
                                   preserve_native_placement=True,
                                   return_source=True)

    def gcode(self, support=True, fuzzy=True):
        lines=["G90","M82","G92 E0"]
        total=0.
        if support:
            lines.extend([";FEATURE: Support","G0 X120 Y110 Z10"])
            for n in range(45):
                total+=.11
                lines.append(f"G1 X{120+(n+1)*.15:.3f} Y110 Z10 E{total:.4f}")
        if fuzzy:
            lines.extend([";FEATURE: Outer wall","G0 X94 Y102 Z17"])
            for n in range(120):
                total+=.08
                lines.append(f"G1 X{94+(n+1)*.10:.3f} Y102 Z17 E{total:.4f}")
        return ("\n".join(lines)+"\n").encode()

    def test_each_native_effect_must_deposit_on_its_painted_source_face(self):
        report=audit_snapmaker_support_fuzzy(
            self.gcode(),self.source,bed_width=220,bed_depth=220)
        self.assertGreater(report["localized_support_positive_e_moves"],20)
        self.assertGreater(report["localized_fuzzy_short_outer_e_moves"],80)
        self.assertFalse(report["printer_submission_verified"])

    def test_support_only_or_fuzzy_only_never_passes_combined_audit(self):
        for missing in ("support","fuzzy"):
            with self.subTest(missing=missing):
                with self.assertRaisesRegex(MaterialGcodeAuditError,"BOTH"):
                    audit_snapmaker_support_fuzzy(
                        self.gcode(support=missing!="support",
                                   fuzzy=missing!="fuzzy"),
                        self.source,bed_width=220,bed_depth=220)

    def test_bed_rotated_source_uses_rotated_deposition_not_original_coordinates(self):
        item,stl=self.source
        rotated=({**item,"rotation_deg":90},stl)
        cx, cy = 110+item.get("x_mm",0), 110+item.get("y_mm",0)
        def transform(match):
            x,y=map(float,match.groups())
            return f"X{cx-(y-cy):.4f} Y{cy+(x-cx):.4f}"
        raw=re.sub(r"X([0-9.]+) Y([0-9.]+)",transform,self.gcode().decode()).encode()
        report=audit_snapmaker_support_fuzzy(raw,rotated,bed_width=220,bed_depth=220)
        self.assertGreater(report["localized_support_positive_e_moves"],20)
        self.assertGreater(report["localized_fuzzy_short_outer_e_moves"],80)
        with self.assertRaisesRegex(MaterialGcodeAuditError,"BOTH"):
            audit_snapmaker_support_fuzzy(self.gcode(),rotated,bed_width=220,bed_depth=220)

    def test_semantic_masks_not_entire_source_boxes_define_independent_evidence(self):
        from core.slicer_snapmaker_semantic_exclusivity import validate_separate_semantic_targets
        first, mesh = make("seam", full_facet=True, preserve_native_placement=True,
                           seam_face="front", return_source=True)[1]
        opposite, _ = make("seam", full_facet=True, preserve_native_placement=True,
                           seam_face="back", return_source=True)[1]
        # These actual 20 mm source AABBs overlap by 15 mm in X.
        shifted = {**opposite, "x_mm":first.get("x_mm",0)+5}
        self.assertTrue(validate_separate_semantic_targets(
            [(first,mesh),(shifted,mesh)],bed_width=220,bed_depth=220))
        overlapping = {**first,"x_mm":first.get("x_mm",0)+5}
        with self.assertRaisesRegex(ValueError,"masks overlap"):
            validate_separate_semantic_targets(
                [(first,mesh),(overlapping,mesh)],bed_width=220,bed_depth=220)

    def test_nonextruding_role_comments_do_not_prove_combined_native_effect(self):
        raw=self.gcode().replace(b"G1 X",b"G0 X")
        with self.assertRaisesRegex(MaterialGcodeAuditError,"BOTH"):
            audit_snapmaker_support_fuzzy(
                raw,self.source,bed_width=220,bed_depth=220)
