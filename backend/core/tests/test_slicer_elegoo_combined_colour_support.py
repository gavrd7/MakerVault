"""Combined native CANVAS mask exporter uses MakerVault's shared 3MF dialect."""
import io
import zipfile
import base64
import uuid
from defusedxml import ElementTree as ET

from django.test import SimpleTestCase

from scripts.probe_elegoo_combined_colour_support import combined_project
from slicer_worker.three_mf_validation import validate_worker_3mf
from slicer_worker.service import _decode_payload


class NativeElegooCombinedPaintProjectTests(SimpleTestCase):
    def test_original_native_support_and_colour_facets_share_one_project(self):
        archive, source = combined_project()
        from slicer_worker.runner import WorkerError
        with self.assertRaises(WorkerError):
            validate_worker_3mf(archive, native_tool_count=2)
        validate_worker_3mf(
            archive, native_tool_count=2,
            allow_elegoo_research_colour_support=True)
        self.assertEqual(len(source), 2)
        self.assertTrue((source[0]["support_paint"] or {}).get("regions"))
        self.assertTrue((source[0]["colour_paint"] or {}).get("regions"))
        with zipfile.ZipFile(io.BytesIO(archive)) as project:
            root = ET.fromstring(project.read("3D/3dmodel.model"))
        triangles = [node for node in root.iter()
                     if node.tag.endswith("}triangle")]
        self.assertGreater(len(triangles), 20)
        self.assertTrue(any("paint_color" in node.attrib for node in triangles))
        self.assertTrue(any("paint_supports" in node.attrib for node in triangles))
        self.assertTrue(all(
            node.attrib.get("paint_color") != ""
            for node in triangles if "paint_color" in node.attrib))

    def test_four_colour_native_research_uses_disjoint_colour_support_facets(self):
        archive, source = combined_project(four_colours=True)
        from slicer_worker.runner import WorkerError
        with self.assertRaises(WorkerError):
            validate_worker_3mf(archive, native_tool_count=4)
        validate_worker_3mf(
            archive, native_tool_count=4,
            allow_elegoo_research_colour_support=True)
        self.assertEqual(len(source[0]["colour_paint"]["palette"]), 3)
        with zipfile.ZipFile(io.BytesIO(archive)) as project:
            root = ET.fromstring(project.read("3D/3dmodel.model"))
        triangles = [node for node in root.iter()
                     if node.tag.endswith("}triangle")]
        colour_states = {node.attrib["paint_color"] for node in triangles
                         if "paint_color" in node.attrib}
        self.assertEqual(colour_states, {"8", "0C", "1C"})
        self.assertTrue(any("paint_supports" in node.attrib
                            for node in triangles))
        self.assertFalse(any("paint_supports" in node.attrib
                             and "paint_color" in node.attrib
                             for node in triangles))

    def test_four_colour_native_3mf_is_accepted_by_signed_production_contract(self):
        archive, source = combined_project(four_colours=True)
        from core.slicer_elegoo_combined import eligible_canvas_colour_support
        self.assertTrue(eligible_canvas_colour_support(
            [source[0]], version="1.5.3.5", multimaterial=True))
        encode = lambda raw: base64.b64encode(raw).decode("ascii")
        filament = encode(b'{"filament_diameter":["1.75"]}')
        request = {
            "job_id": str(uuid.uuid4()),
            "engine": "elegooslicer", "engine_version": "1.5.3.5",
            "model_format": "3mf", "model": encode(archive),
            "printer_profile": encode(b'{"support_mms":"1"}'),
            "filament_profile": filament,
            "process_profile": encode(b'{"enable_support":"1"}'),
            "filament_profiles": [filament] * 4,
            "elegoo_colour_support_project": True,
        }
        decoded = _decode_payload(request)
        self.assertTrue(decoded["elegoo_colour_support_project"])
        self.assertEqual(len(decoded["filament_profiles"]), 4)
        from slicer_worker.runner import WorkerError
        with self.assertRaises(WorkerError):
            _decode_payload({**request, "filament_profiles": [filament] * 3})

    def test_production_worker_envelope_accepts_real_combined_source_3mf(self):
        """A signed production request must validate the real shared source export."""
        archive, _source = combined_project()
        encode = lambda raw: base64.b64encode(raw).decode("ascii")
        filament = encode(b'{"filament_diameter":["1.75"]}')
        request = {
            "job_id": str(uuid.uuid4()),
            "engine": "elegooslicer", "engine_version": "1.5.3.5",
            "model_format": "3mf", "model": encode(archive),
            "printer_profile": encode(b'{"support_mms":"1"}'),
            "filament_profile": filament,
            "process_profile": encode(b'{"enable_support":"1"}'),
            "filament_profiles": [filament, filament],
            "elegoo_colour_support_project": True,
        }
        decoded = _decode_payload(request)
        self.assertEqual(decoded["model"], archive)
        self.assertTrue(decoded["elegoo_colour_support_project"])
        from slicer_worker.runner import WorkerError
        with self.assertRaises(WorkerError):
            _decode_payload({key: value for key, value in request.items()
                             if key != "elegoo_colour_support_project"})


class NativeElegooTwoColourLayer3MFTests(SimpleTestCase):
    def test_original_colour_facet_and_variable_range_are_both_required(self):
        from scripts.probe_elegoo_colour_native import paint_fixture
        from core.slicer_plate_3mf import build_plate_3mf
        from slicer_worker.runner import WorkerError
        from slicer_worker.three_mf_validation import validate_worker_3mf
        import copy
        item, mesh = paint_fixture("front")[1]
        item = copy.deepcopy(item)
        item["variable_layer_profile"] = {"version": 1, "bands": [
            {"from_mm": 2, "to_mm": 8, "layer_mm": .12},
            {"from_mm": 11, "to_mm": 17, "layer_mm": .24}]}
        def archive(row):
            return build_plate_3mf(
                [(row, mesh)], bed_width=220, bed_depth=220,
                preserve_native_object_placement=True,
                native_tool_indices=[0], native_colour_tools=[{0: 1}])
        real = archive(item)
        with self.assertRaises(WorkerError):
            validate_worker_3mf(real, native_tool_count=2)
        self.assertTrue(validate_worker_3mf(
            real, native_tool_count=2, allow_elegoo_colour_layer_ranges=True))
        with self.assertRaises(WorkerError):
            validate_worker_3mf(
                real, native_tool_count=4, allow_elegoo_colour_layer_ranges=True)
        without_layers = copy.deepcopy(item)
        without_layers.pop("variable_layer_profile")
        with self.assertRaises(WorkerError):
            validate_worker_3mf(archive(without_layers),
                native_tool_count=2, allow_elegoo_colour_layer_ranges=True)
