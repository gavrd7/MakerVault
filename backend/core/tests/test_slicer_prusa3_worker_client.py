import base64
import threading
from unittest import TestCase
from unittest.mock import patch

from core.slicer_worker_client import run_remote_prusa3_stock_job, read_prusa3_stock_profiles, SlicerWorkerError
from slicer_worker.service import BoundedWorkerHTTPServer, Handler
from slicer_worker import service
from slicer_worker.tests.test_prusa3_worker_contract import fixture


class Prusa3WorkerClientTests(TestCase):
    def test_real_transport_and_profile_query(self):
        token = "x" * 40
        job = fixture()
        model = base64.b64decode(job["model"])
        output = b"M83\nG1 X10 Y10 E1\n"
        selection = job["prusa3_stock"]
        printer = selection["printer"]
        catalogue = {"version": job["engine_version"], "printers": [printer],
                     "printer": printer, "bed_size_mm":[250,210,220], "processes": [{"name": selection["process"],
                     "tools": [selection["tool"]], "materials": [selection["material"]]}]}
        current = {"engine": "prusaslicer", "version": job["engine_version"], "token": token,
                   "binary_sha256": "a"*64, "binary": "/unused"}
        requests = []
        def query(_current, _workdir, payload):
            requests.append(payload)
            if "stock" in payload:
                return {**catalogue,"process_values":{"layer_height":.2,"wall_loops":3,"sparse_infill_density":15}}
            return catalogue if "printer" in payload else {k: catalogue[k] for k in ("version", "printers")}
        def run(_current, _workdir, payload):
            self.assertEqual(base64.b64decode(payload["model"]), model)
            self.assertEqual(payload["prusa3_stock"], selection)
            self.assertNotIn("printer_profile", payload)
            return output
        server = BoundedWorkerHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}"
        with (patch("core.slicer_worker_client.worker_settings", return_value=(url, token)),
              patch.object(service, "configured_engines", return_value={"prusaslicer": current}),
              patch("slicer_worker.prusa3_worker_contract.query_prusa3_profiles", side_effect=query),
              patch("slicer_worker.prusa3_worker_contract.run_prusa3_job", side_effect=run)):
            self.assertEqual(read_prusa3_stock_profiles()["printers"], [printer])
            self.assertEqual(read_prusa3_stock_profiles(printer), catalogue)
            stock={key:selection[key] for key in ("process","tool","material")}
            result=read_prusa3_stock_profiles(printer,stock)
            self.assertEqual(result["process_values"],{"layer_height":.2,"wall_loops":3,"sparse_infill_density":15})
            with self.assertRaises(SlicerWorkerError):
                read_prusa3_stock_profiles(None,stock)
            self.assertEqual(run_remote_prusa3_stock_job(job["job_id"], model, selection), output)
            with self.assertRaises(SlicerWorkerError):
                run_remote_prusa3_stock_job(job["job_id"], model, {**selection, "printer":"--help"})
        self.assertEqual(len(requests), 3)
