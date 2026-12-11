"""Check receipt-bound signed Cura nozzle selection at the real worker endpoint."""
import argparse
import base64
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

from backend.core.slicer_cura_preview_contract import PREVIEW_OPT_IN, PREVIEW_PATH
from backend.core.slicer_cura_brush_regions import prepare_cura_brush_model
from backend.core.slicer_preview import generated_preview
from scripts.check_cura_brush_preview import _brush, _cube, _seam_starts, _stl
from backend.core.slicer_placed_stl import build_placed_stl
from backend.core.tests.cura_test_transport import loopback
from scripts.check_cura_nozzle_variant import (
    MACHINE, MATERIAL, QUALITY, STOCK_VARIANT, STOCK_VARIANT_QUALITY, VARIANT, VARIANT_QUALITY, VERSION,
    _cube_fixture, _require, _surface_paths,
)
from slicer_worker import combined_service, cura_preview_service as worker, service
from slicer_worker.cura_placed_plate import signed_cura_plate
from slicer_worker.cura_resource_manifest import read_cura_resource_manifest
from slicer_worker.cura_toolpath_audit import inspect_cura_gcode_tools
from slicer_worker.cura_version_store import read_qualified_cura_version


def _native_witness(raw, width, centre, *, pair=False, require_skirt=True):
    points, skirt = [], []
    layers = set()
    cx, cy = centre
    region = (cx - 10.05, cy - 10.05, cx + 10.05, cy + 10.05)

    def observe(tool, start, end, z, feature, extrusion):
        _require(tool == 0, "A single-tool job changed tool.")
        if feature == b"SKIRT" and (not pair or all(
                abs(x - cx) <= 23 and abs(y - cy) <= 23 for x, y in (start, end))):
            skirt.append((z, *sorted((start, end))))
        if feature == b"WALL-OUTER" and (not pair or all(
                region[0] <= x <= region[2] and region[1] <= y <= region[3] for x, y in (start, end))):
            layers.add(z)
            if z == 1:
                points.extend((start, end))

    with TemporaryDirectory(prefix="makervault-cura-prepared-audit-") as scratch:
        output = Path(scratch) / "native.gcode"
        output.write_bytes(raw)
        inspect_cura_gcode_tools(output, _observe_flow=observe)
        surfaces = _surface_paths(output, width, 15 * width, region=region if pair else None)
    _require(len(points) >= 4 and (not require_skirt or len(skirt) >= 30), "Prepared placement lost its walls or skirt.")
    xy = []
    for i, expected in enumerate(centre):
        extent = min(p[i] for p in points), max(p[i] for p in points)
        _require(abs(sum(extent) / 2 - expected) < .015, f"Native engine moved the prepared part: {extent}.")
        _require(abs(extent[1] - extent[0] - (20 - width)) < .03,
                 f"Wrong wall span for the signed nozzle: {extent}")
        xy.append([round(x, 3) for x in extent])
    _require(len(layers) >= 30 and all(math.isclose(b - a, .2, abs_tol=.001)
                                      for a, b in zip(sorted(layers), sorted(layers)[1:])),
             "Prepared placement lost the signed 0.20 mm Standard process.")
    return {"wall_bounds_mm": xy, "layers": len(layers), "surfaces": surfaces, "skirt_endpoints": 2 * len(skirt),
            "skirt_path_sha256": hashlib.sha256(json.dumps(sorted(skirt)).encode()).hexdigest()}


