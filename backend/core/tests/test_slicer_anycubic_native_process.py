"""Anycubic semantic CLI profile mapping reuses MakerVault's Orca semantics."""
import json
from unittest import TestCase

from core.slicer_anycubic_native_process import map_anycubic_native_semantics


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
