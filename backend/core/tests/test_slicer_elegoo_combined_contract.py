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
        self.assertTrue(eligible_canvas_colour_support(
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
    def test_native_verified_pairs_and_three_channels(self):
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
        for keys in (("support_paint", "seam_paint"),
                     ("support_paint", "seam_paint", "fuzzy_skin_paint")):
            self.assertTrue(eligible_elegoo_combined_semantics(
                {key: paint for key in keys},
                version="1.5.3.5", multimaterial=False))
            self.assertFalse(eligible_elegoo_combined_semantics(
                {**{key: paint for key in keys},
                 "support_paint": {"version": 2, "regions": [{"slot": 1}]}},
                version="1.5.3.5", multimaterial=False))


class ElegooTransformedPaintEligibilityTests(SimpleTestCase):
    def test_exact_upright_native_rotated_support_and_scaled_fuzzy(self):
        from core.slicer_elegoo_combined import eligible_elegoo_verified_paint_transform
        paint = {"version": 2, "regions": [{"slot": 0, "patches": []}]}
        support = {"support_paint": paint, "rotation_deg": 90,
                   "scale_percent": 100, "scale_xyz_percent": [100, 100, 100]}
        fuzzy = {"fuzzy_skin_paint": paint, "rotation_deg": 0,
                 "scale_percent": 120, "scale_xyz_percent": [120, 120, 120]}
        def eligible(item, channel, *, version="1.5.3.5", multi=False):
            return eligible_elegoo_verified_paint_transform(
                item, channel=channel, version=version, multimaterial=multi)
        for angle in (45, 90, 180):
            self.assertTrue(eligible({**support, "rotation_deg": angle}, "support_paint"))
        for scale in (80, 120, 150):
            self.assertTrue(eligible({**fuzzy, "scale_percent": scale,
                "scale_xyz_percent": [scale] * 3}, "fuzzy_skin_paint"))
        for row, key in ((support, "support_paint"), (fuzzy, "fuzzy_skin_paint")):
            self.assertTrue(eligible(row, key, version="1.5.3.4"))
            self.assertFalse(eligible(row, key, multi=True))
            for mutation in (
                {"rotation_xyz_deg": [90, 0]},
                {"z_mm": 2},
                {"process_overrides": {"wall_loops": 2}},
                {"modifier_volumes": [{"kind": "negative"}]},
                {"seam_paint": paint},
                {"scale_xyz_percent": [120, 100, 120]},
                {"rotation_deg": 270},
            ):
                with self.subTest(key=key, mutation=mutation):
                    self.assertFalse(eligible({**row, **mutation}, key))
        for angle in (15, 30, 60, 135, 270):
            self.assertFalse(eligible({**support, "rotation_deg": angle}, "support_paint"))
        for scale in (60, 90, 110, 130, 160):
            self.assertFalse(eligible({**fuzzy, "scale_percent": scale,
                "scale_xyz_percent": [scale] * 3}, "fuzzy_skin_paint"))
        self.assertFalse(eligible({**support, "support_paint": {
            "version": 2, "regions": [{"slot": 1, "patches": []}]}}, "support_paint"))

    def test_cones_and_spheres_are_size_bounded_and_still_audited(self):
        from core.slicer_elegoo_combined import (
            eligible_elegoo_seam_modifier, eligible_elegoo_seam_negative)
        import uuid
        base = {
            "id": str(uuid.uuid4()), "shape": "cone", "kind": "modifier",
            "width_mm": 20, "depth_mm": 20, "height_mm": 8,
            "x_mm": 0, "y_mm": 0, "z_mm": 14,
            "coordinate_space": "world", "rotation_xyz_deg": [0, 0, 0],
            "scale_xyz_percent": [100, 100, 100],
            "settings": {"sparse_infill_density": 50},
        }
        paint = {"seam_paint": {"version": 2, "regions": [{"slot": 0}]}}
        ok = lambda v: eligible_elegoo_seam_modifier(
            [{**paint, "modifier_volumes": [v]}],
            version="1.5.3.5", multimaterial=False)
        self.assertTrue(ok(base))
        self.assertTrue(ok({**base, "width_mm": 24, "depth_mm": 24}))
        for size in (6, 12, 16, 19, 25, 30):
            self.assertFalse(ok({**base, "width_mm": size, "depth_mm": size}))
        negative = {**base, "shape": "sphere", "kind": "negative",
                    "width_mm": 6, "depth_mm": 6, "settings": {}}
        can_cut = lambda v: eligible_elegoo_seam_negative(
            [{**paint, "modifier_volumes": [v]}],
            version="1.5.3.5", multimaterial=False)
        self.assertTrue(can_cut(negative))
        for size in (8, 10, 12, 16):
            self.assertFalse(can_cut({**negative, "width_mm": size, "depth_mm": size}))
        self.assertFalse(can_cut({**negative, "z_mm": 15}))


class ElegooIndependentSemanticEligibilityTests(SimpleTestCase):
    def test_only_native_verified_two_or_three_source_semantic_plates_are_admitted(self):
        from core.slicer_elegoo_combined import eligible_elegoo_multi_semantic
        paint = {"version": 2, "regions": [{"slot": 0, "patches": []}]}
        def row(key, **options):
            return {key: paint, **options}
        def qualified(items, version="1.5.3.5", multi=False):
            return eligible_elegoo_multi_semantic(
                items, version=version, multimaterial=multi)
        for names in (("seam_paint", "seam_paint"),
                      ("fuzzy_skin_paint", "fuzzy_skin_paint"),
                      ("support_paint", "seam_paint"),
                      ("seam_paint", "support_paint")):
            with self.subTest(names=names):
                pair = [row(name) for name in names]
                self.assertTrue(qualified(pair))
                self.assertTrue(qualified(pair, version="1.5.3.4"))
                self.assertFalse(qualified(pair, multi=True))
                self.assertFalse(qualified(pair[:1]))
                self.assertFalse(qualified(pair + pair[:1]))
                self.assertFalse(qualified([pair[0], {**pair[1],
                    "scale_percent": 120}]))
                self.assertFalse(qualified([pair[0], {**pair[1],
                    "modifier_volumes": [{"kind": "negative"}]}]))
        triple = [row(key) for key in (
            "seam_paint", "support_paint", "fuzzy_skin_paint")]
        self.assertTrue(qualified(triple))
        self.assertTrue(qualified(triple, version="1.5.3.4"))
        self.assertFalse(qualified(triple, multi=True))
        self.assertFalse(qualified(triple + triple[:1]))
        for changes in (
            {"rotation_deg": 45},
            {"scale_percent": 120},
            {"process_overrides": {"wall_loops": 5}},
            {"modifier_volumes": [{"kind": "negative"}]},
        ):
            self.assertFalse(qualified([triple[0], {**triple[1], **changes}, triple[2]]))
        self.assertFalse(qualified([
            row("support_paint"), row("seam_paint"), row("fuzzy_skin_paint")]))
        for names in (("support_paint", "support_paint"),
                      ("support_paint", "fuzzy_skin_paint"),
                      ("fuzzy_skin_paint", "seam_paint")):
            self.assertFalse(qualified([row(key) for key in names]))
        self.assertFalse(qualified([
            row("seam_paint"), row("seam_paint", process_overrides={"wall_loops": 3})]))
        self.assertFalse(qualified([
            row("seam_paint"), row("seam_paint", support_paint=paint)]))


class ElegooInfillAndPaintQualificationTests(SimpleTestCase):
    def test_exact_qualified_infill_or_wall_loops_with_each_semantic_channel(self):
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
                for loops in (1, 5):
                    self.assertEqual(qualified({**row, "process_overrides": {
                        "wall_loops": loops}}), channel)
                for mutation in (
                    {"process_overrides": {"wall_loops": 0}},
                    {"process_overrides": {"wall_loops": 13}},
                    {"process_overrides": {"wall_loops": 1.5}},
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
                self.assertEqual(qualified(row, version="1.5.3.4"), qualified(row))
                self.assertIsNone(qualified(row, multi=True))
                self.assertIsNone(eligible_elegoo_paint_infill(
                    [row, row], version="1.5.3.5", multimaterial=False))


class ElegooSeamPositiveModifierEligibilityTests(SimpleTestCase):
    def test_single_qualified_world_box_and_exclusion_of_negative(self):
        import uuid
        from core.slicer_elegoo_combined import eligible_elegoo_seam_modifier
        volume = {
            "id": str(uuid.uuid4()), "shape": "box", "kind": "modifier",
            "width_mm": 16, "depth_mm": 16, "height_mm": 8,
            "x_mm": 0, "y_mm": 0, "z_mm": 14,
            "coordinate_space": "world",
            "rotation_xyz_deg": [0, 0, 0],
            "scale_xyz_percent": [100, 100, 100],
            "settings": {"sparse_infill_density": 50},
        }
        row = {"seam_paint": {"version": 2, "regions": [{"slot": 0}]},
               "modifier_volumes": [volume]}
        def ok(items, version="1.5.3.5", multi=False):
            return eligible_elegoo_seam_modifier(items, version=version,
                                                   multimaterial=multi)
        self.assertTrue(ok([row]))
        for shape in ("cylinder", "sphere"):
            self.assertTrue(ok([{**row, "modifier_volumes": [{**volume, "shape": shape}]}]))
        for change in (
            {"modifier_volumes": [{**volume, "kind": "negative", "settings": {}}]},
            {"modifier_volumes": [{**volume, "shape": "cone"}]},
            {"modifier_volumes": [volume, {**volume, "id": str(uuid.uuid4())}]},
            {"modifier_volumes": [{**volume, "settings": {"wall_loops": 3}}]},
            {"seam_paint": {"version": 2, "regions": [{"slot": 1}]}},
            {"support_paint": {"version": 2, "regions": [{"slot": 0}]}},
            {"process_overrides": {"sparse_infill_density": 60}},
            {"variable_layer_profile": {"bands": [{"from_mm": 1}]}},
        ):
            with self.subTest(change=change):
                self.assertFalse(ok([{**row, **change}]))
        self.assertTrue(ok([row], version="1.5.3.4"))
        self.assertFalse(ok([row], multi=True))
        self.assertFalse(ok([row, row]))


class ElegooSeamModifierFirstAdmissionGuardTests(SimpleTestCase):
    def test_exclusive_approved_positive_volume_gate(self):
        """The exact worker-qualified mask must also pass initial semantic admission."""
        from core.slicer_elegoo_combined import eligible_elegoo_seam_modifier
        from core.slicer_modifier_volumes import validate_native_modifier_execution
        import uuid
        volume = {
            "id": str(uuid.uuid4()), "shape": "box", "kind": "modifier",
            "width_mm": 16, "depth_mm": 16, "height_mm": 8,
            "x_mm": 0, "y_mm": 0, "z_mm": 14, "coordinate_space": "world",
            "rotation_xyz_deg": [0, 0, 0], "scale_xyz_percent": [100, 100, 100],
            "settings": {"sparse_infill_density": 50},
        }
        row = {"modifier_volumes": [volume],
               "seam_paint": {"version": 2, "regions": [{"slot": 0}]}}
        self.assertTrue(eligible_elegoo_seam_modifier(
            [row], version="1.5.3.5", multimaterial=False))
        self.assertTrue(validate_native_modifier_execution(
            [row], engine="elegooslicer", version="1.5.3.5", settings={}))
        negative = {**row, "modifier_volumes": [{**volume, "kind": "negative", "settings": {}}]}
        self.assertFalse(eligible_elegoo_seam_modifier(
            [negative], version="1.5.3.5", multimaterial=False))
        from core.slicer_elegoo_combined import eligible_elegoo_seam_negative
        self.assertTrue(eligible_elegoo_seam_negative(
            [negative], version="1.5.3.5", multimaterial=False))
        for shape in ("cylinder", "cone"):
            self.assertTrue(eligible_elegoo_seam_negative(
                [{**negative, "modifier_volumes": [{**negative["modifier_volumes"][0], "shape": shape}]}],
                version="1.5.3.5", multimaterial=False))
        # The candidate may be attempted; two independent real-G-code audits
        # remain mandatory and reject the 16mm native case.
        self.assertTrue(validate_native_modifier_execution(
            [negative], engine="elegooslicer", version="1.5.3.5", settings={}))
        for mutation in (
            {"modifier_volumes": [{**negative["modifier_volumes"][0], "shape": "sphere"}]},
            {"modifier_volumes": [{**negative["modifier_volumes"][0], "coordinate_space": "local"}]},
            {"support_paint": {"version": 2, "regions": [{"slot": 0}]}},
        ):
            with self.subTest(mutation=mutation):
                self.assertFalse(eligible_elegoo_seam_negative(
                    [{**negative, **mutation}], version="1.5.3.5",
                    multimaterial=False))


class NativeElegooColourVariableLayerEligibilityTests(SimpleTestCase):
    def test_colour_layers_require_complete_palette_and_no_other_edits(self):
        from core.slicer_elegoo_combined import eligible_elegoo_colour_layers
        bands = [{"from_mm": 2, "to_mm": 8, "layer_mm": .12},
                 {"from_mm": 11, "to_mm": 17, "layer_mm": .24}]
        row = {"colour_paint": {
                    "version": 2, "palette": [{"color": "#FADD4D"}],
                    "regions": [{"slot": 0, "patches": []}]},
               "variable_layer_profile": {"version": 1, "bands": bands}}
        def check(value, version="1.5.3.5", multi=True):
            return eligible_elegoo_colour_layers([value],
                version=version, multimaterial=multi)
        self.assertTrue(check(row))
        four = {**row, "colour_paint": {**row["colour_paint"],
            "palette": [{"color": "#FADD4D"}, {"color": "#2B83C5"}, {"color": "#DF4E66"}],
            "regions": [{"slot": i, "patches": []} for i in range(3)]}}
        self.assertTrue(check(four))
        for change in (
            {"colour_paint": {**row["colour_paint"], "palette": [
                {"color": "#FADD4D"}, {"color": "#2B83C5"}, {"color": "#DF4E66"}]}},
            {"colour_paint": {**row["colour_paint"], "regions": [{"slot": 1}]}},
            {"variable_layer_profile": {"version": 1, "bands": []}},
            {"fuzzy_skin_paint": {"version": 2, "regions": [{"slot": 0}]}},
            {"modifier_volumes": [{"kind": "negative"}]},
            {"process_overrides": {"wall_loops": 3}},
        ):
            with self.subTest(change=change):
                self.assertFalse(check({**row, **change}))
        self.assertFalse(check(row, multi=False))
        for version in ("1.5.3.4", "1.5.3.5", "1.5.3.6"):
            with self.subTest(version=version):
                self.assertTrue(check(row, version=version))
                self.assertTrue(check(four, version=version))
                self.assertFalse(check(row, version=version, multi=False))
                self.assertFalse(check({**row, "variable_layer_profile": {"version": 1, "bands": []}}, version=version))
        self.assertFalse(eligible_elegoo_colour_layers(
            [row, row], version="1.5.3.5", multimaterial=True))
