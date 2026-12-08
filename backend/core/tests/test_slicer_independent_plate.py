import base64
import io
import json
import uuid
import zipfile
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from core.slicer_bed_dimensions import independent_plate_geometry
from core.slicer_independent_plate import audit_independent_objects, enable_object_labels
from core.slicer_plate_3mf import build_plate_3mf
from core.slicer_profiles import SlicerProfileError
from core.tests.test_slicer_creality_plate import cube, item
from slicer_worker.runner import WorkerError
from slicer_worker.service import _decode_payload


class IndependentPlateTests(SimpleTestCase):
    def test_snapmaker_editor_centre_uses_actual_native_origin(self):
        profile = SimpleNamespace(engine="snapmakerorca", kind="printer")
        with patch("core.slicer_bed_dimensions.resolved_native_profile", return_value=json.dumps({
            "printable_area": ["0.5x1", "270.5x1", "270.5x271", "0.5x271"],
            "bed_exclude_area": ["0x0"],
        }).encode()):
            self.assertEqual(independent_plate_geometry(profile), (270, 270, (0.5, 1), ()))

    def test_native_exclusion_is_kept_and_checked_against_placed_mesh(self):
        profile = SimpleNamespace(engine="elegooslicer", kind="printer")
        with patch("core.slicer_bed_dimensions.resolved_native_profile", return_value=json.dumps({
            "printable_area": ["0x0", "256x0", "256x256", "0x256"],
            "bed_exclude_area": ["246x0", "256x0", "256x20", "246x20"],
        }).encode()):
            width, depth, origin, zones = independent_plate_geometry(profile)
        self.assertEqual(zones, ((246, 0, 256, 20),))
        with self.assertRaisesRegex(SlicerProfileError, "overlaps"):
            build_plate_3mf([(item(x_mm=122, y_mm=-115), cube(8))],
                            bed_width=width, bed_depth=depth, bed_origin=origin,
                            excluded_rects=zones, preserve_native_object_placement=True)

    def test_isolated_plain_contract_counts_objects_and_rejects_conflicting_modes(self):
        geometry = build_plate_3mf([(item(x_mm=-35), cube()), (item(x_mm=35), cube())],
                                   bed_width=220, bed_depth=220,
                                   preserve_native_object_placement=True)
        def encoded(data):
            return base64.b64encode(data).decode("ascii")
        payload = {
            "job_id": str(uuid.uuid4()), "engine": "orcaslicer", "engine_version": "2.5.3",
            "model": encoded(geometry), "model_format": "3mf", "independent_objects": 2,
            "printer_profile": encoded(b"{}"), "filament_profile": encoded(b"{}"),
            "process_profile": encoded(b"{}"),
        }
        self.assertEqual(_decode_payload(payload)["independent_objects"], 2)
        for changes in ({"engine": "crealityprint"}, {"independent_objects": 1},
                        {"independent_objects": True}, {"model_format": "stl"},
                        {"filament_profiles": [encoded(b"{}")] * 2},
                        {"native_modifier_project": True}):
            with self.subTest(changes=changes), self.assertRaises(WorkerError):
                _decode_payload({**payload, **changes})
        out = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(geometry)) as original, zipfile.ZipFile(out, "w") as altered:
            for name in original.namelist():
                data = original.read(name)
                if name == "3D/3dmodel.model":
                    data = data.replace(b'transform="1 0 0 0 1 0 0 0 1 0 0 0"',
                                        b'transform="1 0 0 0 1 0 0 0 1 40 0 0"', 1)
                altered.writestr(name, data)
        with self.assertRaisesRegex(WorkerError, "baked object"):
            _decode_payload({**payload, "model": encoded(out.getvalue())})

    def test_native_labels_are_required_not_just_mesh_comments(self):
        klipper = (b"EXCLUDE_OBJECT_DEFINE NAME=One\nEXCLUDE_OBJECT_DEFINE NAME=Two\n"
                   b"EXCLUDE_OBJECT_START NAME=One\nEXCLUDE_OBJECT_START NAME=Two\n")
        marlin = b"M486 S0\nM486 S-1\nM486 S1\n"
        bambu = b"; OBJECT_ID: 1\nM624 AQAAAAAAAAA=\n; OBJECT_ID: 2\nM624 AgAAAAAAAAA=\n"
        for output in (klipper, marlin, bambu):
            audit_independent_objects(output, 2)
        for invalid in (klipper.replace(b"NAME=Two", b"NAME=One"),
                        b"M486 S0\nM486 S0\n", b"; OBJECT_ID: 1\n; OBJECT_ID: 2\n"):
            with self.assertRaises(SlicerProfileError):
                audit_independent_objects(invalid, 2)

    def test_force_firmware_labels_without_mutating_selected_preset(self):
        raw = b"perimeters = 4\ngcode_label_objects = 0\n"
        result, material = enable_object_labels(raw, "prusaslicer", filament=b"PLA")
        self.assertEqual(result, b"perimeters = 4\ngcode_label_objects = firmware\n")
        self.assertEqual(material, b"PLA")
        result, material = enable_object_labels(b'{"wall_loops":"4"}', "anycubicslicernext",
                                               filament=b'{"filament_colour":["#123456"]}')
        self.assertEqual(json.loads(result), {"wall_loops": "4", "exclude_object": "1", "gcode_label_objects": "1"})
        self.assertEqual(json.loads(material)["filament_colour"], ["#123456"])

    def test_bambu_starting_at_tool_one_and_rejecting_wrong_last_wall(self):
        from core.slicer_bambu_material_audit import audit_bambu_assigned_walls

        project = [(item(x_mm=-50), cube(10)), (item(x_mm=50), cube(10))]
        geometry = {"bed_width": 220, "bed_depth": 220, "printer": b'{"extruder_offset":["0x2"]}'}
        valid = (b"G90\nM83\nM621 S1A\nT1000\n; FEATURE: Outer wall\n"
                 b"G1 X158 Y106 Z1\nG1 X162 Y106 E1\n"
                 b"T0\nG1 X58 Y106 Z1\nG1 X62 Y106 E1\n")
        self.assertEqual(audit_bambu_assigned_walls(valid, project, [0, 1], **geometry), [1, 1])
        with self.assertRaisesRegex(SlicerProfileError, "wrong filament"):
            audit_bambu_assigned_walls(
                valid + b"G1 X158 Y106 Z1.2\nG1 X162 Y106 E1\n",
                project, [0, 1], **geometry)
