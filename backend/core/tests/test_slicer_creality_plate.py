"""Creality single-material plate geometry must preserve per-model transforms."""
from django.test import SimpleTestCase

from core.slicer_creality_plate import build_creality_single_filament_plate
from core.slicer_mesh import inspect_stl
import math
import struct
def cube(size=20):
    # A closed 12-triangle binary cube matching the worker's STL conventions.
    p = [(0,0,0),(size,0,0),(size,size,0),(0,size,0),
         (0,0,size),(size,0,size),(size,size,size),(0,size,size)]
    faces = [(0,2,1),(0,3,2),(4,5,6),(4,6,7),
             (0,1,5),(0,5,4),(1,2,6),(1,6,5),
             (2,3,7),(2,7,6),(3,0,4),(3,4,7)]
    data = bytearray(b"Prusa acceptance cube".ljust(80,b"\0") + struct.pack("<I",len(faces)))
    for a,b,c in faces:
        data.extend(struct.pack("<12fH", 0.,0.,0.,*p[a],*p[b],*p[c],0))
    return bytes(data)


def item(**kwargs):
    return {
        "asset_id": "owned",
        "x_mm": 0, "y_mm": 0, "z_mm": 0,
        "rotation_deg": 0, "rotation_xyz_deg": [0,0],
        "scale_percent": 100, "scale_xyz_percent": [100,100,100],
        **kwargs,
    }


def vertices(raw):
    return [v for tri in struct.iter_unpack("<12fH", raw[84:])
            for v in (tri[3:6],tri[6:9],tri[9:12])]



from core.slicer_profiles import SlicerProfileError


