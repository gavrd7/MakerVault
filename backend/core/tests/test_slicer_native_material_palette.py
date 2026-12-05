"""Ordered native palette preflight; never queue a printer job."""
import json
import io
import zipfile
from defusedxml import ElementTree as ET
from core.slicer_approval import fixture_stl
from types import SimpleNamespace

from django.test import SimpleTestCase

from core.slicer_material_routing import MaterialRoutingError
from core.slicer_native_material_palette import resolve_native_material_palette, prepare_multimaterial_plate, ordered_material_profile_ids, native_colour_tool_maps


class NativeMaterialPaletteTests(SimpleTestCase):
    def setUp(self):
        self.objects = [
            {"instance_id": "model-a", "material_slot": {
                "printer_id": "printer-1", "slot_id": "cfs-4", "slot_index": 3}},
            {"instance_id": "model-b", "material_slot": {
                "printer_id": "printer-1", "slot_id": "cfs-1", "slot_index": 0}},
        ]
        self.profiles = [
            SimpleNamespace(owner_id="user-1", engine="orcaslicer",
                            engine_version="2.4.2", kind="filament",
                            status="verified", name="PLA A"),
            SimpleNamespace(owner_id="user-1", engine="orcaslicer",
                            engine_version="2.4.2", kind="filament",
                            status="verified", name="PLA B"),
        ]
        self.payload = {
            "printer_id": "printer-1", "owner_id": "user-1",
            "engine": "orcaslicer", "engine_version": "2.4.2",
            "topology": "single_nozzle_changer",
            "tool_bindings": {"cfs-4": 1, "cfs-1": 0},
            "native_filament_profiles": self.profiles,
        }

    def resolve(self, profile):
        return json.dumps({
            "name": profile.name,
            "filament_diameter": ["1.75"],
        }).encode()

    def test_changer_preserves_explicit_palette_and_object_tool_order(self):
        data = resolve_native_material_palette(
            self.objects, **self.payload, resolver=self.resolve)
        self.assertEqual(data["native_tool_indices"], (1, 0))
        self.assertEqual([json.loads(b)["name"] for b in data["filament_profiles"]],
                         ["PLA A", "PLA B"])
        self.assertEqual(data["topology"], "single_nozzle_changer")
        self.assertEqual(len(data["routes"]), 2)

    def test_qualified_extended_palette_reaches_shared_3mf_without_unlocked_runtime(self):
        # A hypothetical version-qualified 19-tool profile set can be packed
        # by the common worker-neutral preflight. Current execution still uses
        # the default 16-tool limit and Anycubic 2.0.0.7 remains capped at four.
        profiles = [
            SimpleNamespace(owner_id="user-1", engine="orcaslicer",
                            engine_version="future-qualified", kind="filament",
                            status="verified", name="Filament %d" % index)
            for index in range(19)
        ]
        items = [
            ({"instance_id": "low", "material_slot": {
                "printer_id": "printer-1", "slot_id": "unit-0-bay-0", "slot_index": 0},
              "x_mm": -35, "y_mm": 0, "rotation_deg": 0,
              "scale_percent": 100}, fixture_stl()),
            ({"instance_id": "high", "material_slot": {
                "printer_id": "printer-1", "slot_id": "unit-4-bay-2", "slot_index": 2},
              "x_mm": 35, "y_mm": 0, "rotation_deg": 0,
              "scale_percent": 100}, fixture_stl()),
        ]
        bindings = {"unit-0-bay-0": 0, "unit-4-bay-2": 18}
        # Each of the 19 logical presets is explicitly identified; not every
        # loaded material must be deposited by this two-object fixture.
        bindings.update({"unused-%d" % index: index for index in range(1, 18)})
        inputs = {**self.payload, "engine_version": "future-qualified",
                  "tool_bindings": bindings, "native_filament_profiles": profiles}
        with self.assertRaises(MaterialRoutingError):
            prepare_multimaterial_plate(
                items, bed_width=220, bed_depth=220,
                **inputs, resolver=self.resolve)
        result = prepare_multimaterial_plate(
            items, bed_width=220, bed_depth=220,
            **inputs, resolver=self.resolve, maximum_tools=19)
        self.assertEqual(result["native_tool_indices"], (0, 18))
        self.assertEqual(result["expected_tools"], (0, 18))
        self.assertEqual(len(result["filament_profiles"]), 19)
        self.assertFalse(result["printer_submission_verified"])
        with zipfile.ZipFile(io.BytesIO(result["model_3mf"])) as package:
            config = ET.fromstring(package.read("Metadata/model_settings.config"))
        extruders = [
            field.get("value")
            for obj in config.findall("object")
            for field in obj.findall("metadata") if field.get("key") == "extruder"
        ]
        self.assertEqual(extruders, ["1", "19"])

    def test_painted_high_tool_requires_exact_qualified_capacity(self):
        printer = "11111111-1111-4111-8111-111111111111"
        slot_id = "unit-4-bay-2"
        objects = [{"instance_id": "painted", "colour_paint": {
            "version": 2, "signature": "1:abcdef12",
            "palette": [{
                "label": "Last native filament", "color": "#abcdef",
                "printer_id": printer, "slot_id": slot_id, "slot_index": 2,
            }],
            "regions": [{
                "slot": 0, "patches": [{"face": 0, "polygon": [
                    [0, 0, 0], [1, 0, 0], [0, 1, 0],
                ]}],
            }],
        }}]
        with self.assertRaisesRegex(MaterialRoutingError, "invalid native tool"):
            native_colour_tool_maps(
                objects, printer_id=printer, tool_bindings={slot_id: 18})
        self.assertEqual(
            native_colour_tool_maps(
                objects, printer_id=printer, tool_bindings={slot_id: 18},
                maximum_tools=19),
            ({0: 18},))
        for limit in (True, 1, 65, "19"):
            with self.subTest(limit=limit), self.assertRaises(MaterialRoutingError):
                native_colour_tool_maps(
                    objects, printer_id=printer, tool_bindings={slot_id: 18},
                    maximum_tools=limit)

    def test_independent_heads_use_the_same_native_palette(self):
        data = resolve_native_material_palette(
            self.objects, **{**self.payload, "topology": "independent_toolheads"},
            resolver=self.resolve)
        self.assertEqual(data["native_tool_indices"], (1, 0))

    def test_rejects_foreign_unknown_status_or_wrong_engine_profiles(self):
        cases = [
            {"status": "revoked"},
            {"owner_id": "someone-else"},
            {"engine": "crealityprint"},
            {"engine_version": "2.4.1"},
            {"kind": "process"},
        ]
        for mutation in cases:
            with self.subTest(mutation=mutation):
                changed = [SimpleNamespace(**vars(self.profiles[0])),
                           SimpleNamespace(**{**vars(self.profiles[1]), **mutation})]
                with self.assertRaises(MaterialRoutingError):
                    resolve_native_material_palette(
                        self.objects, **{**self.payload, "native_filament_profiles": changed},
                        resolver=self.resolve)

    def test_imported_candidates_resolve_by_original_native_content(self):
        candidates = [
            SimpleNamespace(**{**vars(profile), "status": "candidate"})
            for profile in self.profiles
        ]
        data = resolve_native_material_palette(
            self.objects, **{**self.payload, "native_filament_profiles": candidates},
            resolver=self.resolve,
        )
        self.assertEqual(data["expected_tools"], (0, 1))
        self.assertEqual(len(data["filament_profiles"]), 2)

    def test_rejects_missing_tool_profile_and_nonmatching_diameter(self):
        for bindings in ({"cfs-4": 3, "cfs-1": 0}, {"cfs-4": 0, "cfs-1": 0}):
            with self.subTest(bindings=bindings):
                with self.assertRaises(MaterialRoutingError):
                    resolve_native_material_palette(
                        self.objects, **{**self.payload, "tool_bindings": bindings},
                        resolver=self.resolve)
        def mismatched(profile):
            diameter = "2.85" if profile.name == "PLA B" else "1.75"
            return json.dumps({"filament_diameter": [diameter]}).encode()
        with self.assertRaisesRegex(MaterialRoutingError, "Mixed filament diameters"):
            resolve_native_material_palette(
                self.objects, **self.payload, resolver=mismatched)

    def test_rejects_invalid_native_filament_blob(self):
        for blob in (b"{}", b'{"filament_diameter":[false]}',
                     b'{"filament_diameter":["NaN"]}', b"[]", b"not json"):
            with self.subTest(blob=blob):
                with self.assertRaises(MaterialRoutingError):
                    resolve_native_material_palette(
                        self.objects, **self.payload, resolver=lambda profile: blob)

    def test_offline_multimaterial_preflight_preserves_native_slot_order(self):
        pairs = [
            ({**self.objects[0], "x_mm": -30, "y_mm": 0,
              "rotation_deg": 0, "scale_percent": 100}, fixture_stl()),
            ({**self.objects[1], "x_mm": 30, "y_mm": 0,
              "rotation_deg": 0, "scale_percent": 100}, fixture_stl()),
        ]
        result = prepare_multimaterial_plate(
            pairs, bed_width=220, bed_depth=220,
            **self.payload, resolver=self.resolve)
        self.assertEqual(result["native_tool_indices"], (1, 0))
        self.assertFalse(result["printer_submission_verified"])
        self.assertEqual(len(result["filament_profiles"]), 2)
        with zipfile.ZipFile(io.BytesIO(result["model_3mf"])) as archive:
            manifest = ET.fromstring(archive.read("Metadata/model_settings.config"))
        self.assertEqual([
            meta.attrib["value"]
            for object_ in manifest.findall("object")
            for meta in object_.findall("metadata")
            if meta.attrib["key"] == "extruder"
        ], ["2", "1"])

    def test_anycubic_painted_positive_modifier_keeps_both_native_tools_and_region(self):
        """Shared palette preparation must never discard a non-printing region.

        This is a source/transport candidate, not production slice admission.
        """
        from core.slicer_modifier_3mf import export_modifier_3mf_fixture
        from core.slicer_plate_3mf import _triangles, NS
        from core.slicer_native_support_paint import _fingerprint
        from core.tests.test_slicer_modifier_3mf import item as modifier_item
        printer = "11111111-1111-4111-8111-111111111111"
        raw = fixture_stl()
        triangles = list(_triangles(raw))
        extents = [
            (min(p[axis] for face in triangles for p in face),
             max(p[axis] for face in triangles for p in face))
            for axis in range(3)]
        origin = ((extents[0][0] + extents[0][1]) / 2,
                  (extents[1][0] + extents[1][1]) / 2, extents[2][0])
        local_triangles = [
            [tuple(point[axis] - origin[axis] for axis in range(3))
             for point in face] for face in triangles]
        model = modifier_item(infill=25)
        model["material_slot"] = {
            "printer_id": printer, "slot_id": "base", "slot_index": 0}
        model["colour_paint"] = {
            "version": 2, "signature": _fingerprint(local_triangles),
            "palette": [
                {"label": "Base", "color": "#7c7d7e",
                 "printer_id": printer, "slot_id": "base", "slot_index": 0},
                {"label": "Yellow", "color": "#fadd4d",
                 "printer_id": printer, "slot_id": "paint", "slot_index": 1},
            ],
            "regions": [{"slot": 1, "patches": [{
                "face": 0, "polygon": [list(point) for point in local_triangles[0]]
            }]}],
        }
        profiles = [
            SimpleNamespace(**{**vars(profile),
                               "engine": "anycubicslicernext",
                               "engine_version": "2.0.0.7"})
            for profile in self.profiles
        ]
        kw = {
            "printer_id": printer, "owner_id": "user-1",
            "engine": "anycubicslicernext", "engine_version": "2.0.0.7",
            "topology": "single_nozzle_changer",
            "tool_bindings": {"base": 0, "paint": 1},
            "native_filament_profiles": profiles,
        }
        prepared = prepare_multimaterial_plate(
            [(model, raw)], bed_width=220, bed_depth=220,
            **kw, resolver=self.resolve)
        self.assertEqual(prepared["expected_tools"], (0, 1))
        self.assertFalse(prepared["printer_submission_verified"])
        with zipfile.ZipFile(io.BytesIO(prepared["model_3mf"])) as package:
            root = ET.fromstring(package.read("3D/3dmodel.model"))
            config = ET.fromstring(package.read("Metadata/model_settings.config"))
        ns = "{" + NS + "}"
        self.assertEqual(len(root.findall(f"./{ns}build/{ns}item")), 1)
        parts = config.find("object").findall("part")
        self.assertEqual([part.get("subtype") for part in parts],
                         ["normal_part", "modifier_part"])
        resources = {obj.get("id"): obj for obj in root.findall(
            f"./{ns}resources/{ns}object")}
        painted = resources[parts[0].get("id")]
        modifier = resources[parts[1].get("id")]
        self.assertTrue(any(face.get("paint_color") == "8" for face in
                            painted.findall(f"./{ns}mesh/{ns}triangles/{ns}triangle")))
        self.assertFalse(any(face.get("paint_color") for face in
                             modifier.findall(f"./{ns}mesh/{ns}triangles/{ns}triangle")))
        self.assertEqual(
            [x.get("value") for x in parts[1].findall("metadata")
             if x.get("key") == "sparse_infill_density"], ["25.0%"])

    def test_anycubic_uses_common_versioned_palette_and_independent_source_models(self):
        profiles = [SimpleNamespace(**{**vars(profile),
                    "engine":"anycubicslicernext","engine_version":"2.0.0.7"})
                    for profile in self.profiles]
        settings = {**self.payload,"engine":"anycubicslicernext",
                    "engine_version":"2.0.0.7",
                    "native_filament_profiles":profiles}
        sources = [
            ({**self.objects[0],"x_mm":-30,"y_mm":0,
              "rotation_deg":0,"scale_percent":100},fixture_stl()),
            ({**self.objects[1],"x_mm":30,"y_mm":0,
              "rotation_deg":0,"scale_percent":100},fixture_stl()),
        ]
        result = prepare_multimaterial_plate(
            sources,bed_width=220,bed_depth=220,
            **settings,resolver=self.resolve)
        self.assertEqual(result["native_tool_indices"],(1,0))
        self.assertFalse(result["printer_submission_verified"])
        self.assertEqual(len(result["filament_profiles"]),2)
        with zipfile.ZipFile(io.BytesIO(result["model_3mf"])) as archive:
            manifest = ET.fromstring(archive.read("Metadata/model_settings.config"))
        assignments = [entry.get("value")
                       for object_ in manifest.findall("object")
                       for entry in object_.findall("metadata")
                       if entry.get("key") == "extruder"]
        self.assertEqual(assignments,["2","1"])

    def test_anycubic_painted_object_infill_roundtrips_as_second_object_only(self):
        """Proven native per-object density must survive the common 3MF exporter."""
        profiles = [
            SimpleNamespace(**{**vars(profile),
                               "engine": "anycubicslicernext",
                               "engine_version": "2.0.0.7"})
            for profile in self.profiles
        ]
        settings = {**self.payload, "engine": "anycubicslicernext",
                    "engine_version": "2.0.0.7",
                    "native_filament_profiles": profiles}
        sources = [
            ({**self.objects[0], "x_mm": -30, "y_mm": 0,
              "rotation_deg": 0, "scale_percent": 100}, fixture_stl()),
            ({**self.objects[1], "x_mm": 30, "y_mm": 0,
              "rotation_deg": 0, "scale_percent": 100,
              "process_overrides": {"sparse_infill_density": 55}},
             fixture_stl()),
        ]
        result = prepare_multimaterial_plate(
            sources, bed_width=220, bed_depth=220,
            **settings, resolver=self.resolve)
        with zipfile.ZipFile(io.BytesIO(result["model_3mf"])) as archive:
            manifest = ET.fromstring(archive.read("Metadata/model_settings.config"))
        objects = manifest.findall("object")
        self.assertEqual(len(objects), 2)
        self.assertEqual([
            row.get("value") for row in objects[0].findall("metadata")
            if row.get("key") == "sparse_infill_density"], [])
        densities = [
            row.get("value") for row in objects[1].findall("metadata")
            if row.get("key") == "sparse_infill_density"
        ]
        self.assertEqual(len(densities), 1)
        self.assertTrue(densities[0].endswith("%"))
        self.assertEqual(float(densities[0][:-1]), 55.0)
        self.assertEqual([
            row.get("value") for obj in objects
            for row in obj.findall("metadata")
            if row.get("key") == "extruder"], ["2", "1"])

    def test_elegoo_uses_shared_material_preset_order_and_native_3mf(self):
        # The engine-specific upstream preset stays Elegoo-owned; the
        # material-slot semantics are the common MakerVault routing contract.
        profiles = [
            SimpleNamespace(**{**vars(profile),
                               "engine": "elegooslicer",
                               "engine_version": "1.5.3.5"})
            for profile in self.profiles
        ]
        settings = {**self.payload, "engine": "elegooslicer",
                    "engine_version": "1.5.3.5",
                    "native_filament_profiles": profiles}
        pairs = [
            ({**self.objects[0], "x_mm": -30, "y_mm": 0,
              "rotation_deg": 0, "scale_percent": 100}, fixture_stl()),
            ({**self.objects[1], "x_mm": 30, "y_mm": 0,
              "rotation_deg": 0, "scale_percent": 100}, fixture_stl()),
        ]
        result = prepare_multimaterial_plate(
            pairs, bed_width=220, bed_depth=220,
            **settings, resolver=self.resolve)
        self.assertEqual(result["native_tool_indices"], (1, 0))
        self.assertEqual(result["expected_tools"], (0, 1))
        self.assertFalse(result["printer_submission_verified"])
        with zipfile.ZipFile(io.BytesIO(result["model_3mf"])) as archive:
            manifest = ET.fromstring(archive.read("Metadata/model_settings.config"))
        self.assertEqual([
            metadata.get("value") for obj in manifest.findall("object")
            for metadata in obj.findall("metadata")
            if metadata.get("key") == "extruder"
        ], ["2", "1"])
        wrong = SimpleNamespace(**{**vars(profiles[1]), "engine": "orcaslicer"})
        with self.assertRaises(MaterialRoutingError):
            resolve_native_material_palette(
                self.objects, **{**settings,
                                 "native_filament_profiles": [profiles[0], wrong]},
                resolver=self.resolve)

    def test_offline_multimaterial_preflight_requires_explicit_route(self):
        rows = [
            ({**self.objects[0], "x_mm": -30, "y_mm": 0,
              "rotation_deg": 0, "scale_percent": 100}, fixture_stl()),
            ({**self.objects[1], "x_mm": 30, "y_mm": 0,
              "rotation_deg": 0, "scale_percent": 100}, fixture_stl()),
        ]
        with self.assertRaisesRegex(MaterialRoutingError, "verified native tool mapping"):
            prepare_multimaterial_plate(
                rows, bed_width=220, bed_depth=220,
                **{**self.payload, "tool_bindings": {}}, resolver=self.resolve)


