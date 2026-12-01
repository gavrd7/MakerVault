"""Eligibility for the actual official-binary-qualified CANVAS colour/support path."""
from django.test import SimpleTestCase

from core.slicer_elegoo_combined import eligible_canvas_colour_support


def source():
    return [{
        "colour_paint": {
            "version": 2,
            "palette": [{"slot_id": "lane-1", "slot_index": 1}],
            "regions": [{"slot": 0, "patches": [{"face": 16}]}],
        },
        "support_paint": {
            "version": 2,
            "regions": [{"slot": 0, "patches": [{"face": 20}]}],
        },
    }]


def eligible(items):
    return eligible_canvas_colour_support(
        items, version="1.5.3.5", multimaterial=True)


class ElegooCombinedCanvasEligibilityTests(SimpleTestCase):
    def test_qualified_dual_colour_and_support_enforcer(self):
        self.assertTrue(eligible(source()))

    def test_native_verified_four_colour_palette_and_disjoint_support(self):
        obj = source()[0]
        obj["colour_paint"]["palette"] = [
            {"slot_id": "lane-1", "slot_index": 1},
            {"slot_id": "lane-2", "slot_index": 2},
            {"slot_id": "lane-3", "slot_index": 3},
        ]
        obj["colour_paint"]["regions"] = [
            {"slot": slot, "patches": [{"face": 16 + slot}]}
            for slot in range(3)]
        self.assertTrue(eligible([obj]))
        obj["colour_paint"]["regions"].pop()
        self.assertFalse(eligible([obj]))
        obj["colour_paint"]["regions"].append(
            {"slot": 2, "patches": [{"face": 18}]})
        obj["colour_paint"]["palette"].append(
            {"slot_id": "lane-4", "slot_index": 4})
        self.assertFalse(eligible([obj]))

    def test_other_versions_and_unmarked_jobs_do_not_activate(self):
        self.assertFalse(eligible_canvas_colour_support(
            source(), version="1.5.3.4", multimaterial=True))
        self.assertFalse(eligible_canvas_colour_support(
            source(), version="1.5.3.5", multimaterial=False))

    def test_unqualified_mixed_edits_and_blockers_stay_guarded(self):
        for mutation in (
            {"support_paint": {"version": 2,
                               "regions": [{"slot": 1, "patches": []}]}},
            {"colour_paint": {"version": 2,
                              "palette": [{"slot_id": "a"}, {"slot_id": "b"}],
                              "regions": [{"slot": 0, "patches": []}]}},
            {"colour_paint": {"version": 2, "faces": {"legacy": "1"},
                              "palette": [{"slot_id": "a"}],
                              "regions": [{"slot": 0, "patches": []}]}},
            {"support_paint": {"version": 2, "faces": {"legacy": "1"},
                               "regions": [{"slot": 0, "patches": []}]}},
            {"colour_paint": {"version": 2,
                              "palette": [{"slot_id": "a"}],
                              "regions": [{"slot": 1, "patches": []}]}},
            {"seam_paint": {"version": 2, "regions": [{"slot": 0}]}},
            {"fuzzy_skin_paint": {"version": 2, "regions": [{"slot": 0}]}},
            {"modifier_volumes": [{"kind": "negative"}]},
            {"variable_layer_profile": {"bands": [{"from_mm": 0}]}},
            {"process_overrides": {"wall_loops": 5}},
        ):
            with self.subTest(mutation=mutation):
                obj = {**source()[0], **mutation}
                self.assertFalse(eligible([obj]))
        self.assertFalse(eligible(source() * 2))
        self.assertFalse(eligible([]))


class ElegooCombinedSemanticEligibilityTests(SimpleTestCase):
    def test_native_verified_pairs_only(self):
        from core.slicer_elegoo_combined import eligible_elegoo_combined_semantics
        paint = {"version": 2, "regions": [{"slot": 0}]}
        for key in ("support_paint", "seam_paint"):
            obj = {key: paint, "fuzzy_skin_paint": paint}
            self.assertTrue(eligible_elegoo_combined_semantics(
                obj, version="1.5.3.5", multimaterial=False))
            self.assertFalse(eligible_elegoo_combined_semantics(
                obj, version="1.5.3.5", multimaterial=True))
            self.assertFalse(eligible_elegoo_combined_semantics(
                {**obj, key: {"version": 2, "regions": [{"slot": 1}]}},
                version="1.5.3.5", multimaterial=False))
        self.assertFalse(eligible_elegoo_combined_semantics(
            {"support_paint": paint, "seam_paint": paint, "fuzzy_skin_paint": paint},
            version="1.5.3.5", multimaterial=False))


class ElegooInfillAndPaintQualificationTests(SimpleTestCase):
    def test_exact_qualified_infill_with_each_semantic_channel(self):
        from core.slicer_elegoo_combined import eligible_elegoo_paint_infill
        for channel in ("support_paint", "seam_paint", "fuzzy_skin_paint"):
            row = {
                channel: {"version": 2, "regions": [{"slot": 0, "patches": []}]},
                "process_overrides": {"sparse_infill_density": 60},
            }
            def qualified(obj, version="1.5.3.5", multi=False):
                return eligible_elegoo_paint_infill(
                    [obj], version=version, multimaterial=multi)
            with self.subTest(channel=channel):
                self.assertEqual(qualified(row), channel)
                self.assertEqual(qualified({**row, "process_overrides": {
                    "sparse_infill_density": 5}}), channel)
                for mutation in (
                    {"process_overrides": {"wall_loops": 3}},
                    {"process_overrides": {"sparse_infill_density": 60, "wall_loops": 3}},
                    {"process_overrides": {"sparse_infill_density": -5}},
                    {channel: {"version": 2, "regions": [{"slot": 1}]}},
                    {"modifier_volumes": [{"kind": "negative"}]},
                    {"variable_layer_profile": {"bands": [{"from_mm": 2}]}},
                    {"colour_paint": {"version": 2, "regions": [{"slot": 0}]}},
                    {("support_paint" if channel != "support_paint" else "seam_paint"):
                        {"version": 2, "regions": [{"slot": 0}]}},
                ):
                    with self.subTest(mutation=mutation):
                        self.assertIsNone(qualified({**row, **mutation}))
                self.assertIsNone(qualified(row, version="1.5.3.4"))
                self.assertIsNone(qualified(row, multi=True))
                self.assertIsNone(eligible_elegoo_paint_infill(
                    [row, row], version="1.5.3.5", multimaterial=False))
