"""Native signed nozzle witnesses across different Cura printer families."""
import argparse
import base64
import hashlib
import json
import math
import os
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from backend.core.slicer_cura_preview_contract import (
    PREVIEW_OPT_IN,
    NOZZLE_CONTROLS_SCOPE, NOZZLE_PLACED_SCOPE, PREVIEW_PATH, preview_nozzle_selection,
)
from backend.core.slicer_placed_stl import build_placed_stl
from backend.core.tests.cura_test_transport import loopback
from scripts.check_cura_nozzle_variant import MATERIAL, VERSION, _cube_fixture, _require, _surface_paths
from slicer_worker import combined_service, cura_preview_service as worker, service
from slicer_worker.cura_placed_plate import signed_cura_plate
from slicer_worker.cura_profile_service import read_installed_cura_profiles
from slicer_worker.cura_toolpath_audit import inspect_cura_gcode_tools
from slicer_worker.cura_version_store import read_qualified_cura_version

# Independent fixture expectations from the signed definitions.
PROFILES = {
    "artillery_sidewinder_x1": ("quality/artillery/artillery_global_standard.inst.cfg", 1.1, 15, (300, 300), 3),
    "sovol_sv06": ("quality/sovol/sovol_planetary_global_standard.inst.cfg", 1, 100 / 15, (220, 220), 2),
    "creality_ender3v2neo": ("quality/creality/base/base_global_standard.inst.cfg", 1, 15, (230, 230), 2),
}
POSES = ((24, -23), (-43, 31))


def witness(raw, machine, diameter, count):
    _, width_factor, infill_factor, bed, wall_count = PROFILES[machine]
    width = diameter * width_factor
    centres = [(bed[0] / 2 + x, bed[1] / 2 + y) for x, y in POSES[:count]]
    walls = [[] for _ in centres]
    inner = [0 for _ in centres]
    layers = [set() for _ in centres]
    skirts = set()
    transition = [[] for _ in centres]
    # The lines preset emits a different FILL class on the final infill
    # layer directly below the five-layer roof. Measure that separately.
    line_transition_z = 9.0 if infill_factor < 10 else None

    def flow(tool, a, b, z, feature, extrusion):
        _require(tool == 0 and not feature.startswith(b"SUPPORT"), "Unexpected tool or support in plain nozzle output.")
        if feature == b"SKIRT":
            skirts.add(z)
        if feature == b"FILL" and z == line_transition_z:
            distance = math.dist(a, b)
            if distance >= 4:
                for i, (cx, cy) in enumerate(centres):
                    if all(abs(x - cx) < 10.1 and abs(y - cy) < 10.1 for x, y in (a, b)):
                        transition[i].append(extrusion * math.pi * .875 ** 2 / (.2 * distance))
        if feature not in (b"WALL-OUTER", b"WALL-INNER"):
            return
        for i, (cx, cy) in enumerate(centres):
            if all(abs(x - cx) < 10.1 and abs(y - cy) < 10.1 for x, y in (a, b)):
                if feature == b"WALL-OUTER":
                    layers[i].add(z)
                    if z == 1:
                        walls[i].extend((a, b))
                elif z == 1:
                    inner[i] += 1

    with TemporaryDirectory(prefix="cura-cross-brand-nozzle-") as tmp:
        output = Path(tmp) / "native.gcode"
        output.write_bytes(raw)
        inspect_cura_gcode_tools(output, _observe_flow=flow)
        paths = [_surface_paths(output, width, width * infill_factor,
                                region=(x - 10.1, y - 10.1, x + 10.1, y + 10.1),
                                last_regular_fill_z=8.8 if line_transition_z else None) for x, y in centres]
    models = []
    for points, levels, inner_count, centre, surface in zip(walls, layers, inner, centres, paths, strict=True):
        _require(len(points) >= 8 and len(levels) == 50 and inner_count == 4 * (wall_count - 1),
                 f"Signed Cura model lost its walls/layers: {len(points)} {len(levels)} {inner_count}")
        bounds = [[min(p[i] for p in points), max(p[i] for p in points)] for i in (0, 1)]
        _require(all(abs((lo + hi) / 2 - c) < .02 and abs(hi - lo - (20 - width)) < .03
                     for (lo, hi), c in zip(bounds, centre, strict=True)),
                 f"Native path width or placement is wrong: {bounds!r}")
        models.append({"centre_mm": list(centre), "bounds_mm": bounds, "layers": len(levels),
                       "walls": wall_count, "surfaces": surface})
    if line_transition_z:
        for model, flows in zip(models, transition, strict=True):
            _require(len(flows) >= 20 and all(abs(value - .6 * width) < .02 for value in flows),
                     "The signed lines infill lost its distinct roof transition paths.")
            model["roof_transition"] = {"z_mm": line_transition_z, "paths": len(flows), "width_mm": .6 * width}
    _require(skirts == {.2, .4, .6}, "The signed default native skirt was lost.")
    return {"models": models, "skirt_layers_mm": sorted(skirts)}


