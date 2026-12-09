"""Compare a stock nozzle with an exact signed Cura variant, offline only."""
import argparse
import base64
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

from backend.core.slicer_preview import generated_preview
from scripts.check_cura_native_profiles import _cube_fixture, _startup_targets
from slicer_worker import combined_service, cura_preview_service as worker
from slicer_worker.cura_placed_plate import signed_cura_plate
from slicer_worker.cura_qualified_runner import run_qualified_cura_offline
from slicer_worker.cura_toolpath_audit import inspect_cura_gcode_tools
from slicer_worker.cura_resource_manifest import read_cura_resource_manifest
from slicer_worker.cura_version_store import read_qualified_cura_version
from slicer_worker.runner import WorkerError

VERSION = "5.14.0"
MACHINE = "creality_ender3"
QUALITY = "quality/creality/base/base_global_standard.inst.cfg"
VARIANT = "variants/creality/creality_ender3_0.6.inst.cfg"
VARIANT_QUALITY = "quality/creality/base/base_0.6_PLA_standard.inst.cfg"
STOCK_VARIANT = "variants/creality/creality_ender3_0.4.inst.cfg"
STOCK_VARIANT_QUALITY = "quality/creality/base/base_0.4_PLA_standard.inst.cfg"
MATERIAL = "materials/generic_pla_175.xml.fdm_material"


def _require(condition, failure):
    if not condition:
        raise ValueError(failure)


def _surface_paths(gcode_path, width, infill_spacing):
    """Infer path widths from positive-E XY runs and measure parallel tracks."""
    features = (b"SKIN", b"FILL")
    filament_area = math.pi * (1.75 / 2) ** 2
    widths = defaultdict(list)
    intercepts = defaultdict(set)

    def observe(tool, start, end, z, feature, extrusion):
        dx, dy = end[0] - start[0], end[1] - start[1]
        length = math.hypot(dx, dy)
        # Skip the first-layer flow policy and short connectors. Keep each
        # direction and layer separate so phases cannot look like tiny gaps.
        if feature not in features or length < 4 or z < .6:
            return
        _require(tool == 0, "Unexpected tool in a single-nozzle path witness.")
        angle = round(math.degrees(math.atan2(dy, dx) % math.pi), 1) % 180
        radians = math.radians(angle)
        intercept = -start[0] * math.sin(radians) + start[1] * math.cos(radians)
        intercepts[feature, z, angle].add(round(intercept, 2))
        widths[feature].append(extrusion * filament_area / (length * .2))

    inspect_cura_gcode_tools(gcode_path, _observe_flow=observe)
    separations = defaultdict(list)
    for (feature, _z, _angle), values in intercepts.items():
        ordered = sorted(values)
        for a, b in zip(ordered, ordered[1:]):
            if b - a > .1:  # Duplicate or nearly collinear clipped paths.
                separations[feature].append(round(b - a, 2))
    report = {}
    for feature, target in ((b"SKIN", width), (b"FILL", infill_spacing)):
        estimates, distances = widths[feature], separations[feature]
        _require(len(estimates) >= 100 and len(distances) >= 100, f"Too few native {feature!r} paths.")
        flow_matches = sum(abs(sample - width) <= .02 for sample in estimates)
        distance_matches = sum(abs(sample - target) <= .03 for sample in distances)
        _require(flow_matches >= .85 * len(estimates),
                 f"{feature!r} positive-E width: expected {width}; median {median(estimates)}.")
        _require(distance_matches >= .65 * len(distances),
                 f"{feature!r} spacing: expected {target}; common gaps {Counter(distances).most_common(4)}.")
        report[feature.decode().lower()] = {
            "inferred_width_mm": round(median(estimates), 3),
            "native_parallel_spacing_mm": round(median(distances), 3),
            "flow_witnesses": len(estimates), "spacing_witnesses": len(distances),
        }
    layers = sorted({z for feature, z, _angle in intercepts if feature == b"FILL"})
    _require(len(layers) >= 25
             and all(math.isclose(b - a, .2, abs_tol=.001) for a, b in zip(layers, layers[1:])),
             "Sparse infill did not deposit at the signed 0.2 mm layer interval.")
    return report


