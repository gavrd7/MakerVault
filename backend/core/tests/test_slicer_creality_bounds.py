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

    def test_reports_tower_model_and_unclassified_violations_without_changing_limits(self):
        result = self.inspect(
            "M83\n;LAYER_CHANGE\n;TYPE:Prime tower\n; WIPE_TOWER_START\n"
            "G1 X258 Y100\nG1 X261 E1\n; WIPE_TOWER_END\n"
            "EXCLUDE_OBJECT_START NAME=Model_1\n;TYPE:Outer wall\n"
            "G1 X258 Y120\nG1 X261 E1\nEXCLUDE_OBJECT_END NAME=Model_1\n"
            "G1 X258 Y140\nG1 X261 E1\n"
        )
        self.assertEqual(result["toolpath_outside"], 3)
        self.assertEqual(result["toolpath_outside_by_role"], {"prime_tower": 1, "model": 1, "other": 1})

    def test_native_arc_envelope_can_leave_bed_with_endpoints_inside(self):
        ccw = self.inspect("M83\n;LAYER_CHANGE\nG1 X258 Y100\nG3 X260 Y98 I2 J0 E.5\n")
        self.assertEqual(ccw["toolpath_outside"], 0)
        cw = self.inspect("M83\n;LAYER_CHANGE\nG1 X258 Y100\nG2 X260 Y98 I2 J0 E.5\n")
        self.assertEqual(cw["toolpath_outside"], 1)
        self.assertEqual(cw["outside_samples"][0][2:], (258, 262, 98, 102))

    def test_short_large_radius_arc_does_not_include_the_rest_of_the_circle(self):
        result = self.inspect("M83\n;LAYER_CHANGE\nG1 X50 Y200\nG3 X50.023 Y197.382 I150 J0 E.5\n")
        self.assertEqual(result["extrusion_moves_checked"], 1)
        self.assertEqual(result["toolpath_outside"], 0)

    def test_full_circle_extrusion_is_still_bounded_in_either_direction(self):
        for cmd in ("G2", "G3"):
            with self.subTest(cmd=cmd):
                result = self.inspect(f"M83\n;LAYER_CHANGE\nG1 X258 Y100\n{cmd} I2 J0 E.5\n")
                self.assertEqual(result["toolpath_outside"], 1)

    def test_inconsistent_radius_or_unknown_arc_mode_is_not_certified(self):
        for cmd in ("G3 X259 Y101 I2 J0 E.5", "G18\nG3 X260 Y98 I2 J0 E.5",
                    "G91\nG3 X2 Y-2 I2 J0 E.5", "G3 X260 Y98 I2 J0 K0 E.5"):
            with self.subTest(cmd=cmd), self.assertRaises(GcodeExtrusionBoundsError):
                self.inspect(f"M83\n;LAYER_CHANGE\nG1 X258 Y100\n{cmd}\n")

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
