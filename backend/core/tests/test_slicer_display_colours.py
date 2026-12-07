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

    def test_explicit_user_override_beats_loaded_and_spool_colours(self):
        objects = [{"color": "#F2754E", "colour_override": "#112233",
                    "material_slot": {"slot_id": "loaded"}}]
        self.assertEqual(resolve_job_colours(
            objects, count=1, slot_colours={"loaded": "#FADD4D"},
            spool_colour="#7C7D7E"), ("#112233",))

    def test_physical_loaded_colour_beats_saved_model_swatch_and_spool(self):
        objects = [{"color": "#F2754E",
                    "material_slot": {"slot_id": "loaded"}}]
        self.assertEqual(resolve_job_colours(
            objects, count=1, slot_colours={"loaded": "#FADD4D"},
            spool_colour="#7C7D7E"), ("#FADD4D",))

    def test_linked_spool_colour_beats_saved_swatch_when_not_loaded(self):
        self.assertEqual(resolve_job_colours(
            [{"color": "#F2754E"}], count=1,
            spool_colour="#FADD4D"), ("#FADD4D",))

    def test_eight_virtual_prusa_tools_preserve_explicit_order(self):
        objects = [
            {"color": "#111111", "colour_paint": {
                "palette": [{"color": "#111111"}] +
                    [{"color": "#%06X" % (0x101010 + i)} for i in range(7)],
                "regions": [{"slot": i} for i in range(1, 8)]}},
            {"color": "#111111"}
        ]
        self.assertEqual(resolve_job_colours(
            objects, count=8, model_tools=[0, 0],
            paint_tools={i: i for i in range(1, 8)}), (
                "#111111", *("#%06X" % (0x101010 + i) for i in range(7))))

    def test_equal_priority_conflict_never_guesses_native_tool_colour(self):
        self.assertEqual(resolve_job_colours(
            [{"color": "#111111"}, {"color": "#222222"}],
            count=2, model_tools=[1, 1]), (None, None))

    def test_manual_thumbnail_colour_overrides_live_slot(self):
        objects = [{"color": "#F2754E", "display_color_override": "#00FF88",
                    "material_slot": {"slot_id": "gold"}}]
        self.assertEqual(resolve_job_colours(objects, slot_colours={"gold": "#FADD4D"}),
                         ("#00FF88",))

    def test_without_manual_override_live_colour_wins(self):
        objects = [{"color": "#F2754E", "material_slot": {"slot_id": "gold"}}]
        self.assertEqual(resolve_job_colours(objects, slot_colours={"gold": "#FADD4D"}),
                         ("#FADD4D",))

    def test_missing_native_colour_preserves_black_abs(self):
        raw = b'{"filament_type":["ABS"],"filament_diameter":["1.75"],"nozzle_temperature":["260"]}'
        result = json.loads(apply_native_display_colour(raw, "#000000"))
        self.assertEqual(result.pop("default_filament_colour"), ["#000000"])
        self.assertEqual(result, json.loads(raw))

    def test_missing_colour_multiple_logical_tools(self):
        raw = b'{"filament_type":["ABS"],"filament_diameter":["1.75"]}'
        colours = ("#000000", "#FFFFFF", "#FADD4D", "#112233")
        first, palette = apply_job_palette(raw, (raw,) * 4, colours)
        self.assertEqual(first, palette[0])
        self.assertEqual(tuple(json.loads(p)["default_filament_colour"][0]
                               for p in palette), colours)

    def test_palette_rejects_extra_or_missing_colours(self):
        raw = b'{"default_filament_colour":["#F2754E"]}'
        for colours in ((), ("#000000",), ("#000000", "#FFFFFF", "#112233")):
            with self.subTest(colours=colours), self.assertRaises(ValueError):
                apply_job_palette(raw, (raw, raw), colours)

    def test_nonconsecutive_slots_use_logical_order_not_bay_order(self):
        objects = [{"color": "#F2754E", "material_slot": {"slot_id": slot}}
                   for slot in ("1C", "1A", "2D", "1B")]
        bindings = {"1C": 0, "1A": 1, "2D": 2, "1B": 3}
        loaded = {"1C": "#000000", "1A": "#112233", "2D": "#FADD4D", "1B": "#FFFFFF"}
        self.assertEqual(resolve_job_colours(objects, bindings, 4, loaded),
                         ("#000000", "#112233", "#FADD4D", "#FFFFFF"))

    def test_physical_palette_ignores_cosmetic_override(self):
        objects = [{"color": "#F2754E", "display_color_override": "#FF0000",
                    "material_slot": {"slot_id": "1C"}}]
        self.assertEqual(resolve_job_colours(objects, slot_colours={"1C": "#000000"},
                                             physical=True), ("#000000",))

    def test_generated_metadata_preserves_commands_and_unused_slots(self):
        from core.slicer_display_colours import preserve_generated_filament_colours
        raw = b"; filament_colour = #F2754E;#FFFFFF;#112233;#445566\r\nT0\r\nG1 X10 E1\r\n"
        self.assertEqual(preserve_generated_filament_colours(raw, ("#000000", "#FADD4D")),
                         raw.replace(b"#F2754E;#FFFFFF", b"#000000;#FADD4D"))
        self.assertEqual(preserve_generated_filament_colours(raw, (None,)), raw)
        self.assertEqual(preserve_generated_filament_colours(b"T0\nG1 E1\n", ("#000000",)), b"T0\nG1 E1\n")
