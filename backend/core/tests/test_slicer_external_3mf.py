"""Synthetic but source-shaped project imports: no native tools or printers."""
import io
import json
import tempfile
import zipfile
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from core.models import FileAsset, Printer, SliceJob

ROOT = "Projects/scene.model"
CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
PROD = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"
REL = "http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"
RELS = '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' \
       f'<Relationship Id="model" Target="/{ROOT}" Type="{REL}"/></Relationships>'
MESH = """<mesh><vertices>
  <vertex x="0" y="0" z="0"/><vertex x="10" y="0" z="0"/>
  <vertex x="0" y="10" z="0"/><vertex x="0" y="0" z="10"/>
</vertices><triangles>
  <triangle v1="0" v2="2" v3="1"/><triangle v1="0" v2="1" v3="3"/>
  <triangle v1="1" v2="2" v3="3"/><triangle v1="2" v2="0" v3="3"/>
</triangles></mesh>"""


def model(resources, build="", app="", required="", unit="millimeter"):
    return (f'<model xmlns="{CORE}" xmlns:p="{PROD}" unit="{unit}" {required}>'
            f'<metadata name="Application">{app}</metadata>'
            f'<resources>{resources}</resources><build>{build}</build></model>')


def archive(root, extra=None):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in {"_rels/.rels": RELS, ROOT: root, **(extra or {})}.items():
            z.writestr(name, data)
    return stream.getvalue()


def item(x=30, y=20, object_id=2, attrs=""):
    return f'<item objectid="{object_id}" transform="1 0 0 0 1 0 0 0 1 {x} {y} 0" {attrs}/>'


OBJECT = f'<object id="2" type="model">{MESH}</object>'


