"""HTTP qualification of the reviewed Prusa 3 version in a disposable worker."""
import base64
import hashlib
import json
import os
import threading
import urllib.error
import urllib.request

from slicer_worker.service import BoundedWorkerHTTPServer, Handler
from slicer_worker.tests.test_prusa3_worker_contract import fixture
from slicer_worker.prusa_gcode_audit import audit_prusa_positive_e


def main():
    server = BoundedWorkerHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}"
    auth = {"Authorization": "Bearer " + os.environ["SLICER_WORKER_TOKEN"],
            "Content-Type": "application/json"}
    def post(job, headers=auth, path="/v1/slice"):
        request = urllib.request.Request(url + path,
            data=json.dumps(job).encode(), headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as exc:
            return exc.code, json.load(exc)
    try:
        with urllib.request.urlopen(url + "/health", timeout=10) as response:
            health = json.load(response)
        assert health["engines"]["prusaslicer"]["version"] == "3.0.0-beta1"
        job = fixture()
        query = {"engine": "prusaslicer", "engine_version": "3.0.0-beta1"}
        assert post(query, headers={}, path="/v1/prusa3/profiles")[0] == 403
        status, catalogue = post(query, path="/v1/prusa3/profiles")
        assert status == 200, (status, catalogue)
        printer = job["prusa3_stock"]["printer"]
        assert printer in catalogue["printers"]
        status, options = post({**query, "printer": printer}, path="/v1/prusa3/profiles")
        assert status == 200, (status, options)
        assert options["bed_size_mm"] == [250,210,220], options["bed_size_mm"]
        row = next(row for row in options["processes"] if row["name"] == job["prusa3_stock"]["process"])
        assert job["prusa3_stock"]["tool"] in row["tools"]
        assert job["prusa3_stock"]["material"] in row["materials"]
        status, metadata = post({**query,"printer":printer,"stock":{
            key:job["prusa3_stock"][key] for key in ("process","tool","material")
        }},path="/v1/prusa3/profiles")
        assert status==200,(status,metadata)
        assert set(metadata["process_values"])=={"layer_height","wall_loops","sparse_infill_density"}
        assert metadata["process_values"]["layer_height"]==0.20,metadata["process_values"]
        assert post({**query,"printer":printer,"stock":{"process":"--help","tool":"no tool","material":"PLA"}},
                    path="/v1/prusa3/profiles")[0]==422
        print("Verified native stock process defaults:",metadata["process_values"])
        assert post({**query, "printer": "--help"}, path="/v1/prusa3/profiles")[0] == 422
        print("Authenticated native catalogue query passed:", len(catalogue["printers"]), "stock printers,", len(options["processes"]), "compatible processes")
        assert post(job, headers={})[0] == 403
        assert post({**job, "printer_profile": "raw INI"})[0] == 422
        assert post({**job, "engine_version": "2.9.8"})[0] == 422
        status, reply = post(job)
        assert status == 200, (status, reply)
        data = base64.b64decode(reply["gcode"], validate=True)
        assert reply["status"] == "completed" and reply["bytes"] == len(data)
        assert reply["sha256"] == hashlib.sha256(data).hexdigest()
        counts = audit_prusa_positive_e(data)
        assert counts["positive_e_moves"] >= 20
        print("Authenticated /v1/slice exact stock JSON passed:", counts)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


if __name__ == "__main__":
    main()
