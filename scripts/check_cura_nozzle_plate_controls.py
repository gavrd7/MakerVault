"""Measure native Cura plate controls over the signed prepared worker HTTP route."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from backend.core.slicer_cura_preview_contract import NOZZLE_CONTROLS_SCOPE, NOZZLE_PLACED_SCOPE, PREVIEW_PATH
from backend.core.slicer_placed_stl import build_placed_stl
from backend.core.tests.cura_test_transport import loopback
from scripts.check_cura_brush_preview import _cantilever, _stl
from scripts.check_cura_nozzle_variant import (
    MACHINE, MATERIAL, QUALITY, STOCK_VARIANT, STOCK_VARIANT_QUALITY, VARIANT, VARIANT_QUALITY,
    VERSION, _auxiliary_paths, _cube_fixture, _require,
)
from slicer_worker import combined_service, cura_preview_service as worker, service
from slicer_worker.cura_placed_plate import signed_cura_plate
from slicer_worker.cura_version_store import read_qualified_cura_version


def verify_paths(raw, width, adhesion, supported):
    with TemporaryDirectory(prefix="makervault-cura-nozzle-controls-") as tmp:
        path = Path(tmp) / "slice.gcode"
        path.write_bytes(raw)
        return _auxiliary_paths(path, width, adhesion, supported)


def verify(store):
    if store.name != "cura-versions":
        raise ValueError("Choose an isolated signed Cura version store.")
    runtime, record = read_qualified_cura_version(store, VERSION)
    receipt = record["source_receipt_sha256"]
    plate = signed_cura_plate(runtime, VERSION, MACHINE, receipt=receipt)
    placement = {"x_mm": 10, "y_mm": 10, "rotation_deg": 0, "scale_percent": 100}
    payloads = {
        label: base64.b64encode(build_placed_stl([(placement, stl)], bed_width=plate.width, bed_depth=plate.depth)).decode()
        for label, stl in (("cube", _cube_fixture()), ("cantilever", _stl(_cantilever())))
    }
    token = secrets.token_urlsafe(32)

    class Handler(service.Handler):
        def do_POST(self):
            if self.path != PREVIEW_PATH:
                return self._json(404, {"error": "Not found."})
            combined_service.block_worker_outbound_connections()
            return super().do_POST()

    with (patch.object(combined_service, "INSTALLER_UID", os.geteuid()),
          patch.object(worker, "WORKER_UID", os.geteuid()),
          patch.object(worker, "ENGINE_STORE", store.parent),
          patch.object(service, "CURA_PREVIEW_SANDBOXED", True),
          patch.dict(os.environ, {worker.PREVIEW_OPT_IN: "1", "SLICER_WORKER_TOKEN": token}),
          loopback(Handler) as origin):
        def request(payload):
            req = Request(origin + PREVIEW_PATH, data=json.dumps(payload).encode(),
                          headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
            try:
                with urlopen(req, timeout=90) as reply:
                    return reply.status, json.load(reply)
            except HTTPError as exc:
                with exc:
                    return exc.code, json.load(exc)

        results = {}
        for width, variant, tool_quality in ((.4, STOCK_VARIANT, STOCK_VARIANT_QUALITY), (.6, VARIANT, VARIANT_QUALITY)):
            selected = {"version": VERSION, "machine": MACHINE, "receipt": receipt, "quality": QUALITY,
                        "material": MATERIAL, "variant_path": variant, "variant_quality_path": tool_quality}
            witnesses = {}
            for label, mesh in payloads.items():
                status, baseline = request(dict(selected, models=[mesh], scope=NOZZLE_PLACED_SCOPE))
                _require(status == 200 and "plate_controls" not in baseline, f"Legacy nozzle control failed ({status}).")
                for adhesion in ("skirt", "brim", "none"):
                    for auto in (False, True):
                        controls = {"adhesion": adhesion, "auto_supports": auto}
                        wire = dict(selected, scope=NOZZLE_CONTROLS_SCOPE, models=[mesh], plate_controls=controls)
                        status, answer = request(wire)
                        _require(status == 200 and answer["scope"] == NOZZLE_CONTROLS_SCOPE
                                 and answer["receipt"] == receipt and answer["plate_controls"] == controls
                                 and answer["nozzle"]["diameter_mm"] == width,
                                 f"Signed plate controls rejected for {width} {label} {controls}: {status} {answer.get('error')}")
                        raw = base64.b64decode(answer["gcode"], validate=True)
                        digest = hashlib.sha256(raw).hexdigest()
                        _require(digest == answer["gcode_sha256"], "Native G-code digest changed.")
                        if adhesion == "skirt" and not auto:
                            _require(digest == baseline["gcode_sha256"], "Explicit skirt and supports-off changed signed defaults.")
                        report = verify_paths(raw, width, adhesion, auto and label == "cantilever")
                        witnesses[f"{label}-{adhesion}-{auto}"] = {**report, "gcode_sha256": digest}
            for bad in (dict(wire, scope=NOZZLE_PLACED_SCOPE), dict(wire, models=wire["models"] * 2),
                        dict(wire, brush={}), dict(wire, cutters=[]),
                        dict(wire, plate_controls={"adhesion": "raft", "auto_supports": True}),
                        dict(wire, plate_controls={"adhesion": "skirt", "auto_supports": 1})):
                status, result = request(bad)
                _require(status == 422 and "gcode" not in result, f"Out-of-scope options returned G-code: HTTP {status}")
            results[str(width)] = witnesses
    return {"machine": MACHINE, "receipt": receipt, "variants": results, "printer_submission_verified": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", required=True, type=Path)
    print(json.dumps(verify(parser.parse_args().store.resolve()), indent=2, sort_keys=True))
