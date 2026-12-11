"""Measure signed Cura nozzle support paint in the real prepared worker."""
import argparse
import base64
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from backend.core.slicer_cura_brush_regions import prepare_cura_brush_model
from backend.core.slicer_cura_preview_contract import PREVIEW_OPT_IN, NOZZLE_SEAM_SUPPORT_SCOPE, PREVIEW_PATH
from backend.core.slicer_placed_stl import build_placed_stl
from backend.core.tests.cura_test_transport import loopback
from scripts.check_cura_brush_preview import _brush, _cantilever, _stl
from scripts.check_cura_nozzle_variant import (
    MACHINE, MATERIAL, QUALITY, STOCK_VARIANT, STOCK_VARIANT_QUALITY, VARIANT, VARIANT_QUALITY,
    VERSION, _auxiliary_paths, _require,
)
from slicer_worker import combined_service, cura_preview_service as worker, service
from slicer_worker.cura_placed_plate import signed_cura_plate
from slicer_worker.cura_toolpath_audit import inspect_cura_gcode_tools
from slicer_worker.cura_version_store import read_qualified_cura_version


def encode(data):
    return base64.b64encode(data).decode("ascii")


SEAM_LEFT = {0: (18, 19), 1: (0, 1, 2, 3, 4, 5, 6, 7, 10, 11, 14, 15)}
SEAM_RIGHT = {slot ^ 1: faces for slot, faces in SEAM_LEFT.items()}


def verify_support_paths(raw, width, enabled, *, adhesion="skirt"):
    model_segments = []
    support_segments = []
    first_outer = {}
    layers = set()
    skirt_layers = set()
    first_full_wall = []

    def observe(tool, start, end, z, feature, _delta):
        _require(tool == 0, "Signed single-nozzle paint switched native tool.")
        if feature in (b"WALL-OUTER", b"WALL-INNER"):
            model_segments.append((feature.decode("ascii"), z, *sorted((start, end))))
            if feature == b"WALL-OUTER":
                layers.add(z)
                first_outer.setdefault(z, start[0])
                if z == 9:
                    first_full_wall.extend((start, end))
        if feature == b"SUPPORT" or feature.startswith(b"SUPPORT-"):
            support_segments.append((feature.decode("ascii"), z, *sorted((start, end))))
        if feature == b"SKIRT":
            skirt_layers.add(z)

    with TemporaryDirectory(prefix="makervault-nozzle-support-paint-") as tmp:
        output = Path(tmp) / "slice.gcode"
        output.write_bytes(raw)
        report = _auxiliary_paths(output, width, adhesion, enabled, support_only=adhesion == "skirt")
        inspect_cura_gcode_tools(output, _observe_flow=observe)
    _require(len(layers) == 60 and all(math.isclose(b - a, .2, abs_tol=.001)
                                       for a, b in zip(sorted(layers), sorted(layers)[1:])),
             "Support paint changed model layers.")
    if adhesion == "skirt":
        _require(skirt_layers == {.2, .4, .6}, "Support paint lost the signed model skirt.")
    _require(first_full_wall, "Support paint dropped the cantilever roof model walls.")
    limits = [[round(min(p[axis] for p in first_full_wall), 3), round(max(p[axis] for p in first_full_wall), 3)]
              for axis in (0, 1)]
    _require(all(abs((lo + hi) / 2 - 127.5) < .015 and abs(hi - lo - (20 - width)) < .025
                 for lo, hi in limits), "Model width or placement changed.")
    return {**report, "native_model_wall_bounds_mm": limits, "layers": len(layers),
            "seam_starts": dict(Counter("left" if x < 119.5 else "right" for x in first_outer.values())),
            "support_geometry_sha256": hashlib.sha256(json.dumps(sorted(support_segments)).encode()).hexdigest(),
            "model_walls_sha256": hashlib.sha256(json.dumps(sorted(model_segments)).encode()).hexdigest()}


