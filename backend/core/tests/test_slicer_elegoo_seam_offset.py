"""CC2 official machine XY tool offsets must be applied before seam auditing.

The unchanged Elegoo 1.5.3.5 printer preset uses extruder_offset 0x1.5.
G-code's toolhead Y therefore differs from deposited nozzle/model Y by
1.5mm. This is a coordinate-frame correction, NOT a larger seam tolerance.
"""
from django.test import SimpleTestCase

from core.slicer_elegoo_seam_offset import elegoo_seam_tool_offset
from core.slicer_material_gcode_audit import MaterialGcodeAuditError
from core.slicer_snapmaker_seam_audit import audit_snapmaker_seam
from scripts.build_snapmaker_semantic_fixture import make


class ElegooNativeNozzleFrameTests(SimpleTestCase):
    def test_exact_official_machine_x_y_offset(self):
        self.assertEqual(
            elegoo_seam_tool_offset(b'{"extruder_offset":["0x1.5"]}'),
            (0.0, 1.5))
        self.assertEqual(
            elegoo_seam_tool_offset({"extruder_offset":["-0.2x2.5"]}),
            (-0.2, 2.5))

    def test_native_third_party_scalar_and_vector_offsets(self):
        for value, expected in (("0x0", (0.0, 0.0)),
                                (["0x0"], (0.0, 0.0)),
                                ("-0.2x2.5", (-0.2, 2.5))):
            with self.subTest(value=value):
                self.assertEqual(elegoo_seam_tool_offset(
                    {"extruder_offset": value}), expected)
        with self.assertRaises(MaterialGcodeAuditError):
            elegoo_seam_tool_offset({"extruder_offset": "0x0"}, tool=1)
        self.assertEqual(elegoo_seam_tool_offset(
            {"extruder_offset": ["0x0", "2x-1"]}, tool=1), (2.0, -1.0))

    def test_offset_is_required_not_inferred_from_failed_gcode(self):
        for profile in (
            {}, {"extruder_offset": ""}, {"extruder_offset": "0x35"},
            {"extruder_offset": "NaNx0"}, {"extruder_offset": []}, {"extruder_offset": ["NaNx1.5"]},
            {"extruder_offset": ["0xInfinity"]},
            {"extruder_offset": ["0,1.5"]},
            {"extruder_offset": ["0x35"]},
            {"extruder_offset": ["nanx0"]},
        ):
            with self.subTest(profile=profile), self.assertRaises(MaterialGcodeAuditError):
                elegoo_seam_tool_offset(profile)

    def test_true_back_seam_passes_using_source_model_nozzle_coordinates(self):
        _project, source = make(
            "seam", preserve_native_placement=True, full_facet=True,
            seam_face="back", return_source=True)
        # Mirror the actual CC2 native outer-wall top edge: real carriage
        # at Y=118.29 but real deposited nozzle/model at Y=119.79.
        lines = ["G90", "M83", ";TYPE:Outer wall"]
        for index in range(82):
            z = 1.20 + index * 0.20
            lines.append(f"G0 X115.000 Y118.290 Z{z:.3f}")
            lines.append("G1 X100.210 Y118.290 E0.050")
        gcode = ("\n".join(lines)+"\n").encode("ascii")
        with self.assertRaises(MaterialGcodeAuditError):
            audit_snapmaker_seam(
                gcode, source, bed_width=220, bed_depth=220,
                first_extrusion_start=True)
        proof = audit_snapmaker_seam(
            gcode, source, bed_width=220, bed_depth=220,
            first_extrusion_start=True,
            nozzle_xy_offset=elegoo_seam_tool_offset(
                {"extruder_offset": ["0x1.5"]}))
        self.assertEqual(proof["native_seam"], "back")
        self.assertEqual(proof["back_external_wall_starts"], 82)

    def test_left_seam_at_front_edge_was_hidden_by_raw_carriage_y_filter(self):
        _project, source = make(
            "seam", preserve_native_placement=True, full_facet=True,
            seam_face="left", return_source=True)
        # Official native left-face seam starts X100.21 / carriage Y98.71.
        # Without the CC2 +1.5mm nozzle Y, the old auditor DISCARDed the
        # entire first extrusion and misidentified the later right-wall
        # segment as the beginning of the layer.
        lines = ["G90", "M83", ";TYPE:Outer wall"]
        for index in range(82):
            z = 1.20 + index * 0.20
            lines.append(f"G0 X100.210 Y98.710 Z{z:.3f}")
            lines.append("G1 X119.790 Y98.710 E0.050")
            lines.append("G1 X119.790 Y118.290 E0.050")
        gcode = ("\n".join(lines)+"\n").encode("ascii")
        with self.assertRaises(MaterialGcodeAuditError):
            audit_snapmaker_seam(
                gcode, source, bed_width=220, bed_depth=220,
                first_extrusion_start=True)
        result = audit_snapmaker_seam(
            gcode, source, bed_width=220, bed_depth=220,
            first_extrusion_start=True,
            nozzle_xy_offset=(0.0, 1.5))
        self.assertEqual(result["native_seam"], "left")
        self.assertEqual(result["left_external_wall_starts"], 82)

    def test_real_offset_does_not_approve_wrong_face(self):
        _project, source = make(
            "seam", preserve_native_placement=True, full_facet=True,
            seam_face="left", return_source=True)
        lines = ["G90", "M83", ";TYPE:Outer wall"]
        for index in range(82):
            z = 1.20 + index * 0.20
            lines.append(f"G0 X119.790 Y118.290 Z{z:.3f}")
            lines.append("G1 X100.210 Y118.290 E0.050")
        with self.assertRaises(MaterialGcodeAuditError):
            audit_snapmaker_seam(
                ("\n".join(lines)+"\n").encode("ascii"),
                source, bed_width=220, bed_depth=220,
                first_extrusion_start=True,
                nozzle_xy_offset=(0.0, 1.5))