def verify(store):
    if store.name != "cura-versions":
        raise ValueError("Choose the isolated signed cura-versions test store.")
    runtime, record = read_qualified_cura_version(store, VERSION)
    receipt = record["source_receipt_sha256"]
    plate = signed_cura_plate(runtime, VERSION, MACHINE, receipt=receipt)
    manifest = read_cura_resource_manifest(runtime, VERSION)
    x, y = 38, -34

    def model_at(px, py):
        placed = build_placed_stl([(dict(x_mm=px, y_mm=py, rotation_deg=0, scale_percent=100), _cube_fixture())],
                                  bed_width=plate.width, bed_depth=plate.depth)
        return base64.b64encode(placed).decode("ascii")

    model = model_at(x, y)
    wire = {"scope": worker.NOZZLE_PLACED_SCOPE, "version": VERSION, "machine": MACHINE,
            "receipt": receipt, "quality": QUALITY, "material": MATERIAL, "models": [model]}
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
        def submit(request, auth=token):
            req = Request(origin + PREVIEW_PATH, data=json.dumps(request).encode("utf-8"),
                          headers={"Authorization": "Bearer " + auth, "Content-Type": "application/json"})
            try:
                with urlopen(req, timeout=90) as response:
                    return response.status, json.load(response)
            except HTTPError as exc:
                with exc:
                    return exc.code, json.load(exc)

        results = {}
        for width, variant, tool_quality in ((.4, STOCK_VARIANT, STOCK_VARIANT_QUALITY),
                                             (.6, VARIANT, VARIANT_QUALITY)):
            request = dict(wire, variant_path=variant, variant_quality_path=tool_quality)
            status, result = submit(request)
            _require(status == 200, f"Worker did not admit the signed nozzle: {status} {result}")
            expected = {"resource": variant, "sha256": manifest[variant], "diameter_mm": width,
                        "tool_quality_resource": tool_quality, "tool_quality_sha256": manifest[tool_quality]}
            _require(result["scope"] == worker.NOZZLE_PLACED_SCOPE and result["preview_only"] is True
                     and result["engine"] == "cura" and result["receipt"] == receipt
                     and result["variant_path"] == variant and result["variant_quality_path"] == tool_quality
                     and result["nozzle"] == expected, "Worker did not retain exact verified nozzle provenance.")
            raw = base64.b64decode(result["gcode"], validate=True)
            digest = hashlib.sha256(raw).hexdigest()
            _require(digest == result["gcode_sha256"], "Worker native bytes changed on transport.")
            evidence = _native_witness(raw, width, (plate.width / 2 + x, plate.depth / 2 + y))
            results[str(width)] = {**evidence, "gcode_sha256": digest, "nozzle": expected}
            pair_positions = ((-44, -25), (47, 31))
            status, pair = submit(dict(request, models=[model_at(*xy) for xy in pair_positions]))
            _require(status == 200, f"Signed pair did not slice: {status} {str(pair)[:250]}")
            counts = pair.get("nozzle_model_wall_moves", [])
            _require(len(counts) == 2 and min(counts) >= 100 and pair["nozzle"] == expected,
                     "The signed pair lacks distinct per-model native wall evidence.")
            raw_pair = base64.b64decode(pair["gcode"], validate=True)
            pair_digest = hashlib.sha256(raw_pair).hexdigest()
            _require(pair["gcode_sha256"] == pair_digest and pair["receipt"] == receipt,
                     "Prepared pair lost signed provenance or G-code integrity.")
            results[str(width)]["pair"] = {
                "wall_moves": counts, "gcode_sha256": pair_digest,
                "models": [_native_witness(raw_pair, width, (plate.width / 2 + px, plate.depth / 2 + py), pair=True)
                           for px, py in pair_positions],
            }
        seam_results = {}
        centre = (plate.width / 2 + x, plate.depth / 2 + y)
        tri = _cube()
        for width, variant, tool_quality in ((.4, STOCK_VARIANT, STOCK_VARIANT_QUALITY),
                                             (.6, VARIANT, VARIANT_QUALITY)):
            seam_request = dict(wire, variant_path=variant, variant_quality_path=tool_quality)
            baseline_status, baseline = submit(seam_request)
            _require(baseline_status == 200, "Could not recreate the unpainted control.")
            native = base64.b64decode(baseline["gcode"], validate=True)
            witness = _native_witness(native, width, centre)
            plain = _seam_starts(generated_preview(native.decode()), centre, minimum=40)
            measures = {"unpainted": dict(plain)}
            placement = {"x_mm": x, "y_mm": y, "rotation_deg": 0, "scale_percent": 100}
            source = _stl(tri)
            for direction, mask in (("left", {0: (4, 5, 10, 11), 1: (6, 7, 8, 9)}),
                                    ("right", {0: (6, 7, 8, 9), 1: (4, 5, 10, 11)})):
                paint = prepare_cura_brush_model(
                    {**placement, "seam_paint": _brush(tri, mask)}, source,
                    bed_width=plate.width, bed_depth=plate.depth, tool_count=1, base_tool=0,
                )
                encode = lambda raw: base64.b64encode(raw).decode("ascii")
                request_painted = dict(seam_request, scope=worker.NOZZLE_SEAM_SCOPE, models=[encode(paint.stl)],
                                       brush={"uv": encode(paint.uv), "png": encode(paint.png)})
                status, result = submit(request_painted)
                _require(status == 200 and result["scope"] == worker.NOZZLE_SEAM_SCOPE
                         and result["nozzle"] == baseline["nozzle"] and result["brush_modes"] == ["seam"]
                         and result["receipt"] == receipt and "brush" not in result,
                         f"Unverified signed nozzle seam response: {status} {str(result)[:200]}")
                raw = base64.b64decode(result["gcode"], validate=True)
                preview = generated_preview(raw.decode("utf-8"))
                seams = _seam_starts(preview, centre, minimum=40)
                _require(seams[direction] >= .90 * seams.total() and (direction != "left" or plain["left"] == 0),
                         f"Native Cura seam did not respond to the signed {direction} mask.")
                measured = _native_witness(raw, width, centre)
                _require(measured["layers"] == witness["layers"]
                         and measured["wall_bounds_mm"] == witness["wall_bounds_mm"]
                         and measured["skirt_path_sha256"] == witness["skirt_path_sha256"]
                         and not any(key.startswith("SUPPORT") for key in preview["feature_counts"]),
                         "Seam paint changed nozzle geometry, layer schedule, skirt or supports.")
                measures[direction] = {"starts": dict(seams), "gcode_sha256": result["gcode_sha256"]}
            support = prepare_cura_brush_model(
                {**placement, "support_paint": _brush(tri, {0: (0, 1)})}, source,
                bed_width=plate.width, bed_depth=plate.depth, tool_count=1, base_tool=0,
            )
            wrong_mask = dict(request_painted, models=[encode(support.stl)],
                              brush={"uv": encode(support.uv), "png": encode(support.png)})
            for bad in (wrong_mask, dict(request_painted, brush=dict(request_painted["brush"], auto_supports=1)),
                        dict(request_painted, models=request_painted["models"] * 2),
                        dict(request_painted, scope=worker.NOZZLE_PLACED_SCOPE)):
                status, result = submit(bad)
                _require(status == 422 and "gcode" not in result, "An unqualified seam combination produced output.")
            seam_results[str(width)] = measures

        cases = (
            ("wrong_token", request, "wrong-token", 403),
            ("mismatched_receipt", dict(request, receipt="0" * 64), token, 422),
            ("mismatched_tool_quality", dict(request, variant_quality_path=STOCK_VARIANT_QUALITY), token, 422),
            ("wrong_printer", dict(request, machine="creality_ender3v2neo"), token, 422),
            ("unsupported_material", dict(request, material="materials/generic_petg_175.xml.fdm_material"), token, 422),
            ("too_many_models", dict(request, models=[model, model, model]), token, 422),
            ("traversal", dict(request, variant_path="variants/../creality/test.inst.cfg"), token, 422),
            ("legacy_scope_with_variant", dict(request, scope=worker.PLACED_SCOPE), token, 422),
            ("arbitrary_setting", dict(request, supports=True), token, 422),
        )
        for name, candidate, auth, expected in cases:
            status, result = submit(candidate, auth)
            _require(status == expected and "gcode" not in result, f"Rejected nozzle scope produced output: {name}")
        edge_checks = []
        for name, coords in (("skirt_off_bed", (10.5 - plate.width / 2, 0)),
                             ("skirt_in_signed_exclusion", (0, 20.5 - plate.depth / 2))):
            status, result = submit(dict(request, models=[model_at(*coords)]))
            _require(status == 422 and result == {"reason": "cura-plate-placement"},
                     f"Native skirt did not fail closed at {name}: {status}")
            edge_checks.append(name)
        legacy_status, legacy = submit(dict(wire, scope=worker.PLACED_SCOPE))
        _require(legacy_status == 200 and legacy["scope"] == worker.PLACED_SCOPE and "nozzle" not in legacy
                 and legacy["gcode_sha256"] not in (case["gcode_sha256"] for case in results.values()),
                 "Existing plain placement did not keep its original distinct contract.")
    return {"machine": MACHINE, "receipt": receipt, "variants": results, "rejects": [case[0] for case in cases] + edge_checks,
            "legacy_gcode_sha256": legacy["gcode_sha256"], "native_seam": seam_results, "printer_submission_verified": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, required=True)
    print(json.dumps(verify(parser.parse_args().store.resolve()), sort_keys=True, indent=2))
