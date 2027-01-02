import base64
from copy import deepcopy
import unittest
import uuid

from slicer_worker.prusa3_worker_contract import decode_prusa3_job
from slicer_worker.prusa_flatpak_native_acceptance import _cube
from slicer_worker.runner import WorkerError


def fixture():
    return {
        "job_id": str(uuid.uuid4()), "engine": "prusaslicer",
        "engine_version": "3.0.0-beta1", "model_format": "stl",
        "model": base64.b64encode(_cube()).decode(),
        "prusa3_stock": {"version": "3.0.0-beta1",
            "printer": "Prusa MK4S MMU3 0.4", "process": "0.20mm STRUCTURAL @MK4S 0.4",
            "tool": "no tool", "material": "Prusament PLA @MK4S 0.4",
            "controls": {"layer_height": 0.24, "perimeters": 3, "fill_density": 20}},
    }


class Prusa3WorkerContractTests(unittest.TestCase):
    def test_valid_stock_job(self):
        job = fixture()
        model, request, timeout = decode_prusa3_job(job)
        self.assertEqual(model, _cube())
        self.assertEqual(request, job["prusa3_stock"])
        self.assertGreater(timeout, 0)

    def test_rejects_legacy_or_unbounded_or_wrong_engine(self):
        job = fixture()
        for delta in ({"printer_profile": "raw INI"}, {"engine": "orcaslicer"},
                      {"engine_version": "3.0.0-beta2"}, {"model_format": "3mf"},
                      {"model": "!!!"}, {"slice_timeout_seconds": True},
                      {"model": base64.b64encode(b"not STL").decode()}):
            with self.subTest(delta=delta), self.assertRaises(WorkerError):
                decode_prusa3_job({**job, **delta})
        for key, value in (("printer", "--help"), ("controls", {"post_process": "script"}),
                           ("controls", {"fill_density": 101})):
            bad = deepcopy(job)
            bad["prusa3_stock"][key] = value
            with self.subTest(key=key), self.assertRaises(WorkerError):
                decode_prusa3_job(bad)

    def test_native_stock_catalogue_filters_unsupported_printers_and_rejects_duplicates(self):
        from slicer_worker.prusa3_worker_contract import stock_printer_names, stock_process_options
        models = {"printer_models":[{"technology":"FFF","variants":[{"printer_profiles":[
            {"name":"One nozzle","extruders_cnt":1},{"name":"Two nozzles","extruders_cnt":2},
            {"name":"--danger","extruders_cnt":1}]}]},
            {"technology":"SLA","variants":[{"printer_profiles":[{"name":"Resin","extruders_cnt":1}]}]}]}
        self.assertEqual(stock_printer_names(models), ["One nozzle"])
        row = {"name":"0.20mm", "tool_print_profiles":["no tool"], "filament_profiles":["PLA","PETG"]}
        self.assertEqual(stock_process_options({"print_profiles":[row]}),
                         [{"name":"0.20mm","tools":["no tool"],"materials":["PETG","PLA"]}])
        with self.assertRaises(WorkerError):
            stock_process_options({"print_profiles":[row,row]})

    def test_stock_bed_is_exact_rectangular_native_geometry(self):
        from slicer_worker.prusa3_worker_contract import stock_bed_size
        bed = {"type":"Rectangle", "width":250.0, "height":210.0,
               "origin":"[0, 0]", "max_print_height":220.0}
        profile = {"name":"Prusa MK4S MMU3 0.4", "extruders_cnt":1, "bed":bed}
        model = {"printer_models":[{"technology":"FFF","variants":[{"printer_profiles":[profile]}]}]}
        self.assertEqual(stock_bed_size(model,profile["name"]),[250,210,220])
        for delta in ({"type":"Circle"},{"origin":"[-125, -105]"},{"width":True},
                      {"height":0},{"max_print_height":float("nan")},{"width":1001}):
            with self.subTest(delta=delta), self.assertRaises(WorkerError):
                other=deepcopy(model)
                other["printer_models"][0]["variants"][0]["printer_profiles"][0]["bed"].update(delta)
                stock_bed_size(other,profile["name"])
        with self.assertRaises(WorkerError):
            stock_bed_size(model,"unknown")

    def test_stock_process_metadata_is_bounded_and_inert(self):
        from slicer_worker.prusa3_worker_contract import stock_process_values
        values={"layer_height":0.2,"perimeters":3,"fill_density":{"value":15,"is_percent":True},
                "custom_gcode":"not returned"}
        document={"configuration":{"print_settings":values}}
        self.assertEqual(stock_process_values(document),
                         {"layer_height":.2,"wall_loops":3,"sparse_infill_density":15})
        for delta in ({"layer_height":float("nan")},{"perimeters":True},{"perimeters":20},
                      {"fill_density":{"value":15,"is_percent":False}}):
            other={"configuration":{"print_settings":{**values,**delta}}}
            with self.assertRaises(WorkerError):
                stock_process_values(other)
