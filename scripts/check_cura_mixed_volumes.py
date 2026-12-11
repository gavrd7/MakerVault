"""Verify combined negative cutters and regional infill via the signed worker."""
import argparse
import base64
import json
import os
from pathlib import Path
from unittest.mock import patch

from backend.core.slicer_cura_negative import cura_cutter_stls, cura_infill_region
from backend.core.slicer_preview import generated_preview
from scripts.check_cura_positive_modifier import (
    CENTER, VERSION, VOLUME_WITNESS_SELECTIONS, _box_stl, _inside_length,
)
from slicer_worker import combined_service, cura_preview_service as worker
from slicer_worker.cura_placed_plate import signed_cura_plate
from slicer_worker.cura_version_store import read_qualified_cura_version


def _encode(raw):
    return base64.b64encode(raw).decode("ascii")


def _volume(kind, x, width, depth, height, settings):
    return dict(kind=kind, shape="box", coordinate_space="world", x_mm=CENTER[0] + x, y_mm=CENTER[1],
                z_mm=6, width_mm=width, depth_mm=depth, height_mm=height,
                rotation_xyz_deg=[0, 0, 0], scale_xyz_percent=[100, 100, 100], settings=settings)


def verify(machine, receipt, plate):
    x, y = CENTER[0] + plate.width / 2, CENTER[1] + plate.depth / 2
    printable = _box_stl((x, y, 6), (42, 32, 12))
    bed = (plate.width, plate.depth)

    quality, material = VOLUME_WITNESS_SELECTIONS[machine]

    def slice_plate(cutter=None, density=None):
        wire = {"version": VERSION, "machine": machine, "receipt": receipt, "quality": quality,
                "material": material, "scope": worker.PLACED_SCOPE, "models": [_encode(printable)]}
        if cutter is not None:
            wire["cutters"] = [_encode(cut) for cut in cura_cutter_stls(
                [_volume("negative", offset, 10, 10, 6, {}) for offset in cutter], bed)]
            wire["scope"] = worker.CUTTER_PLACED_SCOPE
        if density is not None:
            stl, percent = cura_infill_region([_volume("modifier", 8, 18, 18, 7,
                                                        {"sparse_infill_density": density})], bed)
            wire["infill"] = {"model": _encode(stl), "density": percent}
            wire["scope"] = worker.MIXED_VOLUME_PLACED_SCOPE if cutter is not None else worker.INFILL_PLACED_SCOPE
        selection, digest, models = worker._decode(json.dumps(wire).encode(), worker.MAX_MODEL_BYTES)
        result = worker._slice(selection, digest, models)
        assert result["scope"] == wire["scope"] and result["preview_only"] and result["receipt"] == receipt
        assert result.get("negative_cutter_count", 0) == len(cutter or ())
        assert result.get("infill_modifier_density") == density
        preview = generated_preview(base64.b64decode(result["gcode"], validate=True).decode())
        assert preview["complete"] and not preview["sampled"] and preview["feature_counts"]["WALL-OUTER"] > 100
        return preview["segments"]

    def measure(rows, dx, dy, radius, features):
        box = (x + dx - radius, y + dy - radius, x + dx + radius, y + dy + radius)
        return sum(_inside_length(row, box) for row in rows if row[5] in features and 3.8 <= row[4] <= 8.2)

    model_features = {"WALL-OUTER", "WALL-INNER", "SKIN", "FILL"}
    measures = {}
    overlapping_dense = None
    for label, cutters in (("disjoint", (-10,)), ("overlapping", (8,)), ("two_cutters", (-10, 8))):
        baseline = slice_plate(cutters)
        dense = slice_plate(cutters, 80)
        cavity = [measure(dense, offset, 0, 2.4, model_features) for offset in cutters]
        assert all(length < .01 for length in cavity), (label, cavity)
        target = [measure(rows, 14, 4, 1.8, {"FILL"}) for rows in (baseline, dense)]
        assert target[1] > 1.5 * target[0] > 150, (label, target)
        if label == "overlapping":
            overlapping_dense = target[1]
        untouched = [measure(rows, -11, 10, 2.4, {"FILL"}) for rows in (baseline, dense)]
        assert abs(untouched[0] - untouched[1]) < 1 and untouched[0] > 100
        measures[label] = {"cavity_deposition_mm": cavity, "adjacent_infill_mm": [round(v, 2) for v in target]}
    # An intermediate density is not evidence for the native empty/solid
    # cases: those use different CLI spacing/pattern choices.
    for density in (0, 100):
        paths = slice_plate((8,), density)
        cavity = measure(paths, 8, 0, 2.4, model_features)
        adjacent = measure(paths, 14, 4, 1.8, {"FILL"})
        assert cavity < .01
        # Compare against this same profile's 80% witness. A fixed millimetre
        # minimum assumes identical layer heights and incorrectly rejects
        # otherwise equivalent native infill on thicker layer schedules.
        assert (adjacent < .01 if density == 0 else adjacent > 1.1 * overlapping_dense), (
            density, adjacent, overlapping_dense,
        )
        measures[f"overlap_{density}"] = {"cavity_deposition_mm": cavity, "adjacent_infill_mm": round(adjacent, 2)}
    return measures


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, required=True)
    args = parser.parse_args()
    combined_service.block_worker_outbound_connections()
    runtime, record = read_qualified_cura_version(args.store, VERSION)
    receipt = record["source_receipt_sha256"]
    with (patch.object(combined_service, "INSTALLER_UID", os.geteuid()),
          patch.object(worker, "ENGINE_STORE", args.store.parent)):
        print(json.dumps({machine: verify(machine, receipt, signed_cura_plate(runtime, VERSION, machine, receipt=receipt))
                          for machine in VOLUME_WITNESS_SELECTIONS}, sort_keys=True))
