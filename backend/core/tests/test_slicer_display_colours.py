from unittest import TestCase
import json

from core.slicer_display_colours import (
    resolve_job_colours, apply_native_display_colour, apply_job_palette,
)


class DisplayColourTests(TestCase):
    def test_loaded_gold_overrides_stale_swatch(self):
        objects = [{"color": "#F2754E", "material_slot": {"slot_id": "gold"}}]
        self.assertEqual(resolve_job_colours(objects, slot_colours={"gold": "#FADD4D"}),
                         ("#FADD4D",))

    def test_logical_order_and_more_than_four_tools(self):
        bindings = {str(20-i): i for i in range(20)}
        objects = [{"color": "#%06X" % i, "material_slot": {"slot_id": slot}}
                   for slot, i in bindings.items()]
        self.assertEqual(resolve_job_colours(objects, bindings, 20),
                         tuple("#%06X" % i for i in range(20)))

    def test_json_native_physics_are_unchanged(self):
        raw = b'{"default_filament_colour":["#F2754E"],"nozzle_temperature":["220"]}'
        result = json.loads(apply_native_display_colour(raw, "#FADD4D"))
        self.assertEqual(result["default_filament_colour"], ["#FADD4D"])
        self.assertEqual(result["nozzle_temperature"], ["220"])

    def test_prusa_ini(self):
        raw = b"filament_diameter = 1.75\nfilament_colour = #F2754E\n"
        self.assertEqual(apply_native_display_colour(raw, "#FADD4D"),
                         raw.replace(b"#F2754E", b"#FADD4D"))

    def test_palette_first_matches_worker_contract(self):
        raw = b'{"default_filament_colour":["#F2754E"]}'
        first, palette = apply_job_palette(raw, (raw, raw), ("#FADD4D", "#7C7D7E"))
        self.assertEqual(first, palette[0])
        self.assertEqual(json.loads(palette[1])["default_filament_colour"], ["#7C7D7E"])

    def test_conflicting_unbound_colours_do_not_guess(self):
        self.assertEqual(resolve_job_colours([{"color":"#FFFFFF"}, {"color":"#000000"}]),
                         (None,))

    def test_manual_thumbnail_colour_overrides_live_slot(self):
        objects = [{"color": "#F2754E", "display_color_override": "#00FF88",
                    "material_slot": {"slot_id": "gold"}}]
        self.assertEqual(resolve_job_colours(objects, slot_colours={"gold": "#FADD4D"}),
                         ("#00FF88",))

    def test_without_manual_override_live_colour_wins(self):
        objects = [{"color": "#F2754E", "material_slot": {"slot_id": "gold"}}]
        self.assertEqual(resolve_job_colours(objects, slot_colours={"gold": "#FADD4D"}),
                         ("#FADD4D",))
