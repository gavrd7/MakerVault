"""Native CC2 seam blocker contract: original patch state 8 and real G-code.

Official unmodified 1.5.3.5 native acceptance independently verifies
left/right/front/back random-mode paint removes positive-E first wall starts
from the selected side. A tool selection, comment, or empty output is not
sufficient proof. This unit test preserves that exact production gate.
"""
import io
import zipfile
from defusedxml import ElementTree as ET
from django.test import SimpleTestCase

from scripts.build_snapmaker_semantic_fixture import make
from core.slicer_elegoo_seam_offset import elegoo_seam_tool_offset
from core.slicer_snapmaker_seam_audit import audit_snapmaker_seam, snapmaker_seam_direction
from core.slicer_material_gcode_audit import MaterialGcodeAuditError
from slicer_worker.three_mf_validation import validate_worker_3mf


class ElegooNativeSeamBlockerTests(SimpleTestCase):
    def test_every_face_keeps_original_native_blocker_triangles(self):
        ns = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
        for face in ("front", "back", "left", "right"):
            with self.subTest(face=face):
                project, source = make(
                    "seam", full_facet=True, preserve_native_placement=True,
                    seam_face=face, seam_blocker=True, return_source=True)
                self.assertTrue(validate_worker_3mf(project))
                paint, direction = snapmaker_seam_direction(source[0])
                self.assertEqual(direction, face)
                self.assertEqual([row["slot"] for row in paint["regions"]], [1])
                with zipfile.ZipFile(io.BytesIO(project)) as archive:
                    xml = ET.fromstring(archive.read("3D/3dmodel.model"))
                facets = xml.findall(f".//{ns}triangle")
                self.assertTrue(any(x.get("paint_seam") == "8" for x in facets))
                self.assertFalse(any(x.get("paint_seam") == "4" for x in facets))

    def test_correct_source_blocker_excludes_native_first_extrusions(self):
        _project, source = make(
            "seam", full_facet=True, preserve_native_placement=True,
            seam_face="right", seam_blocker=True, return_source=True)
        gcode = ["G90", "M83", ";TYPE:Outer wall"]
        for layer in range(82):
            height = 1.20 + layer*0.2
            gcode.append(f"G0 X100.210 Y98.710 Z{height:.3f}")
            gcode.append("G1 X119.790 Y98.710 E0.04")
        proof = audit_snapmaker_seam(
            ("\n".join(gcode)+"\n").encode("ascii"), source,
            bed_width=220, bed_depth=220, first_extrusion_start=True,
            nozzle_xy_offset=elegoo_seam_tool_offset(
                {"extruder_offset":["0x1.5"]}))
        self.assertEqual(proof["native_seam"], "right")
        self.assertEqual(proof["right_external_wall_starts"], 0)

    def test_blocker_rejects_native_output_that_starts_inside_selected_face(self):
        _project, source = make(
            "seam", full_facet=True, preserve_native_placement=True,
            seam_face="right", seam_blocker=True, return_source=True)
        gcode = ["G90", "M83", ";TYPE:Outer wall"]
        for layer in range(82):
            height = 1.20 + layer*0.2
            gcode.append(f"G0 X119.790 Y98.710 Z{height:.3f}")
            gcode.append("G1 X100.210 Y98.710 E0.04")
        with self.assertRaises(MaterialGcodeAuditError):
            audit_snapmaker_seam(
                ("\n".join(gcode)+"\n").encode("ascii"), source,
                bed_width=220, bed_depth=220,
                first_extrusion_start=True,
                nozzle_xy_offset=(0.0, 1.5))
