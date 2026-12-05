"""Anycubic semantic CLI profile mapping reuses MakerVault's Orca semantics."""
import json
from unittest import TestCase

from core.slicer_anycubic_native_process import (
    map_anycubic_native_semantics, map_anycubic_independent_layer_tower,
)


class AnycubicNativeProcessMappings(TestCase):
    def test_no_paint_preserves_original_preset_bytes(self):
        original = b'{"name":"Official Anycubic process","seam_position":"aligned"}'
        self.assertIs(map_anycubic_native_semantics(original, [{}]), original)

    def test_painted_support_seam_and_fuzzy_share_native_orca_configuration(self):
        for masks, expected in (
            ({"support_paint": [{"slot": 0}]},
             {"enable_support": "1", "support_type": "normal(manual)"}),
            ({"support_paint": [{"slot": 1}]},
             {"enable_support": "1", "support_type": "normal(auto)"}),
            ({"support_paint": [{"slot": 0}, {"slot": 1}]},
             {"enable_support": "1", "support_type": "normal(auto)"}),
            ({"seam_paint": [{"slot": 0}]},
             {"seam_position": "random"}),
            ({"fuzzy_skin_paint": [{"slot": 0}]},
             {"fuzzy_skin": "none", "fuzzy_skin_point_distance": "0.5",
              "fuzzy_skin_thickness": "0.25"}),
            ({"support_paint": [{"slot": 0}], "seam_paint": [{"slot": 0}],
              "fuzzy_skin_paint": [{"slot": 0}]},
             {"enable_support": "1", "support_type": "normal(manual)",
              "seam_position": "random", "fuzzy_skin": "none",
              "fuzzy_skin_point_distance": "0.5",
              "fuzzy_skin_thickness": "0.25"}),
        ):
            with self.subTest(masks=masks):
                model = {key: {"regions": regions} for key, regions in masks.items()}
                incoming = b'{"name":"Native process","layer_height":"0.2","seam_position":"aligned"}'
                mapped = json.loads(map_anycubic_native_semantics(incoming, [model]))
                for key, value in expected.items():
                    self.assertEqual(mapped[key], value)
                self.assertEqual(mapped["name"], "Native process")
                self.assertEqual(mapped["layer_height"], "0.2")
                self.assertEqual(json.loads(incoming)["seam_position"], "aligned")

    def test_rejects_multi_model_semantics_and_invalid_process(self):
        with self.assertRaisesRegex(ValueError, "one native source"):
            map_anycubic_native_semantics(b'{}', [{"seam_paint": {"regions": [{"slot": 0}]}}, {}])
        with self.assertRaisesRegex(ValueError, "Invalid native"):
            map_anycubic_native_semantics(b'bad-json', [
                {"seam_paint": {"regions": [{"slot": 0}]}}])

    def test_independent_native_layer_schedules_disable_only_shared_tower(self):
        first = {"variable_layer_profile": {"version": 1, "bands": [
            {"from_mm": 0, "to_mm": 8, "layer_mm": 0.1}]}}
        second = {"variable_layer_profile": {"version": 1, "bands": [
            {"from_mm": 0, "to_mm": 8, "layer_mm": 0.3}]}}
        original = b'{"name":"Native process","enable_prime_tower":"0","layer_height":"0.2"}'
        self.assertIs(map_anycubic_independent_layer_tower(
            original, [first, second]), original)
        with self.assertRaisesRegex(ValueError, "require the native prime tower disabled"):
            map_anycubic_independent_layer_tower(
                original.replace(b'"0"', b'"1"'), [first, second])
        with self.assertRaisesRegex(ValueError, "cannot use a shared prime tower"):
            map_anycubic_independent_layer_tower(
                original, [first, second], explicit_tower=True)

    def test_matching_native_layer_schedules_leave_tower_unchanged(self):
        profile = {"variable_layer_profile": {"version": 1, "bands": [
            {"from_mm": 0, "to_mm": 8, "layer_mm": 0.1}]}}
        original = b'{"enable_prime_tower":"1"}'
        self.assertIs(map_anycubic_independent_layer_tower(
            original, [profile, profile]), original)
        with self.assertRaisesRegex(ValueError, "two native source"):
            map_anycubic_independent_layer_tower(original, [profile])

    def test_plain_multi_model_plate_preserves_process(self):
        incoming = b'{"name":"Native process","seam_position":"aligned"}'
        self.assertIs(map_anycubic_native_semantics(incoming, [{}, {}, {}]), incoming)

    def test_qualified_two_model_plate_maps_both_semantic_channels(self):
        plate = [{"seam_paint": {"regions": [{"slot": 0}]}},
                 {"fuzzy_skin_paint": {"regions": [{"slot": 0}]}}]
        result = json.loads(map_anycubic_native_semantics(
            b'{"name":"Native process"}', plate, multi_model_qualified=True))
        self.assertEqual(result["seam_position"], "random")
        self.assertEqual(result["fuzzy_skin"], "none")
        self.assertEqual(result["fuzzy_skin_thickness"], "0.25")

    def test_two_model_manual_support_scope_and_disjoint_tool_assignment(self):
        from core.slicer_anycubic_native_process import (
            qualified_two_model_support, validate_two_model_support_tools,
        )
        printer = "12345678-1234-1234-1234-123456789abc"
        mask = {"version": 2, "signature": "2:abcd",
                "regions": [{"slot": 0, "patches": [{"face": 0,
                    "polygon": [[0, 0, 10], [4, 0, 10], [0, 4, 10]]}]}]}
        def model(base, paint):
            return {"material_slot": {"slot_id": base},
                    "colour_paint": {**mask, "palette": [
                        {"color": "#123456", "label": paint, "printer_id": printer,
                         "slot_id": paint, "slot_index": 1}]}}
        a, b = model("a", "b"), model("c", "d")
        bindings = dict(zip("abcd", range(4)))
        for selected in ((True, False), (False, True), (True, True)):
            objects = [{**row, **({"support_paint": mask} if painted else {})}
                       for row, painted in zip((a, b), selected)]
            self.assertTrue(qualified_two_model_support(objects))
            self.assertEqual(validate_two_model_support_tools(
                objects, printer_id=printer, bindings=bindings), [{0, 1}, {2, 3}])
            native = json.loads(map_anycubic_native_semantics(
                b'{}', objects, multi_model_qualified=True))
            self.assertEqual(native["support_type"], "normal(manual)")
            self.assertEqual(native["support_on_build_plate_only"], "0")
            with self.assertRaises(ValueError):
                validate_two_model_support_tools(objects, printer_id=printer,
                    bindings={"a": 0, "b": 1, "c": 2, "d": 1})
        self.assertFalse(qualified_two_model_support([a, b]))
        for edit in ({"rotation_deg": 90}, {"modifier_volumes": [{}]},
                     {"support_paint": {**mask, "regions": [
                         {**mask["regions"][0], "slot": 1}]}},
                     {"seam_paint": mask}, {"variable_layer_profile": {"bands": [{}]}}):
            self.assertFalse(qualified_two_model_support(
                [{**a, "support_paint": mask, **edit}, b]))
