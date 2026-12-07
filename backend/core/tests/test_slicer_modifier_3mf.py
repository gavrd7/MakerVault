"""Structural BBS-family modifier fixtures (not real-engine acceptance)."""
import io
import uuid
import zipfile
from defusedxml import ElementTree as ET
from django.test import SimpleTestCase

from core.slicer_approval import fixture_stl
from core.slicer_modifier_3mf import export_modifier_3mf_fixture
from core.slicer_plate_3mf import NS
from core.slicer_profiles import SlicerProfileError


def item(shape="box", *, x=0, y=0, z=5, infill=50):
    return {
        "instance_id": str(uuid.uuid4()), "asset_id": str(uuid.uuid4()),
        "x_mm": 0, "y_mm": 0, "rotation_deg": 0, "scale_percent": 100,
        "color": "#00aaff",
        "modifier_volumes": [{
            "id": str(uuid.uuid4()), "shape": shape,
            "width_mm": 7, "depth_mm": 7, "height_mm": 7,
            "x_mm": x, "y_mm": y, "z_mm": z,
            "settings": {"sparse_infill_density": infill},
        }],
    }


class NativeModifierProjectTests(SimpleTestCase):
    def test_modifier_is_nonprinting_child_with_native_metadata_for_each_shape(self):
        for shape in ("box", "cylinder", "sphere", "cone", "disc", "torus"):
            with self.subTest(shape=shape):
                output = export_modifier_3mf_fixture(
                    [(item(shape), fixture_stl())], bed_width=220, bed_depth=220)
                with zipfile.ZipFile(io.BytesIO(output)) as archive:
                    root = ET.fromstring(archive.read("3D/3dmodel.model"))
                    manifest = ET.fromstring(archive.read("Metadata/model_settings.config"))
                ns = "{" + NS + "}"
                build = root.findall(f"./{ns}build/{ns}item")
                self.assertEqual(len(build), 1, "Modifiers must never create plate items")
                parent = root.find(f"./{ns}resources/{ns}object[@id='1']")
                children = parent.findall(f"./{ns}components/{ns}component")
                self.assertEqual(len(children), 2)
                self.assertEqual(build[0].attrib["objectid"], "1")
                native_parts = manifest.findall("./object[@id='1']/part")
                self.assertEqual([p.attrib["subtype"] for p in native_parts],
                                 ["normal_part", "modifier_part"])
                modifier_id = children[1].attrib["objectid"]
                self.assertEqual(native_parts[1].attrib["id"], modifier_id)
                attrs = {m.attrib["key"]: m.attrib["value"]
                         for m in native_parts[1].findall("metadata")}
                self.assertEqual(attrs["sparse_infill_density"], "50.0%")
                mesh = root.find(f"./{ns}resources/{ns}object[@id='{modifier_id}']/{ns}mesh")
                self.assertIsNotNone(mesh)
                self.assertGreater(len(mesh.findall(f"./{ns}triangles/{ns}triangle")), 0)


    def test_anycubic_two_colour_positive_modifier_preserves_source_facet_and_region(self):
        """Research candidate: common editor model and modifier are not competing exports.

        2.0.0.7 native A/B proves two-colour painting plus contained positive
        infill has a regional effect, but production admission stays closed
        until the backend/worker output audit can verify both simultaneously.
        """
        from core.slicer_plate_3mf import _triangles
        from core.slicer_native_support_paint import _fingerprint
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
        triangle = triangles[0]
        parent = item(x=0, y=0, z=5, infill=25)
        parent["colour_paint"] = {
            "version": 2, "signature": _fingerprint(local_triangles),
            "palette": [
                {"label": "Base", "color": "#7c7d7e"},
                {"label": "Painted", "color": "#fadd4d"},
            ],
            "regions": [{"slot": 1, "patches": [{
                "face": 0, "polygon": [list(point) for point in local_triangles[0]],
            }]}],
        }
        result = export_modifier_3mf_fixture(
            [(parent, raw)], bed_width=220, bed_depth=220,
            native_tool_indices=(0,), native_colour_tools=({1: 1},))
        with zipfile.ZipFile(io.BytesIO(result)) as package:
            root = ET.fromstring(package.read("3D/3dmodel.model"))
            manifest = ET.fromstring(package.read("Metadata/model_settings.config"))
        ns = "{" + NS + "}"
        self.assertEqual(len(root.findall(f"./{ns}build/{ns}item")), 1)
        parts = manifest.findall("./object/part")
        self.assertEqual([part.get("subtype") for part in parts],
                         ["normal_part", "modifier_part"])
        self.assertEqual(
            [m.get("value") for m in parts[1].findall("metadata")
             if m.get("key") == "sparse_infill_density"], ["25.0%"])
        mesh_objects = root.findall(f"./{ns}resources/{ns}object")
        by_id = {node.get("id"): node for node in mesh_objects}
        base = by_id[parts[0].get("id")]
        region = by_id[parts[1].get("id")]
        painted_faces = base.findall(f"./{ns}mesh/{ns}triangles/{ns}triangle")
        self.assertTrue(any(face.get("paint_color") == "8" for face in painted_faces))
        self.assertFalse(any(
            face.get("paint_color") is not None
            for face in region.findall(f"./{ns}mesh/{ns}triangles/{ns}triangle")))
        # Exercise the actual worker's isolated candidate converter with
        # the bytes produced by MakerVault's shared editor/export pipeline.
        # No runtime submission flag is introduced by this contract test.
        from slicer_worker.anycubic_native_project import pack_anycubic_project
        printer = {"name": "Test machine", "printer_model": "Test model",
                   "printable_height": "250", "nozzle_diameter": ["0.4"],
                   "printable_area": ["0x0", "250x0", "250x250", "0x250"]}
        process = {"name": "Test process"}
        filaments = [
            {"name": "Material A", "filament_type": ["PLA"],
             "filament_diameter": ["1.75"], "filament_id": "PLA0",
             "filament_colour": ["#7C7D7E"]},
            {"name": "Material B", "filament_type": ["PLA"],
             "filament_diameter": ["1.75"], "filament_id": "PLA1",
             "filament_colour": ["#FADD4D"]},
        ]
        converted = pack_anycubic_project(
            result, printer, process, filaments, version="2.0.0.7",
            modifier_research=True, modifier_colour_research=True)
        with zipfile.ZipFile(io.BytesIO(converted)) as native:
            manifest = ET.fromstring(native.read("Metadata/model_settings.config"))
            self.assertEqual(
                [part.get("subtype") for part in
                 manifest.find("object").findall("part")],
                ["normal_part", "modifier_part"])
            self.assertIn("Metadata/project_settings.config", native.namelist())
        # Exercise the identical production geometry exporter with an actual
        # subtractive volume as well. The native CLI research probe proved
        # a painted cutout; these assertions protect the input transport.
        import copy
        negative_parent = copy.deepcopy(parent)
        negative_parent["modifier_volumes"][0]["kind"] = "negative"
        negative_parent["modifier_volumes"][0]["settings"] = {}
        negative_input = export_modifier_3mf_fixture(
            [(negative_parent, raw)], bed_width=220, bed_depth=220,
            native_tool_indices=(0,), native_colour_tools=({1: 1},))
        from slicer_worker.modifier_3mf_validation import validate_modifier_fixture_3mf
        self.assertTrue(validate_modifier_fixture_3mf(
            negative_input, allow_base_colour=True,
            allow_painted_negative_probe=True))
        from slicer_worker.runner import WorkerError
        with self.assertRaises(WorkerError):
            validate_modifier_fixture_3mf(
                negative_input, allow_base_colour=True)
        negative_native = pack_anycubic_project(
            negative_input, printer, process, filaments, version="2.0.0.7",
            modifier_research=True, modifier_colour_research=True,
            painted_negative_probe=True)
        with zipfile.ZipFile(io.BytesIO(negative_native)) as native:
            manifest = ET.fromstring(native.read("Metadata/model_settings.config"))
            self.assertEqual(
                [part.get("subtype") for part in
                 manifest.find("object").findall("part")],
                ["normal_part", "negative_part"])
            source = ET.fromstring(native.read(
                next(name for name in native.namelist()
                     if name.startswith("3D/Objects/"))))
            self.assertTrue(any(
                face.get("paint_color") == "8"
                for face in source.iter(f"{ns}triangle")))


    def test_modifier_respects_rotated_anisotropic_parent_and_bed_elevation(self):
        # A modifier follows the same local->bed transform as the preview,
        # never the parent's rotated world-space bounding-box midpoint.
        parent = item(x=3, y=4, z=6)
        parent.update({"x_mm": 10, "y_mm": -15, "z_mm": 2,
                       "rotation_deg": 90, "scale_xyz_percent": [200, 100, 50]})
        output = export_modifier_3mf_fixture(
            [(parent, fixture_stl())], bed_width=220, bed_depth=220)
        with zipfile.ZipFile(io.BytesIO(output)) as archive:
            root = ET.fromstring(archive.read("3D/3dmodel.model"))
        ns = "{" + NS + "}"
        child = root.find(f"./{ns}resources/{ns}object[@id='3']/{ns}mesh")
        self.assertIsNotNone(child)
        vertices = [
            tuple(float(row.attrib[axis]) for axis in ("x", "y", "z"))
            for row in child.findall(f"./{ns}vertices/{ns}vertex")
        ]
        centroid = tuple(sum(v[axis] for v in vertices) / len(vertices)
                         for axis in range(3))
        # X=(bed 110 + position 10) - local Y(4) * scaleY(1)
        # Y=(bed 110 + position -15) + local X(3) * scaleX(2)
        # Z=bed lift 2 + local Z(6) * scaleZ(.5)
        for actual, expected in zip(centroid, (116, 101, 5)):
            self.assertAlmostEqual(actual, expected, places=4)


    def test_world_modifier_ignores_parent_translation_rotation_and_scale(self):
        parent = item(x=0, y=0, z=5)
        modifier = parent["modifier_volumes"][0]
        modifier.update({
            "coordinate_space": "world",
            "rotation_xyz_deg": [0, 0, 90],
            "scale_xyz_percent": [200, 100, 50],
        })

        def child_vertices(item_value):
            output = export_modifier_3mf_fixture(
                [(item_value, fixture_stl())], bed_width=220, bed_depth=220)
            with zipfile.ZipFile(io.BytesIO(output)) as archive:
                root = ET.fromstring(archive.read("3D/3dmodel.model"))
            ns = "{" + NS + "}"
            mesh = root.find(f"./{ns}resources/{ns}object[@id='3']/{ns}mesh")
            return [tuple(float(node.attrib[k]) for k in ("x", "y", "z"))
                    for node in mesh.findall(f"./{ns}vertices/{ns}vertex")]

        original = child_vertices(parent)
        moved_parent = {**parent, "rotation_deg": 90,
                        "scale_xyz_percent": [150, 100, 100],
                        "x_mm": 1, "y_mm": 1}
        self.assertEqual(original, child_vertices(moved_parent))
        midpoint = [sum(point[i] for point in original) / len(original)
                    for i in range(3)]
        for coordinate, expected in zip(midpoint, (110, 110, 5)):
            self.assertAlmostEqual(coordinate, expected, places=3)
        ranges = [max(point[i] for point in original) -
                  min(point[i] for point in original) for i in range(3)]
        for actual, expected in zip(ranges, (7, 14, 3.5)):
            self.assertAlmostEqual(actual, expected, places=3)

    def test_single_printable_with_cylinder_modifier_and_two_cone_cutters(self):
        """Real-world PR196 geometry combination: all roles remain separate."""
        from core.slicer_creality_modifier_project import build_creality_modifier_native_project
        import json
        base = item(shape="cylinder", x=0, y=0, z=5)
        region = base["modifier_volumes"][0]
        region.update({"width_mm": 9, "depth_mm": 9, "height_mm": 8,
                       "coordinate_space": "world",
                       "x_mm": 0, "y_mm": 0, "z_mm": 5,
                       "rotation_xyz_deg": [0, 0, 0],
                       "scale_xyz_percent": [100, 100, 100]})
        negatives = []
        for dx in (0, 2):
            negatives.append({
                **region, "id": str(uuid.uuid4()), "shape": "cone",
                "x_mm": dx, "kind": "negative", "settings": {},
            })
        base["modifier_volumes"] = [region, *negatives]
        geometry = export_modifier_3mf_fixture(
            [(base, fixture_stl())], bed_width=220, bed_depth=220)
        with zipfile.ZipFile(io.BytesIO(geometry)) as package:
            manifest = ET.fromstring(package.read("Metadata/model_settings.config"))
        self.assertEqual([part.get("subtype") for part in manifest.findall("./object/part")],
                         ["normal_part", "modifier_part", "negative_part", "negative_part"])

        printer = json.dumps({"type": "machine", "name": "Creality K1",
                              "nozzle_diameter": ["0.4"]}).encode()
        process = json.dumps({"type": "process", "name": "0.20mm",
                              "enable_prime_tower": "0"}).encode()
        filament = json.dumps({"type": "filament", "name": "Generic PLA",
                               "filament_type": ["PLA"],
                               "filament_diameter": ["1.75"]}).encode()
        native = build_creality_modifier_native_project(
            geometry, printer=printer, process=process,
            filament=filament, version="7.3.1", bed_width=220,
            bed_depth=220, label=uuid.uuid4())
        from slicer_worker.creality_modifier_validation import validate_creality_modifier_project
        self.assertTrue(validate_creality_modifier_project(native))

    def test_non_intersecting_modifier_fails_closed(self):
        with self.assertRaisesRegex(SlicerProfileError, "does not intersect"):
            export_modifier_3mf_fixture(
                [(item(x=500), fixture_stl())], bed_width=220, bed_depth=220)

    def test_composite_printable_models_and_one_global_negative_volume(self):
        first = item(x=0, y=0, z=5)
        second = item(x=0, y=0, z=5)
        second["x_mm"] = 12
        first["modifier_volumes"][0].update({
            "kind": "negative", "settings": {},
            "coordinate_space": "world", "rotation_xyz_deg": [0, 0, 0],
            "scale_xyz_percent": [100, 100, 100],
            "width_mm": 38, "depth_mm": 18, "height_mm": 8,
        })
        second["modifier_volumes"] = []
        output = export_modifier_3mf_fixture(
            [(first, fixture_stl()), (second, fixture_stl())],
            bed_width=220, bed_depth=220)
        with zipfile.ZipFile(io.BytesIO(output)) as archive:
            root = ET.fromstring(archive.read("3D/3dmodel.model"))
            manifest = ET.fromstring(archive.read("Metadata/model_settings.config"))
        ns = "{" + NS + "}"
        self.assertEqual(len(root.findall(f"./{ns}build/{ns}item")), 1)
        self.assertEqual([part.attrib["subtype"] for part in
                          manifest.findall("./object/part")],
                         ["normal_part", "normal_part", "negative_part"])
        self.assertEqual(len(root.findall(f"./{ns}resources/{ns}object")), 4)
        self.assertEqual(len(root.findall(
            f"./{ns}resources/{ns}object[@id='1']/{ns}components/{ns}component")), 3)

    def test_composite_modifier_is_not_duplicated_per_printable_model(self):
        first = item(x=0, y=0, z=5)
        first["modifier_volumes"][0].update({
            "coordinate_space": "world", "rotation_xyz_deg": [0, 0, 0],
            "scale_xyz_percent": [100, 100, 100],
            "width_mm": 40,
        })
        second = item()
        second["x_mm"] = 10
        second["modifier_volumes"] = []
        output = export_modifier_3mf_fixture(
            [(first, fixture_stl()), (second, fixture_stl())],
            bed_width=220, bed_depth=220)
        with zipfile.ZipFile(io.BytesIO(output)) as archive:
            manifest = ET.fromstring(archive.read("Metadata/model_settings.config"))
        self.assertEqual(
            [part.get("subtype") for part in manifest.findall("./object/part")],
            ["normal_part", "normal_part", "modifier_part"])

    def test_unverified_modifier_is_never_silently_dropped_by_standard_export(self):
        from core.slicer_plate_3mf import build_plate_3mf
        with self.assertRaisesRegex(SlicerProfileError, "cannot discard"):
            build_plate_3mf(
                [(item(), fixture_stl())], bed_width=220, bed_depth=220)

    def test_normal_plate_without_modifiers_keeps_existing_path(self):
        from core.slicer_plate_3mf import build_plate_3mf
        plain = item()
        del plain["modifier_volumes"]
        data = build_plate_3mf([(plain, fixture_stl())],
                               bed_width=220, bed_depth=220)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            root = ET.fromstring(archive.read("3D/3dmodel.model"))
        ns = "{" + NS + "}"
        self.assertEqual(len(root.findall(f"./{ns}resources/{ns}object")), 1)