def verify(store, *, combined=False):
    if store.name != "cura-versions":
        raise ValueError("Choose an isolated signed Cura version store.")
    runtime, record = read_qualified_cura_version(store, VERSION)
    receipt = record["source_receipt_sha256"]
    plate = signed_cura_plate(runtime, VERSION, MACHINE, receipt=receipt)
    tri = _cantilever()
    src = _stl(tri)
    placement = {"x_mm": 10, "y_mm": 10, "rotation_deg": 0, "scale_percent": 100}
    plain = build_placed_stl([(placement, src)], bed_width=plate.width, bed_depth=plate.depth)
    common = {"version": VERSION, "machine": MACHINE, "receipt": receipt, "quality": QUALITY, "material": MATERIAL}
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
          patch.dict(os.environ, {PREVIEW_OPT_IN: "1", "SLICER_WORKER_TOKEN": token}),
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

        def sliced(wire, receipt, width, expected_modes, supported):
            status, answer = request(wire)
            _require(status == 200 and answer["scope"] == wire["scope"] and answer["receipt"] == receipt
                     and answer["nozzle"]["diameter_mm"] == width and answer.get("brush_modes") == expected_modes
                     and not {"brush", "_brush", "uv", "png"}.intersection(answer),
                     f"Signed nozzle paint request failed for {width} mm: HTTP {status}")
            raw = base64.b64decode(answer["gcode"], validate=True)
            digest = hashlib.sha256(raw).hexdigest()
            _require(digest == answer["gcode_sha256"], "Native support G-code lost its digest.")
            return {**verify_support_paths(raw, width, supported), "gcode_sha256": digest}

        results = {}
        for width, variant, tool_quality in ((.4, STOCK_VARIANT, STOCK_VARIANT_QUALITY),
                                             (.6, VARIANT, VARIANT_QUALITY)):
            selected = dict(common, variant_path=variant, variant_quality_path=tool_quality)
            cases = {}
            combined_cases = {}
            for label, mask, auto, supported in (
                ("off", None, False, False), ("enforcer", {0: (12, 13)}, False, True),
                ("automatic", {1: (8, 9)}, True, True), ("blocker", {1: (12, 13)}, True, False),
            ):
                wire = dict(selected, scope=worker.NOZZLE_PLACED_SCOPE, models=[encode(plain)])
                if mask is not None:
                    side = prepare_cura_brush_model({**placement, "support_paint": _brush(tri, mask)}, src,
                                                    bed_width=plate.width, bed_depth=plate.depth,
                                                    tool_count=1, base_tool=0)
                    wire.update(scope=worker.NOZZLE_SUPPORT_SCOPE, models=[encode(side.stl)],
                                brush={"uv": encode(side.uv), "png": encode(side.png), "auto_supports": auto})
                cases[label] = sliced(wire, receipt, width, ["support"] if mask is not None else None, supported)
                if not combined or mask is None:
                    continue
                related = {"support_only": cases[label]}
                for direction, seam_mask in (("left", SEAM_LEFT), ("right", SEAM_RIGHT)):
                    side = prepare_cura_brush_model(
                        {**placement, "seam_paint": _brush(tri, seam_mask), "support_paint": _brush(tri, mask)},
                        src, bed_width=plate.width, bed_depth=plate.depth, tool_count=1, base_tool=0,
                    )
                    combined_wire = dict(selected, scope=NOZZLE_SEAM_SUPPORT_SCOPE, models=[encode(side.stl)],
                                         brush={"uv": encode(side.uv), "png": encode(side.png), "auto_supports": auto})
                    related[direction] = sliced(combined_wire, receipt, width, ["seam", "support"], supported)
                _require(related["left"]["seam_starts"].get("left", 0) >= 54
                         and related["right"]["seam_starts"].get("right", 0) >= 54
                         and related["support_only"]["seam_starts"].get("right", 0) >= 54,
                         f"Mirrored cantilever paint did not steer the native seam: {width} {label}")
                _require(len({e["support_geometry_sha256"] for e in related.values()}) == 1,
                         f"Mirrored seam paint changed deposited support geometry: {width} {label}")
                combined_cases[label] = related
            _require(cases["off"]["gcode_sha256"] == cases["blocker"]["gcode_sha256"],
                     "Blocking painted supports did not restore the exact supports-off output.")
            _require(cases["enforcer"]["gcode_sha256"] == cases["automatic"]["gcode_sha256"],
                     "The enforcer did not reproduce the matching automatic native support.")
            _require(len({case["model_walls_sha256"] for case in cases.values()}) == 1,
                     "Painted supports changed the prepared model wall deposition paths.")
            seam = prepare_cura_brush_model({**placement, "seam_paint": _brush(tri, {0: (18, 19)})}, src,
                                            bed_width=plate.width, bed_depth=plate.depth,
                                            tool_count=1, base_tool=0)
            wrong_mode = dict(wire, models=[encode(seam.stl)],
                              brush={"uv": encode(seam.uv), "png": encode(seam.png), "auto_supports": False})
            for bad in (wrong_mode, dict(wire, scope=worker.NOZZLE_SEAM_SCOPE),
                        dict(wire, scope=worker.NOZZLE_PLACED_SCOPE), dict(wire, models=wire["models"] * 2)):
                status, reply = request(bad)
                _require(status == 422 and "gcode" not in reply, "Unsupported nozzle brush scope emitted G-code.")
            if combined:
                for bad in (dict(wire, scope=NOZZLE_SEAM_SUPPORT_SCOPE), wrong_mode | {"scope": NOZZLE_SEAM_SUPPORT_SCOPE},
                            dict(combined_wire, scope=worker.NOZZLE_SUPPORT_SCOPE),
                            dict(combined_wire, models=combined_wire["models"] * 2)):
                    status, reply = request(bad)
                    _require(status == 422 and "gcode" not in reply, "Wrong-mode or multi-model combined scope sliced.")
            results[str(width)] = {"controls": cases, "combined": combined_cases} if combined else cases
    return {"machine": MACHINE, "receipt": receipt, "variants": results, "printer_submission_verified": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", required=True, type=Path)
    parser.add_argument("--combined", action="store_true", help="Measure the independent seam and support effects.")
    args = parser.parse_args()
    print(json.dumps(verify(args.store.resolve(), combined=args.combined), indent=2, sort_keys=True))