class OrderedMaterialProfileTests(SimpleTestCase):
    def setUp(self):
        self.bindings = [
            {"slot_id": "cfs-4", "tool_index": 1},
            {"slot_id": "cfs-1", "tool_index": 0},
        ]
        self.profiles = [
            {"slot_id": "cfs-4", "profile_id": "blue"},
            {"slot_id": "cfs-1", "profile_id": "red"},
        ]

    def test_tool_zero_is_not_necessarily_the_first_physical_slot(self):
        self.assertEqual(
            ordered_material_profile_ids(self.bindings, self.profiles,
                                         main_profile_id="red"),
            ("red", "blue"),
        )

    def test_invalid_and_ambiguous_tool_maps_fail_closed(self):
        cases = [
            ([{"slot_id": "cfs-4", "tool_index": 3}, self.bindings[1]], self.profiles),
            ([self.bindings[0], self.bindings[0]], self.profiles),
            ([{"slot_id": "cfs-4", "tool_index": True}, self.bindings[1]], self.profiles),
            (self.bindings, [self.profiles[0], self.profiles[0]]),
            (self.bindings, [self.profiles[0], {"slot_id": "unmapped", "profile_id": "red"}]),
        ]
        for bindings, profiles in cases:
            with self.subTest(bindings=bindings, profiles=profiles):
                with self.assertRaises(MaterialRoutingError):
                    ordered_material_profile_ids(bindings, profiles, main_profile_id="red")
        with self.assertRaisesRegex(MaterialRoutingError, "Logical tool 0"):
            ordered_material_profile_ids(self.bindings, self.profiles, main_profile_id="blue")

    def test_extended_native_ordering_is_explicitly_opt_in(self):
        # An approved future 19-material version may reuse the shared
        # ordering; existing engines still default to at most 16.
        bindings = [{"slot_id": "unit-%d:bay-%d" % divmod(i, 4),
                     "tool_index": i} for i in range(19)]
        profiles = [{"slot_id": row["slot_id"], "profile_id": "filament-%d" % i}
                    for i, row in enumerate(bindings)]
        with self.assertRaises(MaterialRoutingError):
            ordered_material_profile_ids(
                bindings, profiles, main_profile_id="filament-0")
        ordered = ordered_material_profile_ids(
            list(reversed(bindings)), list(reversed(profiles)),
            main_profile_id="filament-0", maximum_tools=19)
        self.assertEqual(ordered, tuple("filament-%d" % i for i in range(19)))
        for invalid in (True, 1, 65, "19"):
            with self.subTest(invalid=invalid), self.assertRaises(MaterialRoutingError):
                ordered_material_profile_ids(
                    bindings[:2], profiles[:2], main_profile_id="filament-0",
                    maximum_tools=invalid)
