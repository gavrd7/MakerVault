from django.test import SimpleTestCase

from core.slicer_creality_bounds import inspect_creality_extrusion_bounds
from core.slicer_gcode_bounds import GcodeExtrusionBoundsError


class CrealityNativeBoundsTests(SimpleTestCase):
    def inspect(self, gcode):
        return inspect_creality_extrusion_bounds(gcode, width=260, depth=260)

    def test_adjacent_axes_explicitly_distinguish_stock_prime_and_toolpath(self):
        result = self.inspect(
            "G90\nM83\nG0 X100 Y278 F12000\nG1 X105 Y-1 F30000\n"
            "G1 X130 E9 F840\n;LAYER_CHANGE\nG0 X150 Y25\nG1X155Y25E.5\n"
            "G0 X255 Y245\nG1 X261 Y245 E1\n"
        )
        self.assertEqual(result["extrusion_moves_checked"], 3)
        self.assertEqual(result["startup_outside"], 1)
        self.assertEqual(result["toolpath_outside"], 1)
        self.assertEqual(result["outside_samples"][0][2:], (105, 130, -1, -1))
        self.assertEqual(result["outside_samples"][1][2:], (255, 261, 245, 245))

    def test_native_arc_envelope_can_leave_bed_with_endpoints_inside(self):
        result = self.inspect("M83\n;LAYER_CHANGE\nG1 X258 Y100\nG3 X259 Y101 I2 J0 E.5\n")
        self.assertEqual(result["toolpath_outside"], 1)

    def test_repeated_startup_comments_do_not_restore_startup(self):
        result = self.inspect(
            "M83\nEXCLUDE_OBJECT_START NAME=Model_1\n;TYPE:Custom\n"
            "G1 X50 Y-1\nG1 X60 E1\n"
        )
        self.assertEqual((result["startup_outside"], result["toolpath_outside"]), (0, 1))

    def test_ambiguous_motion_and_unknown_arcs_fail_closed(self):
        for command in ("G1 X50 X70 E2", "G1 X50 Y?? E2", "G92 X50", "G20",
                        "G90.1", "G3 X50 Y60 R15 E1"):
            with self.subTest(command=command), self.assertRaises(GcodeExtrusionBoundsError):
                self.inspect(f"M83\nG1 X25 Y25 E1\n{command}\n")

    def test_absolute_extrusion_with_relative_xy_and_e_reset(self):
        result = self.inspect("G90\nM82\nG1 X105 Y30\nG92 E0\nG1 X106 E1\n"
                              "G91\nG1 X10 E.5\nG1 X150 E1.1\n")
        self.assertEqual(result["extrusion_moves_checked"], 2)
        self.assertEqual(result["startup_outside"], 1)