class ExternalProjectImportTests(TestCase):
    url = "/api/printing/slicer/projects/import/"

    def setUp(self):
        User = get_user_model()
        self.owner = User.objects.create_user(username="project-owner")
        self.other = User.objects.create_user(username="project-other")
        add = Permission.objects.get(codename="add_fileasset")
        self.owner.user_permissions.add(add)
        self.other.user_permissions.add(add)
        self.client.force_login(self.owner)
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        settings = self.settings(MEDIA_ROOT=home.name)
        settings.enable()
        self.addCleanup(settings.disable)

    def upload(self, data, token=None):
        values = {"file": SimpleUploadedFile("Workpiece.3mf", data, content_type="model/3mf")}
        if token:
            values["external_import_token"] = token
        return self.client.post(self.url, values)

    def test_bbs_review_and_confirmation_preserve_parts_transform_colour_and_settings(self):
        submodel = "Geometry/parts.model"
        settings = {
            "printer_settings_id": "Printer 0.4 nozzle", "print_settings_id": "0.20 mm",
            "filament_settings_id": ["PLA Red", "PETG Blue"], "filament_colour": ["#ff0000", "#0000ff"],
            "layer_height": ".2", "wall_loops": "3", "sparse_infill_density": "17.5%",
            "nozzle_temperature": ["999"], "machine_start_gcode": "UNTRUSTED-COMMAND",
            "printable_area": ["0x0", "200x0", "200x200", "0x200"],
        }
        meta = """<config><object id="2"><metadata key="name" value="Workpiece"/>
          <metadata key="extruder" value="1"/>
          <part id="1" subtype="normal_part"><metadata key="name" value="Top"/>
            <metadata key="extruder" value="2"/></part>
          <part id="3" subtype="negative_part"><metadata key="name" value="Hole"/></part>
        </object><plate><metadata key="plater_id" value="1"/>
          <metadata key="plater_name" value="Main"/>
          <model_instance><metadata key="object_id" value="2"/><metadata key="instance_id" value="0"/></model_instance>
          <model_instance><metadata key="object_id" value="2"/><metadata key="instance_id" value="1"/></model_instance>
        </plate></config>"""
        resources = (f'<object id="2"><components><component objectid="1" p:path="/{submodel}"/>'
                     f'<component objectid="3" p:path="/{submodel}"/>'
                     f'<component objectid="4" p:path="/{submodel}" '
                     'transform="1 0 0 0 1 0 0 0 1 6 0 10"/></components></object>')
        data = archive(model(resources, item()+item(45), "OrcaSlicer-2.5.3", 'requiredextensions="p"'), {
            submodel: model("".join(f'<object id="{i}">{MESH}</object>' for i in (1, 3, 4))),
            "Metadata/project_settings.config": json.dumps(settings),
            "Metadata/model_settings.config": meta,
            "Metadata/plate_1.gcode": "UNTRUSTED-GCODE",
        })
        review = self.upload(data)
        self.assertEqual(review.status_code, 200, review.content)
        self.assertEqual(review["Cache-Control"], "private, no-store")
        self.assertFalse(FileAsset.objects.exists())
        self.assertFalse(SliceJob.objects.exists())
        report = review.json()["external_project"]
        self.assertEqual(report["models"], 4)
        self.assertEqual(report["unique_meshes"], 1)
        self.assertEqual(report["source_engine"], "orcaslicer")
        self.assertEqual(report["profiles"]["process"], "0.20 mm")
        self.assertEqual(report["controls"], {"layer_height": .2, "wall_loops": 3, "sparse_infill_density": 17.5})
        self.assertNotIn("UNTRUSTED", review.content.decode())
        self.assertTrue(any("modifier" in warning for warning in report["warnings"]))
        self.assertTrue(any("G-code" in warning for warning in report["warnings"]))
        done = self.upload(data, review.json()["external_import_token"])
        self.assertEqual(done.status_code, 201, done.content)
        result = done.json()
        plate = result["plates"][0]
        self.assertEqual(plate["name"], "Main")
        self.assertEqual([row["x_mm"] for row in plate["objects"]], [-65, -59, -50, -44])
        self.assertEqual([row["z_mm"] for row in plate["objects"]], [0, 10, 0, 10])
        self.assertEqual([row["color"] for row in plate["objects"]], ["#0000ff", "#ff0000"] * 2)
        self.assertNotIn("material_slot", plate["objects"][0])
        self.assertEqual(plate["objects"][0]["assembly_id"], plate["objects"][1]["assembly_id"])
        self.assertNotEqual(plate["objects"][0]["assembly_id"], plate["objects"][2]["assembly_id"])
        self.assertEqual(FileAsset.objects.get().owner_id, self.owner.pk)
        self.assertFalse(SliceJob.objects.exists())

    def test_assembly_parts_with_shared_bounds_pass_draft_and_queue_preflight(self):
        from core.slicer_execution import SlicerExecutionError, validate_queue_plate_geometry
        from core.slicer_plate_3mf import NS, build_plate_3mf
        from defusedxml import ElementTree as SafeET

        # Two tetrahedra touch along the diagonal x+y=10 of their bases.
        # The second is rotated 180 degrees on the same XY box, so their
        # bounding boxes and projected envelopes coincide, but their interiors don't.
        resources = (OBJECT + '<object id="1" type="model"><components>'
                     '<component objectid="2"/>'
                     '<component objectid="2" transform="-1 0 0 0 -1 0 0 0 1 10 10 0"/>'
                     '</components></object>')
        data = archive(model(resources, item(object_id=1), "OrcaSlicer-2.5.3"))
        reviewed = self.upload(data)
        self.assertEqual(reviewed.status_code, 200, reviewed.content)
        imported = self.upload(data, reviewed.json()["external_import_token"])
        self.assertEqual(imported.status_code, 201, imported.content)
        first, second = imported.json()["plates"][0]["objects"]
        self.assertTrue(first["assembly_id"])
        self.assertEqual(first["assembly_id"], second["assembly_id"])
        self.assertNotEqual(first["instance_id"], second["instance_id"])
        self.assertNotEqual(first["asset_id"], second["asset_id"])
        self.assertEqual([first[k] for k in ("x_mm", "y_mm", "z_mm")],
                         [second[k] for k in ("x_mm", "y_mm", "z_mm")])

        printer = Printer.objects.create(owner=self.owner, name="Fixture", model="Test FDM")

        def save(rows):
            result = self.client.post("/api/printing/slicer/jobs/", data=json.dumps({
                "input_asset_id": first["asset_id"], "printer_id": str(printer.pk),
                "engine": "prusaslicer", "engine_version": "2.9.4", "nozzle_mm": "0.4",
                "printer_preset": "Generic FDM", "filament_preset": "Generic PLA",
                "process_preset": "0.20mm Quality", "settings": {"plate_objects": rows},
            }), content_type="application/json")
            self.assertEqual(result.status_code, 201, result.content)
            return SliceJob.objects.get(pk=result.json()["job"]["id"])

        job = save([first, second])
        self.assertFalse(job.settings.get("plate_conflicts"))
        rows = validate_queue_plate_geometry(job)
        self.assertEqual([r["instance_id"] for r in rows], [first["instance_id"], second["instance_id"]])
        parts = []
        for row in rows:
            asset = FileAsset.objects.get(pk=row["asset_id"], owner=self.owner)
            with asset.file.storage.open(asset.file.name, "rb") as stream:
                parts.append((row, stream.read()))
        with zipfile.ZipFile(io.BytesIO(build_plate_3mf(
                parts, bed_width=200, bed_depth=200, native_tool_indices=[0, 1]))) as package:
            root = SafeET.fromstring(package.read("3D/3dmodel.model"))
            records = SafeET.fromstring(package.read("Metadata/model_settings.config")).findall("object")
        self.assertEqual(len(root.findall(f"./{{{NS}}}resources/{{{NS}}}object")), 2)
        self.assertEqual([record.find("metadata").get("value") for record in records], ["1", "2"])

        for target in (None, "assembly:other-group"):
            with self.subTest(other_assembly=target):
                job = save([first, {**second, "assembly_id": target}])
                self.assertIs(job.settings.get("plate_conflicts"), True)
                with self.assertRaisesRegex(SlicerExecutionError, "Model-envelope overlap check"):
                    validate_queue_plate_geometry(job)

    def test_native_3mf_profile_adapters(self):
        prusa_meta = '<config><object id="2"><volume firstid="0" lastid="3">' \
                     '<metadata type="volume" key="extruder" value="2"/></volume></object></config>'
        cases = [
            ("PrusaSlicer-2.9.7", {
                "Metadata/Slic3r_PE.config": "layer_height = 0.25\nfirst_layer_height = 120%\nperimeters = 4\nfill_density = 30%\nfilament_colour = #ff0000;#0000ff",
                "Metadata/Slic3r_PE_model.config": prusa_meta,
            }, "prusaslicer", {"layer_height": .25, "wall_loops": 4, "sparse_infill_density": 30}),
            ("Cura", {"Cura/version.ini": "[versions]\ncura_version = 5.12.4",
                      "Cura/user-settings.json": '{"global":{"layer_height":0.3,"wall_line_count":3},"extruder_0":{"wall_line_count":5}}'},
             "cura", {"layer_height": .3, "wall_loops": 3}),
        ]
        for app, files, source_engine, controls in cases:
            with self.subTest(app=app):
                result = self.upload(archive(model(OBJECT, item(), app), files))
                self.assertEqual(result.status_code, 200, result.content)
                report = result.json()["external_project"]
                self.assertEqual(report["source_engine"], source_engine)
                self.assertEqual(report["controls"], controls)

    def test_review_cannot_be_reused_for_other_user_or_different_bytes(self):
        data = archive(model(OBJECT, item()))
        token = self.upload(data).json()["external_import_token"]
        self.client.force_login(self.other)
        self.assertEqual(self.upload(data, token).status_code, 409)
        self.client.force_login(self.owner)
        self.assertEqual(self.upload(archive(model(OBJECT, item(20))), token).status_code, 409)
        self.assertFalse(FileAsset.objects.exists())

    def test_relationship_cycle_external_required_extension_and_dtd_are_rejected(self):
        for data in (
            archive(model(OBJECT, item()), {"_rels/.rels": RELS.replace(' Id="model"', ' TargetMode="External" Id="model"')}),
            archive(model(OBJECT, item(), required='requiredextensions="vendor"')),
            archive('<!DOCTYPE model [<!ENTITY value "ignored">]>' + model(OBJECT, item())),
            archive(model('<object id="2"><components><component objectid="2"/></components></object>', item())),
            archive(model('<object id="2"><components><component objectid="2" p:path="/../evil.model"/></components></object>', item())),
        ):
            result = self.upload(data)
            self.assertEqual(result.status_code, 422, result.content)
        self.assertFalse(FileAsset.objects.exists())

    def test_commit_storage_failure_rolls_back_rows(self):
        different = OBJECT + f'<object id="3">{MESH.replace("10", "12")}</object>'
        data = archive(model(different, item()+item(50, object_id=3)))
        token = self.upload(data).json()["external_import_token"]
        real_save = FileAsset.save
        count = 0
        def save_first_only(asset, *args, **kwargs):
            nonlocal count
            count += 1
            if count == 2:
                raise OSError("test storage failure")
            return real_save(asset, *args, **kwargs)
        with patch.object(FileAsset, "save", save_first_only):
            self.assertEqual(self.upload(data, token).status_code, 422)
        self.assertFalse(FileAsset.objects.exists())

    def test_distinct_numbered_plates_and_mirrored_model(self):
        def native_plate(plate, instance):
            return (f'<plate><metadata key="plater_id" value="{plate}"/><metadata key="plater_name" value="Set {plate}"/>'
                    '<model_instance><metadata key="object_id" value="2"/>'
                    f'<metadata key="instance_id" value="{instance}"/></model_instance></plate>')
        mirrored = '<item objectid="2" transform="-1 0 0 0 1 0 0 0 1 270 30 0"/>'
        data = archive(model(OBJECT, item()+mirrored, "BambuStudio"), {
            "Metadata/project_settings.config": "{}",
            "Metadata/model_settings.config": "<config>"+native_plate(1, 0)+native_plate(2, 1)+"</config>",
        })
        preview = self.upload(data).json()
        self.assertEqual([p["name"] for p in preview["external_project"]["plates"]], ["Set 1", "Set 2"])
        self.assertEqual(preview["external_project"]["unique_meshes"], 2)
        response = self.upload(data, preview["external_import_token"])
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual([p["objects"][0]["x_mm"] for p in response.json()["plates"]], [0, 0])
        self.assertEqual(FileAsset.objects.count(), 2)

    def test_bbs_whole_facet_colour_replays_in_existing_native_pipeline(self):
        from core.slicer_native_support_paint import native_combined_paint_triangles
        from core.slicer_plate_3mf import _triangles

        geom = MESH.replace('v1="0" v2="2" v3="1"', 'v1="0" v2="2" v3="1" paint_color="8"')
        # A split-tree token must not be misread as a distinct colour.
        geom = geom.replace('v1="0" v2="1" v3="3"', 'v1="0" v2="1" v3="3" paint_color="1238"')
        data = archive(model(f'<object id="2">{geom}</object>', item(), "OrcaSlicer"), {
            "Metadata/project_settings.config": '{"filament_colour": ["#112233", "#f0f0f0"]}',
        })
        preview = self.upload(data).json()
        report = preview["external_project"]
        self.assertEqual(report["painted_faces"], 1)
        self.assertNotIn("colour_paint", report["plates"][0]["objects"][0])
        self.assertTrue(any("Subdivided" in warning for warning in report["warnings"]))
        result = self.upload(data, preview["external_import_token"])
        self.assertEqual(result.status_code, 201, result.content)
        paint = result.json()["plates"][0]["objects"][0]["colour_paint"]
        self.assertEqual(paint["palette"][0]["color"], "#f0f0f0")
        with FileAsset.objects.get().file.open("rb") as handle:
            facets = list(native_combined_paint_triangles(list(_triangles(handle.read())),
                                                          colour=paint, colour_tool_indices={0: 1}))
        self.assertEqual([tags.get("paint_color") for _, tags in facets], ["8", None, None, None])

    def test_cura_classic_referenced_stack_and_non_printing_mesh(self):
        mesh = '<object id="2"><metadatagroup><metadata name="cura:extruder_nr">1</metadata></metadatagroup>' + MESH + '</object>'
        modifier = ('<object id="3"><metadatagroup><metadata name="cura:cutting_mesh">True</metadata>'
                    '</metadatagroup>' + MESH + '</object>')
        data = archive(model(mesh + modifier, item()+item(object_id=3), "Cura"), {
            "Cura/version.ini": "[versions]\ncura_version = 5.12.4",
            "Cura/Machine.global.cfg": "[general]\nname = My Printer\n[containers]\n0 = exact_user\n1 = exact_quality\n",
            "Cura/exact_user.inst.cfg": "[metadata]\ntype = user\n[values]\nlayer_height = 0.25\n",
            "Cura/exact_quality.inst.cfg": "[general]\nname = Custom quality\n[metadata]\ntype = quality_changes\n[values]\nlayer_height = 0.2\ninfill_sparse_density = 22\n",
            "Cura/unrelated.inst.cfg": "[metadata]\ntype = user\n[values]\nwall_line_count = 9\n",
        })
        result = self.upload(data)
        self.assertEqual(result.status_code, 200, result.content)
        report = result.json()["external_project"]
        self.assertEqual(report["controls"], {"layer_height": .25, "sparse_infill_density": 22})
        self.assertEqual(report["profiles"], {"printer": "My Printer", "process": "Custom quality"})
        self.assertEqual(report["models"], 1)
        self.assertEqual(report["plates"][0]["objects"][0]["material"], 2)
