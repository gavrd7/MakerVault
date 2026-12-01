"""Native Elegoo seam proof must observe first positive-E wall START.

The shared U1 midpoint audit is unchanged. A long first deposited segment
can be entirely valid even if its midpoint lies away from the requested
vertical face; the seam is where its first extrusion begins, not at midpoint.
"""
from django.test import SimpleTestCase

from core.slicer_material_gcode_audit import MaterialGcodeAuditError
from core.slicer_snapmaker_seam_audit import audit_snapmaker_seam
from scripts.build_snapmaker_semantic_fixture import make


class NativeElegooTrueSeamStartTests(SimpleTestCase):
    def test_first_wall_start_preserves_real_back_seam_on_long_outer_segment(self):
        _project, source = make(
            "seam", preserve_native_placement=True, full_facet=True,
            seam_face="back", return_source=True)
        lines = ["G90", "M83", ";TYPE:Outer wall"]
        for index in range(82):
            z = 1.20 + index * 0.20
            lines.append(f"G0 X110.000 Y119.800 Z{z:.3f}")
            lines.append("G1 X110.000 Y113.000 E0.050")
        gcode = ("\n".join(lines) + "\n").encode("ascii")
        with self.assertRaises(MaterialGcodeAuditError):
            audit_snapmaker_seam(
                gcode, source, bed_width=220, bed_depth=220)
        result = audit_snapmaker_seam(
            gcode, source, bed_width=220, bed_depth=220,
            first_extrusion_start=True)
        self.assertEqual(result["native_seam"], "back")
        self.assertGreaterEqual(result["back_external_wall_starts"], 80)

    def test_start_mode_still_rejects_genuine_wrong_face(self):
        _project, source = make(
            "seam", preserve_native_placement=True, full_facet=True,
            seam_face="back", return_source=True)
        lines = ["G90", "M83", ";TYPE:Outer wall"]
        for index in range(82):
            z = 1.20 + index * 0.20
            lines.append(f"G0 X119.800 Y110.000 Z{z:.3f}")
            lines.append("G1 X113.000 Y110.000 E0.050")
        gcode = ("\n".join(lines) + "\n").encode("ascii")
        with self.assertRaises(MaterialGcodeAuditError):
            audit_snapmaker_seam(
                gcode, source, bed_width=220, bed_depth=220,
                first_extrusion_start=True)

    def test_research_diagnostics_never_change_production_rejection(self):
        _project, source = make(
            "seam", preserve_native_placement=True, full_facet=True,
            seam_face="back", return_source=True)
        lines = ["G90", "M83", ";TYPE:Outer wall"]
        for index in range(82):
            z = 1.20 + index * 0.20
            lines.append(f"G0 X119.800 Y110.000 Z{z:.3f}")
            lines.append("G1 X113.000 Y110.000 E0.050")
        gcode = ("\n".join(lines) + "\n").encode("ascii")
        metrics = audit_snapmaker_seam(
            gcode, source, bed_width=220, bed_depth=220,
            first_extrusion_start=True, research_diagnostics=True)
        self.assertFalse(metrics["native_seam_qualified"])
        self.assertEqual(metrics["sampled_layers"], 82)
        self.assertLess(metrics["within_one_mm"], 10)
        self.assertEqual(metrics["within_five_mm"], 0)
        with self.assertRaises(MaterialGcodeAuditError):
            audit_snapmaker_seam(
                gcode, source, bed_width=220, bed_depth=220,
                first_extrusion_start=True)
