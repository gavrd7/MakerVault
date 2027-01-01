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