class CrealityPlainPlateTests(SimpleTestCase):
    def test_three_distinct_models_keep_explicit_bed_coordinates(self):
        models = [
            (item(x_mm=-40, y_mm=-30), cube(size=10)),
            (item(x_mm=0, y_mm=25, rotation_deg=90), cube(size=12)),
            (item(x_mm=40, y_mm=-15), cube(size=14)),
        ]
        output = build_creality_single_filament_plate(
            models, bed_width=260, bed_depth=260)
        self.assertEqual(inspect_stl(output)["triangles"], 36)
        coords = vertices(output)
        expected = ((90, 100), (130, 155), (170, 115))
        for index, (x, y) in enumerate(expected):
            with self.subTest(model=index):
                part = coords[index * 36:(index + 1) * 36]
                self.assertAlmostEqual(
                    (min(p[0] for p in part) + max(p[0] for p in part)) / 2,
                    x)
                self.assertAlmostEqual(
                    (min(p[1] for p in part) + max(p[1] for p in part)) / 2,
                    y)

    def test_creality_plate_still_rejects_bed_overflow(self):
        with self.assertRaisesRegex(SlicerProfileError, "beyond the native build plate"):
            build_creality_single_filament_plate(
                [(item(x_mm=200), cube(size=20))],
                bed_width=260, bed_depth=260)

    def test_creality_plate_uses_shared_resource_budget(self):
        from unittest.mock import patch
        from core import slicer_placed_stl as encoder
        with patch.object(encoder, "input_model_budget", return_value=4096):
            data = build_creality_single_filament_plate(
                [(item(), cube(size=10))], bed_width=260, bed_depth=260)
        self.assertLessEqual(len(data), 4096)

    def test_twenty_distinct_source_models_preserve_native_stl_facet_count(self):
        models = [(item(x_mm=-80 + (i % 5) * 40,
                        y_mm=-60 + (i // 5) * 40),
                   cube(size=8 + i % 5)) for i in range(20)]
        output = build_creality_single_filament_plate(
            models, bed_width=260, bed_depth=260)
        self.assertEqual(inspect_stl(output)["triangles"], 20 * 12)


class CrealityPlainNativeProjectTests(SimpleTestCase):
    def make_project(self, version="7.3.2", printer_model="Creality K2"):
        from core.slicer_creality_plate import build_creality_plain_native_project
        return build_creality_plain_native_project(
            [(item(x_mm=-50, y_mm=18), cube(12)), (item(y_mm=-50, rotation_deg=35), cube(14)),
             (item(x_mm=51, y_mm=-32), cube(8))],
            printer=('{"type":"machine","name":"K2","printer_model":"' + printer_model + '","gcode_flavor":"klipper","nozzle_diameter":["0.4"],"printable_area":"0x0,260x0,260x260,0x260"}').encode(),
            process=b'{"type":"process","name":"Quality","wall_loops":"4","gcode_label_objects":"0","exclude_object":"0","curr_bed_type":"Textured PEI Plate"}',
            filament=b'{"type":"filament","name":"job PLA","filament_colour":["#123456"],"nozzle_temperature":["215"]}',
            version=version, bed_width=260, bed_depth=260)

    def test_independent_baked_objects_use_one_filament_and_keep_effective_profiles(self):
        import io
        import json
        import zipfile
        from defusedxml import ElementTree as ET
        from core.slicer_plate_3mf import NS
        from slicer_worker.creality_project_validation import validate_creality_project

        raw = self.make_project()
        self.assertTrue(validate_creality_project(raw, native_tool_count=1, expected_version="7.3.2"))
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            mesh = ET.fromstring(archive.read("3D/3dmodel.model"))
            instances = mesh.findall(f"./{{{NS}}}build/{{{NS}}}item")
            self.assertEqual([node.get("objectid") for node in instances], ["1", "2", "3"])
            self.assertEqual({node.get("transform") for node in instances},
                             {"1 0 0 0 1 0 0 0 1 0 0 0"})
            config = json.loads(archive.read("Metadata/project_settings.config"))
        self.assertEqual(config["filament_settings_id"], ["job PLA"])
        self.assertEqual(config["filament_map"], ["1"])
        self.assertEqual(config["nozzle_temperature"], ["215"])
        self.assertEqual(config["filament_colour"], ["#123456"])
        self.assertEqual(config["wall_loops"], "4")
        self.assertEqual(config["curr_bed_type"], "Textured PEI Plate")
        self.assertEqual(config["exclude_object"], "1")
        self.assertEqual(config["gcode_label_objects"], "1")
        self.assertIn("wall_loops", config["different_settings_to_system"][0].split(";"))

    def test_plain_worker_contract_rejects_wrong_version_multi_tool_and_modifiers(self):
        import base64
        import uuid
        from slicer_worker.service import _decode_payload
        from slicer_worker.runner import WorkerError

        encoded = lambda blob: base64.b64encode(blob).decode("ascii")
        payload = {
            "job_id": str(uuid.uuid4()), "engine": "crealityprint", "engine_version": "7.3.2",
            "model_format": "3mf", "creality_native_project": "plain-v1",
            "model": encoded(self.make_project()), "printer_profile": encoded(b"{}"),
            "process_profile": encoded(b"{}"), "filament_profile": encoded(b"{}"),
        }
        self.assertEqual(_decode_payload(payload)["creality_native_project"], "plain-v1")
        for changes in (
            {"engine_version": "7.3.1"}, {"engine_version": "9.0"},
            {"creality_native_project": True}, {"engine": "orcaslicer"},
            {"filament_profiles": [payload["filament_profile"]] * 2},
            {"native_modifier_project": True},
        ):
            with self.subTest(changes=changes), self.assertRaises(WorkerError):
                _decode_payload({**payload, **changes})

    def test_exact_creality_8_plain_not_expanded(self):
        import base64
        import uuid
        from slicer_worker.service import _decode_payload
        from slicer_worker.runner import WorkerError
        from core.slicer_creality_qualification import is_expanded_creality_version
        def payload(project):
            encode = lambda blob: base64.b64encode(blob).decode()
            return {"job_id": str(uuid.uuid4()), "engine":"crealityprint", "engine_version":"8.0.0",
                    "model_format":"3mf", "creality_native_project":"plain-v1",
                    "model":encode(project), "printer_profile":encode(b"{}"),
                    "filament_profile":encode(b"{}"), "process_profile":encode(b"{}")}
        raw = self.make_project("8.0.0")
        self.assertEqual(_decode_payload(payload(raw))["creality_native_project"], "plain-v1:8.0.0")
        self.assertFalse(is_expanded_creality_version("8.0.0"))
        with self.assertRaises(WorkerError):
            _decode_payload(payload(self.make_project("8.0.0", "unreviewed printer")))
        with self.assertRaises(WorkerError):
            _decode_payload({**payload(raw), "engine_version":"8.0.1"})

    def test_archive_tampering_cannot_change_instance_placement_or_material(self):
        import io
        import zipfile
        from slicer_worker.creality_project_validation import validate_creality_project
        from slicer_worker.runner import WorkerError

        changes = (
            ("3D/3dmodel.model", b'transform="1 0 0 0 1 0 0 0 1 0 0 0"',
             b'transform="1 0 0 0 1 0 0 0 1 50 0 0"'),
            ("Metadata/model_settings.config", b'key="extruder" value="1"', b'key="extruder" value="2"'),
        )
        raw = self.make_project()
        for path, old, new in changes:
            out = io.BytesIO()
            with zipfile.ZipFile(io.BytesIO(raw)) as original, zipfile.ZipFile(out, "w") as altered:
                for name in original.namelist():
                    data = original.read(name)
                    if name == path:
                        self.assertIn(old, data)
                        data = data.replace(old, new, 1)
                    altered.writestr(name, data)
            with self.subTest(path=path), self.assertRaises(WorkerError):
                validate_creality_project(out.getvalue(), native_tool_count=1)

    def test_exclusion_audit_rejects_merged_missing_and_incomplete_objects(self):
        from core.slicer_creality_plate import audit_creality_plain_object_labels
        one = b" NAME=Model_1_id_0_copy_0\n"
        two = b" NAME=Model_2_id_1_copy_0\n"
        define, start, end = (b"EXCLUDE_OBJECT_" + cmd for cmd in (b"DEFINE", b"START", b"END"))
        valid = define + one + define + two + start + two + end + two + start + one + end + one
        audit_creality_plain_object_labels(valid, expected=2)
        for bad in (valid.replace(two, one), valid[:-len(end + one)], define + one + start + one + end + one):
            with self.subTest(bad=bad), self.assertRaises(SlicerProfileError):
                audit_creality_plain_object_labels(bad, expected=2)
