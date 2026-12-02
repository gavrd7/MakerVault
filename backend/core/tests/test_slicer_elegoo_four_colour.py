"""Regression contracts for four independent native Elegoo CANVAS colours.

These verify MakerVault's source exporter and worker contracts offline.
Only the official AppRun workflow can qualify native G-code deposition.
"""
import json

from django.test import SimpleTestCase

from scripts.probe_elegoo_colour_native import paint_fixture
from slicer_worker.material_gcode_audit import expected_native_tools
from slicer_worker.three_mf_validation import validate_worker_3mf
from slicer_worker.runner import WorkerError

from core.slicer_elegoo_adapter import prepare_canvas_process


class ElegooFourColourContractTests(SimpleTestCase):
    def test_one_model_exports_four_independently_bound_native_paint_tools(self):
        archive, (item, source) = paint_fixture(four_colours=True)
        self.assertTrue(source)
        self.assertEqual(len(item["colour_paint"]["palette"]), 3)
        self.assertEqual(len(item["colour_paint"]["regions"]), 3)
        self.assertEqual(expected_native_tools(archive), {0, 1, 2, 3})
        validate_worker_3mf(archive, native_tool_count=4)
        with self.assertRaises(WorkerError):
            validate_worker_3mf(archive, native_tool_count=2)

    def test_native_process_preserves_four_colour_vectors_and_order(self):
        machine = json.dumps({
            "name": "Elegoo Centauri Carbon 2 0.4 nozzle",
            "nozzle_diameter": "0.4", "support_mms": "1",
        }).encode()
        process = json.dumps({"layer_height": "0.2"}).encode()
        filament = json.dumps({
            "filament_diameter": ["1.75"],
            "filament_extruder_variant": ["Direct Drive Standard"],
        }).encode()
        swatches = ["#7C7D7E", "#FADD4D", "#2B83C5", "#DF4E66"]
        result = json.loads(prepare_canvas_process(
            machine, process, [filament] * 4, swatches))
        self.assertEqual(result["filament_self_index"], ["1", "2", "3", "4"])
        self.assertEqual(result["filament_colour"], swatches)
        self.assertEqual(result["filament_diameter"], ["1.75"] * 4)
        self.assertEqual(len(result["filament_extruder_variant"]), 4)
