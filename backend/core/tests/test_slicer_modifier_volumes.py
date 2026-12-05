"""Native modifier region safety and engine-neutral draft contract."""
import uuid

from django.test import SimpleTestCase
from core.slicer_modifier_volumes import (
    MAX_MODIFIERS_PER_MODEL, validate_modifier_volumes,
    refuse_unverified_native_modifiers, validate_native_modifier_execution,
    assert_native_plate_volume_coverage, eligible_anycubic_painted_region,
)


def box(**changes):
    value = {
        "id": str(uuid.uuid4()), "shape": "box",
        "width_mm": 20, "depth_mm": 20, "height_mm": 20,
        "x_mm": 0, "y_mm": 0, "z_mm": 10,
        "settings": {"sparse_infill_density": 50},
    }
    value.update(changes)
    return value


class ModifierDraftContractTests(SimpleTestCase):
    def test_all_initial_primitive_types_are_retained_without_printable_models(self):
        for shape in ("box", "cylinder", "sphere", "cone", "disc", "torus"):
            with self.subTest(shape=shape):
                result = validate_modifier_volumes([box(shape=shape)])
                self.assertEqual(result[0]["shape"], shape)
                self.assertEqual(result[0]["settings"], {"sparse_infill_density": 50})


    def test_world_space_modifier_has_bounded_independent_pose(self):
        pose = box(coordinate_space="world",
                   rotation_xyz_deg=[12, -24, 90],
                   scale_xyz_percent=[125, 80, 200])
        result = validate_modifier_volumes([pose])[0]
        self.assertEqual(result["coordinate_space"], "world")
        self.assertEqual(result["rotation_xyz_deg"], [12.0, -24.0, 90.0])
        self.assertEqual(result["scale_xyz_percent"], [125.0, 80.0, 200.0])
        # Existing parent-local fixtures remain unchanged.
        self.assertNotIn("coordinate_space", validate_modifier_volumes([box()])[0])

    def test_rejects_partial_or_out_of_bounds_world_poses(self):
        pose = box(coordinate_space="world",
                   rotation_xyz_deg=[0, 0, 0],
                   scale_xyz_percent=[100, 100, 100])
        for candidate in (
            box(coordinate_space="world"),
            {**pose, "coordinate_space": "local"},
            {**pose, "rotation_xyz_deg": [0, 0]},
            {**pose, "rotation_xyz_deg": [0, False, 0]},
            {**pose, "rotation_xyz_deg": [0, 361, 0]},
            {**pose, "scale_xyz_percent": [100, 0, 100]},
            {**pose, "scale_xyz_percent": [100, float("inf"), 100]},
            {**pose, "scale_xyz_percent": "100%"},
        ):
            with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                validate_modifier_volumes([candidate])

    def test_rejects_untrusted_shapes_fields_and_ids(self):
        record = box()
        for candidate in (
            box(shape="custom_mesh"),
            box(id="not-a-uuid"),
            box(settings={}),
            box(settings={"start_gcode": "G28"}),
            box(width_mm=0),
            box(z_mm=float("nan")),
            box(height_mm=True),
            {**record, "unexpected": "ignored"},
        ):
            with self.subTest(candidate=candidate):
                with self.assertRaises(ValueError):
                    validate_modifier_volumes([candidate])
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            validate_modifier_volumes([record, record])
        with self.assertRaisesRegex(ValueError, "limit"):
            validate_modifier_volumes([box() for _ in range(MAX_MODIFIERS_PER_MODEL + 1)])

    def test_every_engine_rejects_slicing_modifier_drafts_until_native_proof(self):
        plate = [{"instance_id": str(uuid.uuid4()), "modifier_volumes": [box()]}]
        for engine in ("orcaslicer", "crealityprint", "bambustudio"):
            with self.subTest(engine=engine), self.assertRaisesRegex(ValueError, engine):
                refuse_unverified_native_modifiers(plate, engine)
        for engine in ("orcaslicer", "crealityprint", "bambustudio"):
            refuse_unverified_native_modifiers([{"modifier_volumes": []}], engine)


    def test_execution_requires_single_owner_and_pinned_native_version(self):
        plate = [{"modifier_volumes": [box()]}]
        for engine, version in (("orcaslicer", "2.5.0"),
                                ("crealityprint", "7.3.1"),
                                ("bambustudio", "02.09.01.70")):
            with self.subTest(engine=engine):
                self.assertTrue(validate_native_modifier_execution(
                    plate, engine=engine, version=version, settings={}))
                with self.assertRaisesRegex(ValueError, "version"):
                    validate_native_modifier_execution(
                        plate, engine=engine, version=version + ".1", settings={})
        for edited_plate, settings in (
            (plate * 2, {}),
            (plate, {"multi_material_test": True}),
            (plate, {"material_tool_bindings": [{"slot_id": "cfs", "tool_index": 0}]}),
            (plate, {"flush_settings": {"multiplier": 2}}),
            ([{**plate[0], "colour_paint": {"faces": [1]}}], {}),
            ([{**plate[0], "variable_layer_profile": {"bands": [{"height": 0.1}]}}], {}),
        ):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                validate_native_modifier_execution(
                    edited_plate, engine="orcaslicer", version="2.5.0",
                    settings=settings)
        self.assertFalse(validate_native_modifier_execution(
            [{"modifier_volumes": []}], engine="orcaslicer",
            version="2.5.0", settings={}))

    def test_elegoo_exact_version_native_composite_and_negative_contract(self):
        plate = [{"modifier_volumes": [box()]}]
        self.assertTrue(validate_native_modifier_execution(
            plate, engine="elegooslicer", version="1.5.3.5", settings={}))
        for version in ("1.5.3.4", "1.5.3.6"):
            with self.subTest(version=version), self.assertRaisesRegex(ValueError, "version"):
                validate_native_modifier_execution(
                    plate, engine="elegooslicer", version=version, settings={})
        negative = box(kind="negative", settings={},
                       coordinate_space="world", rotation_xyz_deg=[0, 0, 0],
                       scale_xyz_percent=[100, 100, 100])
        world_modifier = box(coordinate_space="world",
                             rotation_xyz_deg=[0, 0, 0],
                             scale_xyz_percent=[100, 100, 100])
        self.assertTrue(validate_native_modifier_execution(
            [{"modifier_volumes": [negative]}],
            engine="elegooslicer", version="1.5.3.5", settings={}))
        self.assertTrue(validate_native_modifier_execution(
            [{"modifier_volumes": [world_modifier, negative]},
             {"modifier_volumes": []}],
            engine="elegooslicer", version="1.5.3.5", settings={}))
        with self.assertRaisesRegex(ValueError, "world-space"):
            validate_native_modifier_execution(
                [plate[0], {"modifier_volumes": []}],
                engine="elegooslicer", version="1.5.3.5", settings={})
        with self.assertRaisesRegex(ValueError, "multi-material"):
            validate_native_modifier_execution(
                plate, engine="elegooslicer", version="1.5.3.5",
                settings={"multi_material_test": True})

    def test_pinned_real_binary_composite_and_negative_acceptance(self):
        from core.slicer_modifier_volumes import (
            VERIFIED_NATIVE_COMPOSITE_VERSIONS,
            VERIFIED_NATIVE_NEGATIVE_VERSIONS,
        )
        versions = {
            "snapmakerorca": "2.4.1",
            "orcaslicer": "2.5.0",
            "elegooslicer": "1.5.3.5",
            "crealityprint": "7.3.1",
            "bambustudio": "02.09.01.70",
        }
        self.assertEqual(VERIFIED_NATIVE_COMPOSITE_VERSIONS, versions)
        self.assertEqual(VERIFIED_NATIVE_NEGATIVE_VERSIONS,
                         {**versions, "anycubicslicernext": "2.0.0.7"})
        # Anycubic native 2.0.0.7 currently proves a single-region 3MF,
        # not the independently qualified two-model composite contracts.
        self.assertNotIn("anycubicslicernext", VERIFIED_NATIVE_COMPOSITE_VERSIONS)
        single = [{"modifier_volumes": [box(
            kind="negative", settings={}, coordinate_space="world",
            rotation_xyz_deg=[0,0,0], scale_xyz_percent=[100,100,100])]}]
        self.assertTrue(validate_native_modifier_execution(
            single, engine="anycubicslicernext", version="2.0.0.7", settings={}))
        with self.assertRaisesRegex(ValueError, "Composite"):
            validate_native_modifier_execution(
                single + [{"modifier_volumes":[]}],
                engine="anycubicslicernext", version="2.0.0.7", settings={})
        for engine, version in versions.items():
            negative = box(kind="negative", settings={}, coordinate_space="world",
                           rotation_xyz_deg=[0, 0, 0],
                           scale_xyz_percent=[100, 100, 100])
            region = box(coordinate_space="world",
                         rotation_xyz_deg=[0, 0, 0],
                         scale_xyz_percent=[100, 100, 100])
            plate = [{"modifier_volumes": [negative, region]},
                     {"modifier_volumes": []}]
            with self.subTest(engine=engine):
                self.assertTrue(validate_native_modifier_execution(
                    plate, engine=engine, version=version, settings={}))
                with self.assertRaisesRegex(ValueError, "version"):
                    validate_native_modifier_execution(
                        plate, engine=engine, version=version + ".1", settings={})
                with self.assertRaisesRegex(ValueError, "multi-material"):
                    validate_native_modifier_execution(
                        plate, engine=engine, version=version,
                        settings={"multi_material_test": True})
                with self.assertRaisesRegex(ValueError, "world-space"):
                    validate_native_modifier_execution(
                        [{"modifier_volumes": [box()]}, {"modifier_volumes": []}],
                        engine=engine, version=version, settings={})

    def test_anycubic_painted_negative_and_infill_have_independent_narrow_admission(self):
        settings = {"multi_material_test": True,
                    "slot_filament_profiles": [{"slot_id": "a", "profile_id": 1},
                                               {"slot_id": "b", "profile_id": 2}],
                    "material_tool_bindings": [{"slot_id": "a", "tool_index": 0},
                                               {"slot_id": "b", "tool_index": 1}]}
        painted = {"regions": [{"slot": 1}], "version": 2}
        for region in (
                box(kind="negative", settings={},
                    coordinate_space="world", rotation_xyz_deg=[0, 0, 0],
                    scale_xyz_percent=[100, 100, 100]),
                box(coordinate_space="world", rotation_xyz_deg=[0, 0, 0],
                    scale_xyz_percent=[100, 100, 100])):
            item = {"modifier_volumes": [region], "colour_paint": painted}
            plate = [item]
            with self.subTest(kind=region.get("kind", "modifier")):
                self.assertTrue(eligible_anycubic_painted_region(
                    plate, engine="anycubicslicernext", version="2.0.0.7",
                    settings=settings))
                self.assertTrue(validate_native_modifier_execution(
                    plate, engine="anycubicslicernext", version="2.0.0.7",
                    settings=settings))
                for bad_plate, bad_settings in (
                        ([{**item, "support_paint": {"regions": [{"slot": 0}]}}], settings),
                        ([{**item, "seam_paint": {"regions": [{"slot": 0}]}}], settings),
                        ([{**item, "variable_layer_profile": {"bands": [{"height": .1}]}}], settings),
                        ([{**item, "colour_paint": {}}], settings),
                        ([{**item, "modifier_volumes": [region, region]}], settings),
                        (plate, {**settings, "flush_settings": {"multiplier": 2}}),
                        (plate, {**settings, "multi_material_test": False}),
                ):
                    with self.subTest(reason=bad_settings), self.assertFalse(
                            eligible_anycubic_painted_region(
                                bad_plate, engine="anycubicslicernext",
                                version="2.0.0.7", settings=bad_settings))
                self.assertFalse(eligible_anycubic_painted_region(
                    plate, engine="anycubicslicernext", version="2.0.0.8",
                    settings=settings))
        with self.assertRaises(ValueError):
            validate_native_modifier_execution(
                [{"modifier_volumes": [box()]}], engine="orcaslicer",
                version="2.5.0", settings=settings)

    def test_anycubic_new_release_modifiers_require_exact_native_receipt(self):
        from unittest.mock import patch

        positive = box(coordinate_space="world",
                       rotation_xyz_deg=[0, 0, 0],
                       scale_xyz_percent=[100, 100, 100])
        negative = box(kind="negative", settings={}, coordinate_space="world",
                       rotation_xyz_deg=[0, 0, 0],
                       scale_xyz_percent=[100, 100, 100])
        for volume in (positive, negative):
            single = [{"modifier_volumes": [volume]}]
            with self.subTest(kind=volume.get("kind", "modifier")):
                # A new installed executable alone cannot unlock native
                # geometry, even when its version resembles 2.0.0.7.
                with patch(
                    "core.slicer_native_version_qualification.anycubic_native_3mf_qualified",
                    return_value=False,
                ):
                    with self.assertRaisesRegex(ValueError, "acceptance"):
                        validate_native_modifier_execution(
                            single, engine="anycubicslicernext",
                            version="2.0.0.8", settings={})
                with patch(
                    "core.slicer_native_version_qualification.anycubic_native_3mf_qualified",
                    return_value=True,
                ):
                    self.assertTrue(validate_native_modifier_execution(
                        single, engine="anycubicslicernext",
                        version="2.0.0.8", settings={}))
                    # Composite geometries still require independent genuine
                    # two-object regional evidence; a 3MF receipt alone
                    # must never lift that stronger gate.
                    with self.assertRaisesRegex(ValueError, "Composite"):
                        validate_native_modifier_execution(
                            single + [{"modifier_volumes": []}],
                            engine="anycubicslicernext",
                            version="2.0.0.8", settings={})
                    with self.assertRaisesRegex(ValueError, "multi-material"):
                        validate_native_modifier_execution(
                            single, engine="anycubicslicernext",
                            version="2.0.0.8",
                            settings={"multi_material_test": True})

    def test_free_negative_volume_and_assembly_identity_survive_sanitization(self):
        volume = box(kind="negative", settings={},
                     coordinate_space="world",
                     rotation_xyz_deg=[0, 0, 37],
                     scale_xyz_percent=[120, 80, 100],
                     assembly_id="assembly:" + str(uuid.uuid4()))
        result = validate_modifier_volumes([volume])[0]
        self.assertEqual(result["kind"], "negative")
        self.assertEqual(result["settings"], {})
        self.assertEqual(result["assembly_id"], volume["assembly_id"])
        self.assertEqual(result["rotation_xyz_deg"], [0, 0, 37])
        # Exact-version pinned native subtraction is now verified by actual
        # G-code, including the multi-model and one-model negative fixtures.
        self.assertTrue(validate_native_modifier_execution(
            [{"modifier_volumes": [volume]}],
            engine="orcaslicer", version="2.5.0", settings={}))
        with self.assertRaisesRegex(ValueError, "Negative volumes cannot"):
            validate_modifier_volumes([box(kind="negative")])

    def test_duplicate_global_region_id_is_rejected_for_composite_plates(self):
        volume = box(coordinate_space="world",
                     rotation_xyz_deg=[0, 0, 0],
                     scale_xyz_percent=[100, 100, 100])
        with self.assertRaises(ValueError):
            validate_native_modifier_execution(
                [{"modifier_volumes": [volume]},
                 {"modifier_volumes": [volume]}],
                engine="orcaslicer", version="2.5.0", settings={})

    def test_canonical_plate_must_match_every_native_slicing_volume(self):
        shapes = [box(coordinate_space="world",
                      rotation_xyz_deg=[0, 0, 0],
                      scale_xyz_percent=[100, 100, 100]) for _ in range(13)]
        settings = {"plate_volumes": shapes}
        # A 13th unattached region is legal in saved drafts but can never be
        # omitted when producing G-code from the 12-volume model adapter.
        with self.assertRaisesRegex(ValueError, "missing regions"):
            validate_native_modifier_execution(
                [{"modifier_volumes": shapes[:12]}],
                engine="orcaslicer", version="2.5.0", settings=settings)
        with self.assertRaisesRegex(ValueError, "missing regions"):
            assert_native_plate_volume_coverage(
                [{"modifier_volumes": []}], settings)
        assert_native_plate_volume_coverage(
            [{"modifier_volumes": shapes[:12]},
             {"modifier_volumes": shapes[12:]}], settings)
        with self.assertRaisesRegex(ValueError, "missing regions"):
            assert_native_plate_volume_coverage(
                [{"modifier_volumes": [shapes[0]]}],
                {"plate_volumes": []})
        # A legacy project has no canonical plate list and retains its
        # verified model-local modifier behaviour.
        assert_native_plate_volume_coverage(
            [{"modifier_volumes": [shapes[0]]}], {})

    def test_missing_modifier_field_does_not_change_existing_drafts(self):
        self.assertEqual(validate_modifier_volumes(None), [])
        refuse_unverified_native_modifiers([{"process_overrides": {"wall_loops": 3}}], "orcaslicer")
