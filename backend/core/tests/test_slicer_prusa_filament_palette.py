from unittest import TestCase
from unittest.mock import patch
from types import SimpleNamespace

from core.slicer_prusa_filament_palette import (
    compile_prusa_filament_palette, resolve_owned_prusa_filament_palette,
)
from core.slicer_profiles import SlicerProfileError
from core.tests.test_slicer_prusa_machine_topology import ini


def filament(temp=205, first=210, diameter="1.75", extra=""):
    return (f"filament_diameter = {diameter}\n"
            f"temperature = {temp}\nfirst_layer_temperature = {first}\n"
            + extra).encode()


class PrusaFilamentPaletteTests(TestCase):
    def test_order_and_immutable_inputs(self):
        a, b = filament(), filament(220, 225)
        for changer in ("0", "1"):
            result = compile_prusa_filament_palette(ini("0.4,0.4", changer), [a,b])
            self.assertIn(b"temperature = 205,220\n", result)
            self.assertIn(b"first_layer_temperature = 210,225\n", result)
            self.assertIn(b"filament_diameter = 1.75\n", result)
        self.assertEqual(a, filament())
        self.assertEqual(b, filament(220,225))

    def test_five_slots_and_sparse_selection(self):
        result = compile_prusa_filament_palette(
            ini("0.4,0.4,0.4,0.4,0.4", "1"),
            [filament(205), filament(220), filament(215), filament(200), filament(230)],
        )
        self.assertIn(b"temperature = 205,220,215,200,230\n", result)

    def test_job_local_prusa_colour_vector_preserves_native_temperatures(self):
        printer = ini("0.4,0.4,0.4,0.4,0.4", "1")
        profiles = [filament(200 + i, 205 + i) for i in range(5)]
        result = compile_prusa_filament_palette(
            printer, profiles, display_colours=(
                "#FADD4D", None, "#112233", "#445566", "#778899"))
        self.assertIn(
            b"filament_colour = #FADD4D,#FFFFFF,#112233,#445566,#778899\\n",
            result)
        self.assertIn(b"temperature = 200,201,202,203,204\\n", result)
        self.assertTrue(all(b"filament_colour" not in p for p in profiles))

    def test_native_display_palette_supports_eight_independent_heads(self):
        printer = ini(",".join(["0.4"] * 8))
        resolved = tuple("#%06X" % (0x100001 + i) for i in range(8))
        result = compile_prusa_filament_palette(
            printer, [filament(200 + i) for i in range(8)],
            display_colours=resolved)
        self.assertIn(("filament_colour = " + ",".join(resolved)).encode(), result)

    def test_invalid_tool_colour_vector_does_not_modify_filament_profiles(self):
        printer = ini("0.4,0.4", "1")
        profiles = [filament(), filament(220)]
        for colours in (("#GGGGGG", None), ("#FADD4D",),
                        ("#FADD4D", "#112233", "#445566")):
            with self.subTest(colours=colours), self.assertRaises(SlicerProfileError):
                compile_prusa_filament_palette(
                    printer, profiles, display_colours=colours)
        self.assertEqual(profiles[0], filament())

    def test_reject_ambiguous_and_unsupported_settings(self):
        printer = ini("0.4,0.4", "1")
        for profiles in ([filament()], [filament(), filament(351)],
                         [filament(), filament("205,220")],
                         [filament(), filament(diameter="2.85")],
                         [filament(extra="fan_speed = 30\n"), filament(extra="fan_speed = 80\n")],
                         [filament(extra="post_process = script\n"), filament()],
                         [filament(diameter="NaN"), filament(diameter="NaN")]):
            with self.subTest(profiles=profiles), self.assertRaises(SlicerProfileError):
                compile_prusa_filament_palette(printer, profiles)

    def test_six_to_eight_tool_palettes_are_explicit_and_ordered(self):
        for count in (6,7,8):
            with self.subTest(count=count):
                result = compile_prusa_filament_palette(
                    ini(",".join(["0.4"]*count)),
                    [filament(200+i,205+i) for i in range(count)])
                self.assertIn(("temperature = "+",".join(str(200+i) for i in range(count))).encode(),result)

    @patch("core.slicer_prusa_filament_palette.resolved_prusa_profile")
    def test_mixed_engine_presets_rejected_before_private_read(self, resolve):
        printer = SimpleNamespace(owner_id=7, kind="printer", engine="prusaslicer")
        filament_prusa = SimpleNamespace(owner_id=7, kind="filament", engine="prusaslicer")
        filament_orca = SimpleNamespace(owner_id=7, kind="filament", engine="orcaslicer")
        with self.assertRaises(SlicerProfileError):
            resolve_owned_prusa_filament_palette(
                printer, [filament_prusa, filament_orca], owner_id=7)
        resolve.assert_not_called()
        printer.engine="crealityprint"
        with self.assertRaises(SlicerProfileError):
            resolve_owned_prusa_filament_palette(
                printer, [filament_prusa, filament_prusa], owner_id=7)
        resolve.assert_not_called()

    @patch("core.slicer_prusa_filament_palette.resolved_prusa_profile")
    def test_owner_checked_before_read(self, resolve):
        printer = SimpleNamespace(owner_id=7, kind="printer", engine="prusaslicer")
        owned = SimpleNamespace(owner_id=7, kind="filament", engine="prusaslicer")
        foreign = SimpleNamespace(owner_id=8, kind="filament", engine="prusaslicer")
        with self.assertRaises(SlicerProfileError):
            resolve_owned_prusa_filament_palette(printer, [owned, foreign], owner_id=7)
        resolve.assert_not_called()
        resolve.side_effect = [ini("0.4,0.4","1"), filament(), filament(220)]
        result = resolve_owned_prusa_filament_palette(printer, [owned,owned], owner_id=7)
        self.assertIn(b"temperature = 205,220\n", result)
