"""The official-only CLI fixture must verify a real three-material plate.

This is an offline shape regression; success does not itself constitute a
publisher-binary run or any physical ACE feeder verification.
"""
import io
from pathlib import Path
import runpy
import sys
from unittest import TestCase
from unittest.mock import patch
import zipfile
from xml.etree import ElementTree as ET

from slicer_worker.three_mf_validation import validate_worker_3mf


class AnycubicThreeFourMaterialFixtureTests(TestCase):
    def project_builder(self):
        script = Path(__file__).resolve().parents[2] / "scripts"
        with patch.object(sys, "path", [str(script), *sys.path]):
            return runpy.run_path(str(script / "probe_anycubic_kobra_x_3mf.py"))[
                "project_four_tools"]

    def test_exact_three_and_four_tool_fixture_shapes(self):
        builder = self.project_builder()
        core = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
        for count in (2, 3, 4):
            with self.subTest(count=count):
                project = builder(count)
                self.assertTrue(validate_worker_3mf(
                    project, native_tool_count=count))
                with zipfile.ZipFile(io.BytesIO(project)) as archive:
                    model = ET.fromstring(archive.read("3D/3dmodel.model"))
                    manifest = ET.fromstring(
                        archive.read("Metadata/model_settings.config"))
                self.assertEqual(len(model.findall(
                    "./" + core + "resources/" + core + "object")), count)
                self.assertEqual(len(model.findall(
                    "./" + core + "build/" + core + "item")), count)
                self.assertEqual(
                    [o.find("metadata[@key='extruder']").get("value")
                     for o in manifest.findall("object")],
                    [str(i) for i in range(1, count + 1)])
                self.assertEqual(len(manifest.find("plate").findall(
                    "model_instance")), count)

    def test_four_colour_native_project_keeps_all_painted_tools_and_semantics(self):
        script = Path(__file__).resolve().parents[2] / "scripts"
        with patch.object(sys, "path", [str(script), *sys.path]):
            project = runpy.run_path(str(script / "probe_anycubic_kobra_x_3mf.py"))[
                "four_colour_painted_cube_project"]
        for combined in (False, True):
            with self.subTest(combined=combined):
                source = project(combined=combined)
                self.assertTrue(validate_worker_3mf(
                    source, native_tool_count=4, allow_anycubic_semantics=True))
                with zipfile.ZipFile(io.BytesIO(source)) as archive:
                    model = ET.fromstring(archive.read("3D/3dmodel.model"))
                    metadata = archive.namelist()
                    faces = list(model.iter(
                        "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}triangle"))
                    states = {face.get("paint_color") for face in faces
                              if face.get("paint_color") is not None}
                    self.assertEqual(states, {"8", "0C", "1C"})
                    if combined:
                        self.assertIn("Metadata/layer_config_ranges.xml", metadata)
                        self.assertTrue(any(face.get("paint_seam") == "4"
                                            for face in faces))
                        self.assertTrue(any(face.get("paint_supports") == "4"
                                            for face in faces))
                        self.assertTrue(any(face.get("paint_fuzzy_skin") == "4"
                                            for face in faces))
                    else:
                        self.assertNotIn("Metadata/layer_config_ranges.xml", metadata)

    def test_two_model_four_tool_support_proof_is_only_mask_differential(self):
        script = Path(__file__).resolve().parents[2] / "scripts"
        with patch.object(sys, "path", [str(script), *sys.path]):
            build = runpy.run_path(str(script / "probe_anycubic_kobra_x_3mf.py"))[
                "two_painted_support_models_project"]
        tag = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
        geometry_without_support = []
        for enforcer, second_enforcer in ((False, False), (True, False),
                                         (False, True), (True, True)):
            with self.subTest(enforcer=enforcer, second_enforcer=second_enforcer):
                source = build(enforcer=enforcer, second_enforcer=second_enforcer)
                self.assertTrue(validate_worker_3mf(
                    source, native_tool_count=4, allow_anycubic_semantics=True))
                with zipfile.ZipFile(io.BytesIO(source)) as archive:
                    model = ET.fromstring(archive.read("3D/3dmodel.model"))
                    settings = ET.fromstring(
                        archive.read("Metadata/model_settings.config"))
                objects = model.findall("./" + tag + "resources/" + tag + "object")
                self.assertEqual(len(objects), 2)
                self.assertEqual(
                    [o.find("metadata[@key='extruder']").get("value")
                     for o in settings.findall("object")], ["1", "3"])
                self.assertEqual(len(settings.find("plate").findall("model_instance")), 2)
                triangle_lists = [list(o.iter(tag + "triangle")) for o in objects]
                self.assertEqual(
                    any(f.get("paint_supports") == "4" for f in triangle_lists[0]),
                    enforcer)
                self.assertEqual(any(
                    f.get("paint_supports") == "4"
                    for f in triangle_lists[1]), second_enforcer)
                self.assertTrue(any(f.get("paint_color") == "1C"
                                    for f in triangle_lists[1]))
                for obj in objects:
                    for face in obj.iter(tag + "triangle"):
                        face.attrib.pop("paint_supports", None)
                geometry_without_support.append(ET.tostring(model))
        self.assertTrue(all(raw == geometry_without_support[0]
                            for raw in geometry_without_support))
        with self.assertRaises(ValueError):
            build(enforcer="true")
        with self.assertRaises(ValueError):
            build(enforcer=True, second_enforcer=1)
        right_only = build(enforcer=False, second_enforcer=True)
        self.assertTrue(validate_worker_3mf(
            right_only, native_tool_count=4, allow_anycubic_semantics=True))
        with zipfile.ZipFile(io.BytesIO(right_only)) as package:
            root = ET.fromstring(package.read("3D/3dmodel.model"))
        models = root.findall("./" + tag + "resources/" + tag + "object")
        self.assertEqual(len(models), 2)
        self.assertFalse(any(face.get("paint_supports") is not None
                             for face in models[0].iter(tag + "triangle")))
        self.assertTrue(any(face.get("paint_supports") == "4"
                            for face in models[1].iter(tag + "triangle")))

    def test_five_to_eight_tool_probe_uses_distinct_native_material_identity(self):
        script = Path(__file__).resolve().parents[2] / "scripts"
        with patch.object(sys, "path", [str(script), *sys.path]):
            namespace = runpy.run_path(str(script / "probe_anycubic_kobra_x_3mf.py"))
        make = namespace["virtual_tool_probe_preset"]
        original = {"name": "Anycubic PLA", "filament_type": ["PLA"],
                    "filament_colour": ["#F2754E"], "filament_id": ["PLA"],
                    "filament_diameter": ["1.75"]}
        with patch.dict(make.__globals__, {
            "resolved_test_preset": lambda source: dict(source)}):
            rows = [make(original, i) for i in range(16)]
        self.assertEqual(len({row["name"] for row in rows}), 16)
        self.assertEqual(len({row["filament_colour"][0] for row in rows}), 16)
        self.assertEqual([row["filament_id"] for row in rows],
                         [["PLA"]] * 16)
        self.assertEqual(original["filament_colour"], ["#F2754E"])
        for value in (-1, 16, True, "0"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                make(original, value)

    def test_other_counts_are_not_accidentally_accepted_as_qualified(self):
        builder = self.project_builder()
        for count in (0, 1, 5, 8, True, None, "4"):
            with self.subTest(count=count), self.assertRaises(ValueError):
                builder(count)

    def test_support_blocker_fixture_preserves_geometry_and_colour_paint(self):
        script = Path(__file__).resolve().parents[2] / "scripts"
        with patch.object(sys, "path", [str(script), *sys.path]):
            builder = runpy.run_path(str(script / "probe_anycubic_kobra_x_3mf.py"))[
                "support_blocker_project"]
        core = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
        baseline = None
        for mode, expected in (("enforced", {"4"}), ("auto", set()),
                               ("blocked", {"8"}), ("mixed", {"4", "8"})):
            with self.subTest(mode=mode):
                source = builder(mode)
                self.assertTrue(validate_worker_3mf(
                    source, native_tool_count=2, allow_anycubic_semantics=True))
                with zipfile.ZipFile(io.BytesIO(source)) as archive:
                    model = ET.fromstring(archive.read("3D/3dmodel.model"))
                faces = list(model.iter(core + "triangle"))
                self.assertEqual({f.get("paint_supports") for f in faces
                                  if f.get("paint_supports") is not None}, expected)
                for face in faces:
                    face.attrib.pop("paint_supports", None)
                geometry = ET.tostring(model)
                if baseline is None:
                    baseline = geometry
                else:
                    self.assertEqual(geometry, baseline)
        with self.assertRaises(ValueError):
            builder("unknown")

    def test_support_wing_audit_clips_crossing_extrusion(self):
        script = Path(__file__).resolve().parents[2] / "scripts"
        with patch.object(sys, "path", [str(script), *sys.path]):
            measure = runpy.run_path(str(script / "probe_anycubic_kobra_x_3mf.py"))[
                "_support_segment_in_box"]
        self.assertAlmostEqual(measure((50, 110, 5), (100, 110, 5),
                                       60, 70, 100, 120), 10.0)
        self.assertAlmostEqual(measure((65, 90, 5), (65, 130, 5),
                                       60, 70, 100, 120), 20.0)
        self.assertEqual(measure((50, 90, 5), (55, 90, 5),
                                 60, 70, 100, 120), 0.0)

    def test_enforcer_blocker_and_mixed_seam_fixture_states(self):
        script = Path(__file__).resolve().parents[2] / "scripts"
        with patch.object(sys, "path", [str(script), *sys.path]):
            fixture = runpy.run_path(str(script / "probe_anycubic_kobra_x_3mf.py"))[
                "seam_mask_project"]
        tag = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}triangle"
        for mode, right, left in (("enforcer", "4", None),
                                  ("blocker", "8", None),
                                  ("mixed", "8", "4")):
            with self.subTest(mode=mode):
                source = fixture(mode)
                self.assertTrue(validate_worker_3mf(
                    source, native_tool_count=2, allow_anycubic_semantics=True))
                with zipfile.ZipFile(io.BytesIO(source)) as archive:
                    root = ET.fromstring(archive.read("3D/3dmodel.model"))
                faces = list(root.iter(tag))
                self.assertEqual([faces[i].get("paint_seam") for i in (6, 7)],
                                 [right, right])
                self.assertEqual([faces[i].get("paint_seam") for i in (10, 11)],
                                 [left, left])
        with self.assertRaises(ValueError):
            fixture("arbitrary")

    def test_painted_two_model_infill_override_affects_only_second_object_metadata(self):
        script = Path(__file__).resolve().parents[2] / "scripts"
        with patch.object(sys, "path", [str(script), *sys.path]):
            create = runpy.run_path(str(script / "probe_anycubic_kobra_x_3mf.py"))[
                "multi_painted_object_density_project"]
        geometry = None
        for density in ("15%", "55%"):
            with self.subTest(density=density):
                source = create(density)
                self.assertTrue(validate_worker_3mf(
                    source, native_tool_count=4,
                    allow_anycubic_semantics=True))
                with zipfile.ZipFile(io.BytesIO(source)) as archive:
                    model = archive.read("3D/3dmodel.model")
                    config = ET.fromstring(
                        archive.read("Metadata/model_settings.config"))
                self.assertIsNone(config.find(
                    "object[@id='1']/metadata[@key='sparse_infill_density']"))
                second = config.find(
                    "object[@id='2']/metadata[@key='sparse_infill_density']")
                self.assertIsNotNone(second)
                self.assertEqual(second.get("value"), density)
                if geometry is None:
                    geometry = model
                else:
                    self.assertEqual(model, geometry)
        with self.assertRaises(ValueError):
            create("900%")