def verify(store):
    if store.name != "cura-versions":
        raise ValueError("Choose an isolated signed Cura version store.")
    runtime, record = read_qualified_cura_version(store, VERSION)
    receipt = record["source_receipt_sha256"]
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
                _require(finished.wait(5), "The signed nozzle handler did not finish.")

        results = {}
        rejected_display_metadata = False
        for machine, (quality, _, _, _, _) in PROFILES.items():
            selection = {"version": VERSION, "machine": machine, "quality": quality, "material": MATERIAL}
            catalogue = read_installed_cura_profiles(store.parent, {
                **selection, "action": "nozzle-options", "engine": "cura", "receipt": receipt,
            })
            sizes = {"artillery_sidewinder_x1": (.3, .6), "sovol_sv06": (.5, .6),
                     "creality_ender3v2neo": (.5,)}[machine]
            options = [row for row in catalogue["options"] if row["nozzle"]["diameter_mm"] in sizes]
            _require(tuple(item["nozzle"]["diameter_mm"] for item in options) == sizes,
                     f"Missing signed {machine} nozzle choices.")
            plate = signed_cura_plate(runtime, VERSION, machine, receipt=receipt)
            meshes = [base64.b64encode(build_placed_stl(
                [({"x_mm": x, "y_mm": y, "rotation_deg": 0, "scale_percent": 100}, _cube_fixture())],
                bed_width=plate.width, bed_depth=plate.depth,
            )).decode() for x, y in POSES]
            cases = {}
            for option in options:
                source = option["nozzle"]
                diameter = source["diameter_mm"]
                _require(source["plain_only"] is True, "Advanced capabilities were not witnessed.")
                # Catalogue rows also carry signed display metadata. Only
                # the exact two recipe selectors belong in the slice request.
                selectors = preview_nozzle_selection(option["variant_path"], option["variant_quality_path"])
                cases[str(diameter)] = {"source": source}
                for count in ((1,) if machine == "creality_ender3v2neo" else (1, 2)):
                    wire = dict(selection, **selectors, scope=NOZZLE_PLACED_SCOPE, receipt=receipt, models=meshes[:count])
                    status, report = request(wire)
                    _require(status == 200 and report["nozzle"] == source and report["receipt"] == receipt,
                             f"Signed {machine} {diameter} rejected: {status} {report.get('error')}")
                    if not rejected_display_metadata:
                        status, rejected = request(dict(wire, variant_name=option["variant_name"]))
                        _require(status == 422 and "gcode" not in rejected,
                                 "Display-only catalogue metadata entered the signed slice request.")
                        rejected_display_metadata = True
                    raw = base64.b64decode(report["gcode"], validate=True)
                    digest = hashlib.sha256(raw).hexdigest()
                    _require(report["gcode_sha256"] == digest, "Native signed G-code digest changed.")
                    if count == 2:
                        _require(report.get("nozzle_model_wall_moves") == [200, 200], "Both named models must retain their walls.")
                    cases[str(diameter)][str(count)] = {**witness(raw, machine, diameter, count), "gcode_sha256": digest}
                status, report = request(dict(wire, scope=NOZZLE_CONTROLS_SCOPE,
                                              plate_controls={"adhesion": "brim", "auto_supports": False}))
                _require(status == 422 and "gcode" not in report, "An unqualified advanced nozzle request sliced.")
                wrong = next(row["variant_quality_path"] for row in catalogue["options"]
                             if row["nozzle"]["diameter_mm"] != diameter)
                status, report = request(dict(wire, variant_quality_path=wrong))
                _require(status == 422 and "gcode" not in report, "Mispaired nozzle and tool quality sliced.")
            results[machine] = cases
    return {"receipt": receipt, "machine_results": results,
            "catalogue_display_metadata_rejected": rejected_display_metadata, "printer_submission_verified": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", required=True, type=Path)
    print(json.dumps(verify(parser.parse_args().store.resolve()), sort_keys=True, indent=2))
