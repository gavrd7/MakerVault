"""Structural regression tests for Anycubic's internal project adapter."""
import io
import json
import unittest
import zipfile
from xml.etree import ElementTree as ET

from slicer_worker.anycubic_native_project import pack_anycubic_project
from slicer_worker.runner import WorkerError

NS = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"


def fixture(*, painted=False):
    root = ET.Element(NS + "model", {"unit": "millimeter"})
    resources = ET.SubElement(root, NS + "resources")
    build = ET.SubElement(root, NS + "build")
    config = ET.Element("config")
    plate = ET.Element("plate")
    ET.SubElement(plate, "metadata", {"key": "plater_id", "value": "1"})
    for i in ((1,) if painted else (1, 2)):
        ident = str(i)
        obj = ET.SubElement(resources, NS + "object", {"id": ident, "type": "model"})
        mesh = ET.SubElement(obj, NS + "mesh")
        verts = ET.SubElement(mesh, NS + "vertices")
        for x, y, z in ((0,0,0),(10,0,0),(0,10,0),(0,0,10)):
            ET.SubElement(verts, NS + "vertex", dict(zip(("x","y","z"), map(str,(x,y,z)))))
        faces = ET.SubElement(mesh, NS + "triangles")
        for index, face in enumerate(((0,2,1),(0,1,3),(1,2,3),(2,0,3))):
            attrs = dict(zip(("v1","v2","v3"),map(str,face)))
            if painted and index >= 2:
                attrs["paint_color"] = "8"
            ET.SubElement(faces, NS + "triangle", attrs)
        ET.SubElement(build, NS + "item", {"objectid":ident,"transform":f"1 0 0 0 1 0 0 0 1 {40*i} 100 0"})
        options = ET.SubElement(config,"object",{"id":ident})
        ET.SubElement(options,"metadata",{"key":"extruder","value":ident})
        instance = ET.SubElement(plate,"model_instance")
        for key,value in (("object_id",ident),("instance_id","0"),("identify_id",ident)):
            ET.SubElement(instance,"metadata",{"key":key,"value":value})
    config.append(plate)
    out = io.BytesIO()
    with zipfile.ZipFile(out,"w",compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("3D/3dmodel.model",ET.tostring(root))
        archive.writestr("Metadata/model_settings.config",ET.tostring(config))
        archive.writestr("[Content_Types].xml",'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
        archive.writestr("_rels/.rels",'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
    return out.getvalue()


class AnycubicNativeProjectTests(unittest.TestCase):
    def setUp(self):
        self.printer = {"name":"Test machine","printer_model":"Test model",
                        "printable_height":"250","printable_area":["0x0","250x0","250x250","0x250"],
                        "nozzle_diameter":["0.4"]}
        self.process = {"name":"Test process"}
        self.filaments = [{"name":f"Material {i}","filament_type":["PLA"],
                          "filament_diameter":["1.75"],"filament_id":f"PLA{i}",
                          "filament_colour":[c]} for i,c in enumerate(("#123456","#ABCDEF"))]

    def convert(self, source, version="2.0.0.7"):
        return pack_anycubic_project(source,self.printer,self.process,self.filaments,version=version)

    def test_research_only_project_flush_matrix_placement(self):
        """A project metadata A/B must never silently affect production."""
        source = fixture()
        process = {**self.process, "flush_volumes_matrix": [
            "0", "80", "260", "0"]}
        standard = pack_anycubic_project(
            source, self.printer, process, self.filaments, version="2.0.0.7")
        research = pack_anycubic_project(
            source, self.printer, process, self.filaments,
            version="2.0.0.7", flush_matrix_research=True)
        with zipfile.ZipFile(io.BytesIO(standard)) as archive:
            settings = json.loads(archive.read("Metadata/project_settings.config"))
            self.assertNotIn("flush_volumes_matrix", settings)
        with zipfile.ZipFile(io.BytesIO(research)) as archive:
            settings = json.loads(archive.read("Metadata/project_settings.config"))
            self.assertEqual(settings["flush_volumes_matrix"],
                             [0.0, 80.0, 260.0, 0.0])
        self.assertEqual(settings["filament_colour"], ["#123456", "#ABCDEF"])
        for matrix in ([0, 80], [1, 80, 260, 0],
                       [0, -20, 260, 0], [0, "nan", 260, 0],
                       [0, 900, 260, 0], [0, True, 260, 0]):
            with self.subTest(matrix=matrix), self.assertRaises(WorkerError):
                pack_anycubic_project(
                    source, self.printer,
                    {**self.process, "flush_volumes_matrix": matrix},
                    self.filaments, version="2.0.0.7",
                    flush_matrix_research=True)

    def test_native_project_preserves_placement_and_palette(self):
        source = fixture()
        converted = self.convert(source, version="2.0.0.8")
        with zipfile.ZipFile(io.BytesIO(converted)) as archive:
            settings = json.loads(archive.read("Metadata/project_settings.config"))
            self.assertEqual(settings["filament_colour"],["#123456","#ABCDEF"])
            self.assertEqual(settings["version"],"2.0.0.8")
            self.assertEqual(settings["filament_settings_id"],["Material 0","Material 1"])
            self.assertEqual(settings["printer_model"],"Test model")
            root = ET.fromstring(archive.read("3D/3dmodel.model"))
            items = root.findall("./"+NS+"build/"+NS+"item")
            self.assertEqual([i.get("transform") for i in items],
                             ["1 0 0 0 1 0 0 0 1 40 100 0","1 0 0 0 1 0 0 0 1 80 100 0"])
            config = ET.fromstring(archive.read("Metadata/model_settings.config"))
            self.assertEqual([o.find("metadata[@key='extruder']").get("value") for o in config.findall("object")],["1","2"])
            self.assertEqual(len([n for n in archive.namelist() if n.startswith("3D/Objects/")]),2)

    def test_second_object_infill_survives_into_native_component_config(self):
        """The official project adapter must retain model-local density."""
        with zipfile.ZipFile(io.BytesIO(fixture())) as original:
            members = {name: original.read(name) for name in original.namelist()}
        config = ET.fromstring(members["Metadata/model_settings.config"])
        first, second = config.findall("object")
        ET.SubElement(second, "metadata", {
            "key": "sparse_infill_density", "value": "55%"})
        members["Metadata/model_settings.config"] = ET.tostring(config)
        source = io.BytesIO()
        with zipfile.ZipFile(source, "w", zipfile.ZIP_DEFLATED) as output:
            for name, value in members.items():
                output.writestr(name, value)
        converted = self.convert(source.getvalue())
        with zipfile.ZipFile(io.BytesIO(converted)) as archive:
            native = ET.fromstring(archive.read("Metadata/model_settings.config"))
        objects = native.findall("object")
        self.assertEqual(len(objects), 2)
        self.assertIsNone(objects[0].find("metadata[@key='sparse_infill_density']"))
        self.assertEqual(
            objects[1].find("metadata[@key='sparse_infill_density']").get("value"),
            "55%")
        self.assertEqual([
            obj.find("metadata[@key='extruder']").get("value")
            for obj in objects], ["1", "2"])

    def test_three_and_four_material_project_preserves_each_tool_and_mesh(self):
        """Schema parity: all colours reach the native component project.

        This proves structural mapping only; actual Anycubic CLI toolpaths
        remain subject to the independent official-binary acceptance suite.
        """
        for total in (3, 4):
            with self.subTest(total=total):
                source = fixture()
                with zipfile.ZipFile(io.BytesIO(source)) as archive:
                    members = {name: archive.read(name) for name in archive.namelist()}
                model = ET.fromstring(members["3D/3dmodel.model"])
                resources = model.find(NS + "resources")
                build = model.find(NS + "build")
                config = ET.fromstring(members["Metadata/model_settings.config"])
                plate = config.find("plate")
                template = resources.findall(NS + "object")[0]
                for index in range(3, total + 1):
                    import copy
                    obj = copy.deepcopy(template)
                    obj.set("id", str(index))
                    resources.append(obj)
                    ET.SubElement(build, NS + "item", {
                        "objectid": str(index),
                        "transform": "1 0 0 0 1 0 0 0 1 %d 100 0" % (40*index),
                    })
                    options = ET.Element("object", {"id": str(index)})
                    config.insert(len(config)-1, options)  # Final plate must remain last.
                    ET.SubElement(options, "metadata", {
                        "key": "extruder", "value": str(index),
                    })
                    instance = ET.SubElement(plate, "model_instance")
                    for key, value in (("object_id", str(index)),
                                       ("instance_id", "0"),
                                       ("identify_id", str(index))):
                        ET.SubElement(instance, "metadata", {
                            "key": key, "value": value,
                        })
                members["3D/3dmodel.model"] = ET.tostring(model)
                members["Metadata/model_settings.config"] = ET.tostring(config)
                source_file = io.BytesIO()
                with zipfile.ZipFile(source_file, "w", zipfile.ZIP_DEFLATED) as archive:
                    for name, data in members.items():
                        archive.writestr(name, data)
                colours = ("#123456", "#ABCDEF", "#19AF37", "#EFAC12")
                palette = [dict(self.filaments[index]) if index < 2 else {
                    "name": "Material %s" % index, "filament_type": ["PLA"],
                    "filament_diameter": ["1.75"], "filament_id": "PLA%s" % index,
                    "filament_colour": [colours[index]],
                } for index in range(total)]
                converted = pack_anycubic_project(
                    source_file.getvalue(), self.printer, self.process,
                    palette, version="2.0.0.7", semantic_research=True)
                with zipfile.ZipFile(io.BytesIO(converted)) as archive:
                    project = json.loads(archive.read("Metadata/project_settings.config"))
                    self.assertEqual(project["filament_colour"], list(colours[:total]))
                    self.assertEqual(len(project["filament_settings_id"]), total)
                    config_out = ET.fromstring(archive.read("Metadata/model_settings.config"))
                    self.assertEqual([
                        obj.find("metadata[@key='extruder']").get("value")
                        for obj in config_out.findall("object")
                    ], [str(index) for index in range(1, total + 1)])
                    self.assertEqual(len([
                        name for name in archive.namelist()
                        if name.startswith("3D/Objects/")
                    ]), total)

    def test_four_tool_combined_colour_and_semantic_facets_preserve_exact_states(self):
        """Do not drop native seam/support/fuzzy masks while copying colour paint."""
        source = fixture(painted=True)
        with zipfile.ZipFile(io.BytesIO(source)) as archive:
            members = {name: archive.read(name) for name in archive.namelist()}
        model = ET.fromstring(members["3D/3dmodel.model"])
        triangles = list(model.iter(NS + "triangle"))
        triangles[0].set("paint_color", "0C")
        triangles[0].set("paint_seam", "4")
        triangles[1].set("paint_color", "1C")
        triangles[1].set("paint_supports", "8")
        triangles[2].set("paint_fuzzy_skin", "4")
        members["3D/3dmodel.model"] = ET.tostring(model)
        members["Metadata/layer_config_ranges.xml"] = (
            b'<objects><object id="1">'
            b'<range min_z="0" max_z="5"><option opt_key="layer_height">0.10</option></range>'
            b'<range min_z="5" max_z="10"><option opt_key="layer_height">0.20</option></range>'
            b'</object></objects>')
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data in members.items():
                archive.writestr(name, data)
        colours = ("#123456", "#ABCDEF", "#19AF37", "#EFAC12")
        palette = [dict(self.filaments[i]) if i < 2 else {
            "name": "Material %s" % i, "filament_type": ["PLA"],
            "filament_diameter": ["1.75"], "filament_id": "PLA%s" % i,
            "filament_colour": [colours[i]],
        } for i in range(4)]
        converted = pack_anycubic_project(
            stream.getvalue(), self.printer, self.process, palette,
            version="2.0.0.7", semantic_research=True)
        with zipfile.ZipFile(io.BytesIO(converted)) as archive:
            members = [name for name in archive.namelist()
                       if name.startswith("3D/Objects/")]
            self.assertEqual(len(members), 1)
            native = ET.fromstring(archive.read(members[0]))
            faces = list(native.iter(NS + "triangle"))
            self.assertEqual([face.get("paint_color") for face in faces],
                             ["0C", "1C", "8", "8"])
            self.assertEqual(faces[0].get("paint_seam"), "4")
            self.assertEqual(faces[1].get("paint_supports"), "8")
            self.assertEqual(faces[2].get("paint_fuzzy_skin"), "4")
            self.assertEqual(json.loads(
                archive.read("Metadata/project_settings.config")
            )["filament_colour"], list(colours))
            ranges = ET.fromstring(archive.read("Metadata/layer_config_ranges.xml"))
            self.assertEqual([item.get("id") for item in ranges], ["1"])
            self.assertEqual([node.text for node in ranges.iter("option")],
                             ["0.10", "0.20"])

    def test_two_models_three_tools_combined_paint_and_layer_ranges(self):
        """Keep model-local paint and layers distinct from a third tool model."""
        with zipfile.ZipFile(io.BytesIO(fixture())) as archive:
            members = {name: archive.read(name) for name in archive.namelist()}
        model = ET.fromstring(members["3D/3dmodel.model"])
        first = model.find("./" + NS + "resources/" + NS + "object[@id='1']")
        faces = list(first.iter(NS + "triangle"))
        faces[2].set("paint_color", "8")
        faces[2].set("paint_seam", "4")
        faces[3].set("paint_supports", "8")
        config = ET.fromstring(members["Metadata/model_settings.config"])
        second = config.find("object[@id='2']/metadata[@key='extruder']")
        second.set("value", "3")
        members["3D/3dmodel.model"] = ET.tostring(model)
        members["Metadata/model_settings.config"] = ET.tostring(config)
        members["Metadata/layer_config_ranges.xml"] = (
            b'<objects><object id="1">'
            b'<range min_z="0" max_z="10">'
            b'<option opt_key="layer_height">0.20</option>'
            b'</range></object></objects>')
        src = io.BytesIO()
        with zipfile.ZipFile(src, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in members.items():
                archive.writestr(name, data)
        palette = [
            self.filaments[0], self.filaments[1], {
                "name": "Third", "filament_type": ["PLA"],
                "filament_diameter": ["1.75"], "filament_id": "PLA3",
                "filament_colour": ["#456789"]},
        ]
        output = pack_anycubic_project(
            src.getvalue(), self.printer, self.process, palette,
            version="2.0.0.7", semantic_research=True)
        with zipfile.ZipFile(io.BytesIO(output)) as archive:
            config = ET.fromstring(archive.read("Metadata/model_settings.config"))
            self.assertEqual(
                [item.find("metadata[@key='extruder']").get("value")
                 for item in config.findall("object")], ["1", "3"])
            members = sorted(name for name in archive.namelist()
                             if name.startswith("3D/Objects/"))
            self.assertEqual(len(members), 2)
            first = ET.fromstring(archive.read(members[0]))
            annotated = list(first.iter(NS + "triangle"))
            self.assertTrue(any(face.get("paint_color") == "8"
                                and face.get("paint_seam") == "4"
                                for face in annotated))
            self.assertTrue(any(face.get("paint_supports") == "8"
                                for face in annotated))
            layers = ET.fromstring(archive.read("Metadata/layer_config_ranges.xml"))
            self.assertEqual([item.get("id") for item in layers], ["1"])
            self.assertEqual(json.loads(
                archive.read("Metadata/project_settings.config")
            )["filament_colour"], ["#123456", "#ABCDEF", "#456789"])

    def test_external_archive_cannot_be_resubmitted(self):
        with self.assertRaises(WorkerError):
            self.convert(self.convert(fixture()))

    def test_invalid_version_refused(self):
        with self.assertRaises(WorkerError):
            self.convert(fixture(),version="../unexpected")

    def test_untrusted_archive_member_refused(self):
        data = io.BytesIO(fixture())
        with zipfile.ZipFile(data,"a") as archive:
            archive.writestr("../unexpected","bad")
        with self.assertRaises(WorkerError):
            self.convert(data.getvalue())

    def test_painted_facets_preserve_native_second_material(self):
        with zipfile.ZipFile(io.BytesIO(self.convert(fixture(painted=True)))) as archive:
            member = next(n for n in archive.namelist() if n.startswith("3D/Objects/"))
            root = ET.fromstring(archive.read(member))
            self.assertEqual([f.get("paint_color") for f in root.iter(NS+"triangle")],
                             [None,None,"8","8"])

    def test_native_positive_and_negative_volumes_remain_nonprinting(self):
        from slicer_worker.tests.test_modifier_3mf_validation import fixture as region_fixture
        from slicer_worker.tests.test_modifier_3mf_validation import composite_fixture
        for source, expected in ((region_fixture(), ["normal_part", "modifier_part"]),
                                 (composite_fixture(negative=True),
                                  ["normal_part", "normal_part", "negative_part"])):
            with self.subTest(expected=expected):
                converted = pack_anycubic_project(
                    source, self.printer, self.process, self.filaments[:1],
                    version="2.0.0.7", modifier_research=True)
                with zipfile.ZipFile(io.BytesIO(converted)) as archive:
                    config = ET.fromstring(archive.read("Metadata/model_settings.config"))
                    parts = config.find("object").findall("part")
                    self.assertEqual([part.get("subtype") for part in parts], expected)
                    self.assertEqual(len([n for n in archive.namelist()
                                          if n.startswith("3D/Objects/")]), len(expected))
                    self.assertEqual(len(ET.fromstring(
                        archive.read("3D/3dmodel.model")).findall(
                            "./"+NS+"build/"+NS+"item")), 1)
                    for part in parts:
                        if part.get("subtype") == "modifier_part":
                            values = {entry.get("key"):entry.get("value") for entry in part.findall("metadata")}
                            self.assertEqual(values.get("sparse_infill_density"), "50%")
                        if part.get("subtype") == "negative_part":
                            self.assertFalse(any(entry.get("key") in
                                ("wall_loops","sparse_infill_density") for entry in part.findall("metadata")))

    def test_seam_paint_is_preserved_in_modifier_combinations(self):
        from slicer_worker.tests.test_modifier_3mf_validation import ElegooPaintedPositiveModifierContractTests
        source = ElegooPaintedPositiveModifierContractTests.seam_project()
        with self.assertRaises(WorkerError):
            pack_anycubic_project(source, self.printer, self.process, self.filaments[:1],
                                  version="2.0.0.7", modifier_research=True)
        converted = pack_anycubic_project(
            source, self.printer, self.process, self.filaments[:1],
            version="2.0.0.7", modifier_research=True, region_seam_research=True)
        with zipfile.ZipFile(io.BytesIO(converted)) as archive:
            parts = sorted(n for n in archive.namelist() if n.startswith("3D/Objects/"))
            self.assertEqual(len(parts), 2)
            annotated = [any(t.get("paint_seam") == "4" for t in
                             ET.fromstring(archive.read(name)).iter(NS+"triangle"))
                         for name in parts]
            self.assertEqual(annotated, [True, False])

    def test_out_of_bed_modifier_has_actionable_error_without_repositioning(self):
        from slicer_worker.tests.test_modifier_3mf_validation import fixture as region_fixture
        source = region_fixture()
        with zipfile.ZipFile(io.BytesIO(source)) as archive:
            members = {name:archive.read(name) for name in archive.namelist()}
        root = ET.fromstring(members["3D/3dmodel.model"])
        modifier = root.find("./"+NS+"resources/"+NS+"object[@id='3']")
        modifier.find("./"+NS+"mesh/"+NS+"vertices/"+NS+"vertex").set("z","-1")
        members["3D/3dmodel.model"] = ET.tostring(root)
        stream = io.BytesIO()
        with zipfile.ZipFile(stream,"w",compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data in members.items():
                archive.writestr(name,data)
        with self.assertRaisesRegex(WorkerError,"extends below build plate"):
            pack_anycubic_project(stream.getvalue(),self.printer,self.process,
                                  self.filaments[:1],version="2.0.0.7",modifier_research=True)

    def test_selected_native_default_colour_is_preserved_without_fabrication(self):
        filaments = [dict(row) for row in self.filaments]
        filaments[0]["default_filament_colour"] = filaments[0].pop("filament_colour")
        converted = pack_anycubic_project(
            fixture(), self.printer, self.process, filaments, version="2.0.0.7")
        with zipfile.ZipFile(io.BytesIO(converted)) as archive:
            settings = json.loads(archive.read("Metadata/project_settings.config"))
        self.assertEqual(settings["filament_colour"], ["#123456", "#ABCDEF"])

    def test_missing_selected_filament_colour_never_becomes_vendor_orange(self):
        filaments = [dict(f) for f in self.filaments]
        filaments[0].pop("filament_colour")
        with self.assertRaisesRegex(WorkerError,"native preset value"):
            pack_anycubic_project(fixture(),self.printer,self.process,filaments,
                                  version="2.0.0.7")

    def test_research_only_two_colour_positive_modifier_preserves_nonprinting_region(self):
        """An isolated experiment must not enable production modifier palettes."""
        from slicer_worker.tests.test_modifier_3mf_validation import fixture as region_fixture
        with zipfile.ZipFile(io.BytesIO(region_fixture())) as archive:
            members = {name: archive.read(name) for name in archive.namelist()}
        model = ET.fromstring(members["3D/3dmodel.model"])
        printable = model.find("./" + NS + "resources/" + NS + "object[@id='2']")
        base_faces = list(printable.iter(NS + "triangle"))
        base_faces[0].set("paint_color", "8")
        members["3D/3dmodel.model"] = ET.tostring(model)
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data in members.items():
                archive.writestr(name, data)
        source = stream.getvalue()
        with self.assertRaises(WorkerError):
            pack_anycubic_project(source, self.printer, self.process, self.filaments,
                                  version="2.0.0.7", modifier_research=True)
        converted = pack_anycubic_project(
            source, self.printer, self.process, self.filaments, version="2.0.0.7",
            modifier_research=True, modifier_colour_research=True)
        with zipfile.ZipFile(io.BytesIO(converted)) as archive:
            config = ET.fromstring(archive.read("Metadata/model_settings.config"))
            self.assertEqual([p.get("subtype") for p in
                              config.find("object").findall("part")],
                             ["normal_part", "modifier_part"])
            native_members = sorted(name for name in archive.namelist()
                                    if name.startswith("3D/Objects/"))
            colours = []
            for member in native_members:
                obj = ET.fromstring(archive.read(member))
                colours.append([face.get("paint_color") for face in
                                obj.iter(NS + "triangle")])
            self.assertEqual(sum(face == "8" for faces in colours for face in faces), 1)
            self.assertEqual(sum(face is not None for faces in colours[1:] for face in faces), 0)
        with self.assertRaises(WorkerError):
            pack_anycubic_project(source, self.printer, self.process, self.filaments,
                                  version="2.0.0.7", modifier_research=True,
                                  modifier_colour_research=True,
                                  semantic_research=True)
        with self.assertRaises(WorkerError):
            pack_anycubic_project(source, self.printer, self.process, self.filaments[:1],
                                  version="2.0.0.7", modifier_research=True,
                                  modifier_colour_research=True)


    def test_painted_negative_uses_native_nonprinting_subtype_only_in_diagnostic(self):
        from slicer_worker.tests.test_anycubic_painted_modifier_validator import painted_modifier
        source = painted_modifier(negative=True)
        for options in (
                {"modifier_research": True, "modifier_colour_research": True},
                {"modifier_research": True, "painted_negative_probe": True},
                {"modifier_colour_research": True, "painted_negative_probe": True},
        ):
            with self.subTest(options=options), self.assertRaises(WorkerError):
                pack_anycubic_project(
                    source, self.printer, self.process, self.filaments,
                    version="2.0.0.7", **options)
        converted = pack_anycubic_project(
            source, self.printer, self.process, self.filaments,
            version="2.0.0.7", modifier_research=True,
            modifier_colour_research=True, painted_negative_probe=True)
        with zipfile.ZipFile(io.BytesIO(converted)) as archive:
            config = ET.fromstring(archive.read("Metadata/model_settings.config"))
            self.assertEqual([part.get("subtype") for part in
                              config.find("object").findall("part")],
                             ["normal_part", "negative_part"])
            entries = [name for name in archive.namelist()
                       if name.startswith("3D/Objects/")]
            self.assertEqual(len(entries), 2)
            normal = ET.fromstring(archive.read(entries[0]))
            negative = ET.fromstring(archive.read(entries[1]))
            self.assertEqual(sum(face.get("paint_color") == "8"
                                 for face in normal.iter(NS + "triangle")), 1)
            self.assertFalse(any(face.get("paint_color") is not None
                                 for face in negative.iter(NS + "triangle")))
