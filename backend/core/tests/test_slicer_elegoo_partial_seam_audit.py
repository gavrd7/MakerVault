"""Source-local bounded seam-region audit on true positive-E perimeter starts.

A partial-height user-painted patch is not required to control the seam on
UNPAINTED layers. The region audit must check only layers intersecting the
original painted facets, against native printer-calibrated nozzle XY.
Research diagnostics never relax production's fail-closed check.
"""
from django.test import SimpleTestCase

from scripts.probe_elegoo_seam_partial_native import native_partial_face_project
from core.slicer_snapmaker_seam_audit import audit_snapmaker_seam
from core.slicer_material_gcode_audit import MaterialGcodeAuditError


class ElegooPartialHeightSeamAuditTests(SimpleTestCase):
    def setUp(self):
        _baseline, _project, self.source = native_partial_face_project("left")

    @staticmethod
    def gcode(x):
        commands=["G90","M83",";TYPE:Outer wall"]
        for layer in range(82):
            z=1.20+layer*.2
            commands.append(f"G0 X{x:.3f} Y98.710 Z{z:.3f}")
            commands.append(f"G1 X{120.0-x+100.0:.3f} Y98.710 E0.04")
        return ("\n".join(commands)+"\n").encode("ascii")

    def test_only_painted_height_range_is_used_to_certify_localization(self):
        result = audit_snapmaker_seam(
            self.gcode(100.21), self.source, bed_width=220, bed_depth=220,
            nozzle_xy_offset=(0.0,1.5),first_extrusion_start=True,
            force_region_audit=True)
        self.assertEqual(result["native_seam"], "regions")
        self.assertGreaterEqual(result["enforcer_layers"], 25)
        self.assertLess(result["enforcer_layers"], result["sampled_layers"])
        self.assertEqual(result["enforcer_matches"], result["enforcer_layers"])

    def test_outside_patch_never_qualifies_even_in_research_mode(self):
        bad=self.gcode(119.79)
        diagnosis=audit_snapmaker_seam(
            bad, self.source, bed_width=220, bed_depth=220,
            nozzle_xy_offset=(0.0,1.5),first_extrusion_start=True,
            force_region_audit=True,research_diagnostics=True)
        self.assertFalse(diagnosis["native_seam_qualified"])
        self.assertGreater(diagnosis["enforcer_layers"], 25)
        self.assertEqual(diagnosis["enforcer_matches"], 0)
        with self.assertRaises(MaterialGcodeAuditError):
            audit_snapmaker_seam(
                bad, self.source, bed_width=220, bed_depth=220,
                nozzle_xy_offset=(0.0,1.5),first_extrusion_start=True,
                force_region_audit=True)