def _slice(store, receipt, index, plate, mesh, expected_width, **selectors):
    with TemporaryDirectory(prefix="makervault-cura-nozzle-") as scratch:
        (Path(scratch) / "input.stl").write_bytes(mesh)
        report = run_qualified_cura_offline(
            store, VERSION, scratch, machine_id=MACHINE, quality_path=QUALITY,
            material_paths={0: MATERIAL}, timeout_seconds=45, **selectors,
        )
        output = Path(scratch) / "output.gcode"
        raw = output.read_bytes()
        surfaces = _surface_paths(output, expected_width, 15 * expected_width if selectors else 2)
    sources = report["profile_sources"]
    _require(report["candidate_only"] is True and report["source_receipt_sha256"] == receipt,
             "Native output was not bound to the selected signed receipt.")
    for source, name in ((sources["quality"], QUALITY), (sources["materials"][0], MATERIAL)):
        _require(source["resource"] == name and source["sha256"] == index[name], "Wrong resource provenance.")
    if selectors:
        variant, tool_quality = selectors["variant_path"], selectors["variant_quality_path"]
        _require(sources["nozzle"] == {
            "resource": variant, "sha256": index[variant], "diameter_mm": expected_width,
            "tool_quality_resource": tool_quality, "tool_quality_sha256": index[tool_quality],
        }, "Wrong variant or variant quality provenance.")
        tool = report["tool_settings"][0]
        _require(tool["machine_nozzle_size"] == expected_width and tool["infill_pattern"] == "cubic"
                 and tool["infill_sparse_density"] == 20, "Wrong signed native tool or process settings.")
    else:
        _require("nozzle" not in sources and "machine_nozzle_size" not in report["tool_settings"][0],
                 "The stock control should use the unmodified signed machine default.")
    gcode = raw.decode("utf-8", errors="strict")
    preview = generated_preview(gcode)
    layers = sorted({seg[4] for seg in preview["segments"] if seg[5] == "WALL-OUTER"})
    _require(preview["complete"] and not preview["sampled"] and len(layers) >= 30
             and all(math.isclose(layers[i], (i + 1) * .2, abs_tol=.001) for i in range(10)),
             f"The signed Standard process did not generate 0.2 mm layers: {layers[:5]}")
    targets = _startup_targets(gcode)
    _require(200 in targets["M109"] and 60 in targets["M190"], "The signed PLA targets were lost.")
    z = layers[4]
    walls = [seg for seg in preview["segments"] if seg[4] == z and seg[5] == "WALL-OUTER"]
    _require(len(walls) >= 4 and all(0 <= seg[i] <= plate.width for seg in walls for i in (0, 2))
             and all(0 <= seg[i] <= plate.depth for seg in walls for i in (1, 3)),
             "The native 20 mm cube has no valid in-bed outer walls.")
    spans = []
    for indices in ((0, 2), (1, 3)):
        coords = [seg[i] for seg in walls for i in indices]
        spans.append(round(max(coords) - min(coords), 3))
    widths = [round(20 - span, 3) for span in spans]
    _require(all(math.isclose(width, expected_width, abs_tol=.02) for width in widths),
             f"Expected {expected_width} mm native shell geometry, got {widths}.")
    return {"widths_mm": widths, "spans_mm": spans, "first_layer_mm": layers[0],
            "regular_layer_mm": round(layers[1] - layers[0], 3), "gcode_sha256": hashlib.sha256(raw).hexdigest(),
            "source_receipt_sha256": receipt, "profile_sources": sources, "surfaces": surfaces}


def _reject(store, receipt, mesh):
    selection = {"machine_id": MACHINE, "quality_path": QUALITY, "material_paths": {0: MATERIAL},
                 "variant_path": VARIANT, "variant_quality_path": VARIANT_QUALITY}
    cases = {
        "another_machine": {"machine_id": "creality_ender3v2neo"},
        "other_diameter_variant": {"variant_path": "variants/creality/creality_ender3_0.4.inst.cfg"},
        "incompatible_material": {"material_paths": {0: "materials/generic_petg_175.xml.fdm_material"}},
        "other_global_process": {"quality_path": "quality/creality/base/base_global_super.inst.cfg"},
        "missing_variant_quality": {"variant_quality_path": None},
        "missing_variant": {"variant_path": None},
        "preview_only": {"_preview_receipt": receipt},
        "manual_layer_override": {"layer_height": .2},
    }
    rejected = []
    for label, change in cases.items():
        with TemporaryDirectory(prefix="makervault-invalid-cura-nozzle-") as scratch:
            (Path(scratch) / "input.stl").write_bytes(mesh)
            try:
                run_qualified_cura_offline(store, VERSION, scratch, **(selection | change))
            except WorkerError as exc:
                _require("Cura nozzle" in str(exc), f"{label} failed for an unrelated reason: {exc}")
                _require(not (Path(scratch) / "output.gcode").exists(), f"{label} produced G-code.")
                rejected.append(label)
            else:
                raise ValueError(f"Unqualified case admitted: {label}.")
    wire = {"scope": worker.PLACED_SCOPE, "version": VERSION, "machine": MACHINE, "receipt": receipt,
            "quality": QUALITY, "material": MATERIAL, "models": [base64.b64encode(mesh).decode("ascii")]}
    worker._decode(json.dumps(wire).encode(), worker.MAX_MODEL_BYTES)
    try:
        worker._decode(json.dumps(wire | {"variant_path": VARIANT}).encode(), worker.MAX_MODEL_BYTES)
    except ValueError:
        rejected.append("http_variant_selector_not_enabled")
    else:
        raise ValueError("The operator-only witness leaked into the preview schema.")
    return rejected


def verify(store):
    if store.name != "cura-versions":
        raise ValueError("Choose an isolated qualified cura-versions store.")
    combined_service.block_worker_outbound_connections()
    runtime, record = read_qualified_cura_version(store, VERSION)
    receipt = record["source_receipt_sha256"]
    index = read_cura_resource_manifest(runtime, VERSION)
    plate = signed_cura_plate(runtime, VERSION, MACHINE, receipt=receipt)
    mesh = _cube_fixture()
    default = _slice(store, receipt, index, plate, mesh, .4)
    stock = _slice(store, receipt, index, plate, mesh, .4, variant_path=STOCK_VARIANT,
                   variant_quality_path=STOCK_VARIANT_QUALITY)
    variant = _slice(store, receipt, index, plate, mesh, .6, variant_path=VARIANT,
                     variant_quality_path=VARIANT_QUALITY)
    _require(len({case["gcode_sha256"] for case in (default, stock, variant)}) == 3,
             "The signed nozzle or the cubic profile change had no effect.")
    return {"candidate_only": True, "scope": "signed-offline-nozzle-surface-witness",
            "version": VERSION, "machine": MACHINE, "default_cli": default, "stock": stock, "variant": variant,
            "rejects": _reject(store, receipt, mesh), "printer_submission_verified": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, required=True)
    print(json.dumps(verify(parser.parse_args().store), indent=2, sort_keys=True))
