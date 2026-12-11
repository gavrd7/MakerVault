"""Qualify native adhesion without losing signed Cura seam painting."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import secrets
from threading import Event
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from backend.core.slicer_cura_brush_regions import prepare_cura_brush_model
from backend.core.slicer_cura_preview_contract import (
    PREVIEW_OPT_IN,
    NOZZLE_CONTROLS_SCOPE, NOZZLE_PLACED_SCOPE, NOZZLE_SEAM_ADHESION_SCOPE, NOZZLE_SEAM_SCOPE, PREVIEW_PATH,
)
from backend.core.slicer_placed_stl import build_placed_stl
from backend.core.slicer_preview import generated_preview
from backend.core.tests.cura_test_transport import loopback
from scripts.check_cura_brush_preview import _brush, _cube, _seam_starts, _stl
from scripts.check_cura_nozzle_plate_controls import verify_paths
from scripts.check_cura_nozzle_variant import (
    MACHINE, MATERIAL, QUALITY, STOCK_VARIANT, STOCK_VARIANT_QUALITY, VARIANT, VARIANT_QUALITY, VERSION, _require,
)
from scripts.check_cura_prepared_nozzle import _native_witness
from slicer_worker import combined_service, cura_preview_service as worker, service
from slicer_worker.cura_placed_plate import signed_cura_plate
from slicer_worker.cura_version_store import read_qualified_cura_version

POSE = {"x_mm": 38, "y_mm": -34, "rotation_deg": 0, "scale_percent": 100}
CENTRE = (155.5, 83.5)
SEAM_LEFT = {0: (4, 5, 10, 11), 1: (6, 7, 8, 9)}
SEAM_RIGHT = {slot ^ 1: faces for slot, faces in SEAM_LEFT.items()}


def verify_seam_adhesion(raw, width, adhesion):
    native = _native_witness(raw, width, CENTRE, require_skirt=adhesion != "none")
    deposition = verify_paths(raw, width, adhesion, False)
    starts = dict(_seam_starts(generated_preview(raw.decode()), CENTRE, minimum=40))
    _require(native["layers"] == sum(starts.values()) == 50, "The painted cube lost its signed Standard layers.")
    return {"geometry": native, "deposition": deposition, "seam_starts": starts}


def verify(store):
    if store.name != "cura-versions":
        raise ValueError("Choose an isolated signed Cura version store.")
    runtime, record = read_qualified_cura_version(store, VERSION)
    receipt = record["source_receipt_sha256"]
    plate = signed_cura_plate(runtime, VERSION, MACHINE, receipt=receipt)
    triangles = _cube()
    stl = _stl(triangles)

    def encode(raw):
        return base64.b64encode(raw).decode("ascii")

    def atlas(annotations):
        data = prepare_cura_brush_model({**POSE, **annotations}, stl, bed_width=plate.width,
                                       bed_depth=plate.depth, tool_count=1, base_tool=0)
        return {"models": [encode(data.stl)], "brush": {"uv": encode(data.uv), "png": encode(data.png)}}

    plain = encode(build_placed_stl([(POSE, stl)], bed_width=plate.width, bed_depth=plate.depth))
    painted = {direction: atlas({"seam_paint": _brush(triangles, mask)})
               for direction, mask in (("left", SEAM_LEFT), ("right", SEAM_RIGHT))}
    support = atlas({"support_paint": _brush(triangles, {0: (0, 1)})})
    combined = atlas({"seam_paint": _brush(triangles, SEAM_LEFT), "support_paint": _brush(triangles, {0: (0, 1)})})
    token = secrets.token_urlsafe(32)
    finished = Event()

    class Handler(service.Handler):
        def do_POST(self):
            if self.path != PREVIEW_PATH:
                return self._json(404, {"error": "Not found."})
            try:
                combined_service.block_worker_outbound_connections()
                return super().do_POST()
            finally:
                finished.set()

    with (patch.object(combined_service, "INSTALLER_UID", os.geteuid()),
          patch.object(worker, "WORKER_UID", os.geteuid()),
          patch.object(worker, "ENGINE_STORE", store.parent),
          patch.object(service, "CURA_PREVIEW_SANDBOXED", True),
          patch.dict(os.environ, {PREVIEW_OPT_IN: "1", "SLICER_WORKER_TOKEN": token}),
          loopback(Handler) as origin):
        def request(payload):
            finished.clear()
            req = Request(origin + PREVIEW_PATH, data=json.dumps(payload).encode(),
                          headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
            try:
                with urlopen(req, timeout=90) as reply:
                    return reply.status, json.load(reply)
            except HTTPError as exc:
                with exc:
                    return exc.code, json.load(exc)
            finally:
                _require(finished.wait(5), "Signed seam test handler did not finish.")

        results = {}
        for width, variant, quality in ((.4, STOCK_VARIANT, STOCK_VARIANT_QUALITY), (.6, VARIANT, VARIANT_QUALITY)):
            selected = {"version": VERSION, "machine": MACHINE, "receipt": receipt, "quality": QUALITY,
                        "material": MATERIAL, "variant_path": variant, "variant_quality_path": quality}
            witnesses = {}
            source = None
            for adhesion in ("skirt", "brim", "none"):
                measured = {}
                for direction in ("plain", "left", "right"):
                    if direction == "plain":
                        wire = dict(selected, models=[plain], scope=NOZZLE_PLACED_SCOPE)
                        if adhesion != "skirt":
                            wire.update(scope=NOZZLE_CONTROLS_SCOPE, plate_controls={"adhesion": adhesion, "auto_supports": False})
                    else:
                        wire = dict(selected, **painted[direction], scope=NOZZLE_SEAM_SCOPE)
                        if adhesion != "skirt":
                            wire.update(scope=NOZZLE_SEAM_ADHESION_SCOPE, model_adhesion=adhesion)
                    status, result = request(wire)
                    _require(status == 200 and result["scope"] == wire["scope"] and result["receipt"] == receipt
                             and result["nozzle"]["diameter_mm"] == width
                             and result.get("model_adhesion") == wire.get("model_adhesion")
                             and result.get("brush_modes") == (None if direction == "plain" else ["seam"]),
                             f"Signed Cura seam + adhesion failed for {width} {adhesion} {direction}: {status} {result.get('error')}")
                    source = source or result["nozzle"]
                    _require(result["nozzle"] == source, "Signed nozzle digests changed during seam qualification.")
                    raw = base64.b64decode(result["gcode"], validate=True)
                    digest = hashlib.sha256(raw).hexdigest()
                    _require(digest == result["gcode_sha256"], "Native G-code digest changed.")
                    measured[direction] = {**verify_seam_adhesion(raw, width, adhesion), "gcode_sha256": digest}
                _require(measured["left"]["seam_starts"].get("left", 0) >= 48
                         and measured["right"]["seam_starts"].get("right", 0) >= 48
                         and measured["plain"]["seam_starts"] == {"right": 50},
                         f"Native seam did not follow only the selected mask: {width} {adhesion}.")
                _require(len({m["geometry"]["skirt_path_sha256"] for m in measured.values()}) == 1,
                         f"Seam painting changed real adhesion geometry: {width} {adhesion}.")
                witnesses[adhesion] = measured
            for bad in (dict(wire, **support), dict(wire, **combined),
                        dict(wire, scope=NOZZLE_SEAM_SCOPE), dict(wire, model_adhesion="raft"),
                        dict(wire, brush=dict(wire["brush"], auto_supports=1)),
                        dict(wire, models=wire["models"] * 2), dict(wire, cutters=[])):
                status, result = request(bad)
                _require(status == 422 and "gcode" not in result, f"Out-of-scope options returned G-code: HTTP {status}")
            results[str(width)] = witnesses
    return {"machine": MACHINE, "receipt": receipt, "variants": results, "printer_submission_verified": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", required=True, type=Path)
    print(json.dumps(verify(parser.parse_args().store.resolve()), indent=2, sort_keys=True))
