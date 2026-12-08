"""Witness Cura's non-box negative primitives with the official signed worker."""
import argparse
import base64
import json
import os
from pathlib import Path
from unittest.mock import patch

from backend.core.slicer_cura_negative import cura_cutter_stls
from backend.core.slicer_placed_stl import build_placed_stl
from backend.core.slicer_preview import generated_preview
from scripts.check_cura_negative_preview import FEATURES, MODEL, SIZE, _deposition, _solid_source, _volume
from scripts.check_cura_positive_modifier import VERSION, VOLUME_WITNESS_SELECTIONS
from slicer_worker import combined_service, cura_preview_service as worker
from slicer_worker.cura_placed_plate import signed_cura_plate
from slicer_worker.cura_version_store import read_qualified_cura_version


def encode(raw):
    return base64.b64encode(raw).decode("ascii")


def rounded_pairs():
    sphere = dict(_volume("sphere", MODEL[0] - 10, 25), scale_xyz_percent=[110, 95, 100])
    cone = dict(_volume("cone", MODEL[0] + 10, 35), width_mm=13, depth_mm=12)
    disc = dict(_volume("disc", MODEL[0] - 10, 20), height_mm=3)
    torus = dict(_volume("torus", MODEL[0] + 8, 30), width_mm=21, depth_mm=21)
    return ((sphere, cone), (disc, torus))


def rounded_witnesses(x, y):
    return {
        "sphere": ((x - 10, y), 1.8, 4.6, 7.2),
        "cone": ((x + 10, y), 1.5, 4.2, 5.9),
        "disc": ((x - 10, y), 1.8, 5.1, 6.8),
        "torus": ((x + 8 + 6.3, y), 1.2, 5.0, 6.8),
    }


def verify(runtime, receipt, machine):
    plate = signed_cura_plate(runtime, VERSION, machine, receipt=receipt)
    quality, material = VOLUME_WITNESS_SELECTIONS[machine]
    request = {
        "version": VERSION, "machine": machine, "receipt": receipt, "quality": quality, "material": material,
        "models": [encode(build_placed_stl([
            (dict(x_mm=MODEL[0], y_mm=MODEL[1], rotation_deg=0, scale_percent=100), _solid_source()),
        ], bed_width=plate.width, bed_depth=plate.depth))],
    }
    bed = (plate.width, plate.depth)
    x, y = MODEL[0] + plate.width / 2, MODEL[1] + plate.depth / 2

    def run(*volumes):
        wire = dict(request, scope=worker.CUTTER_PLACED_SCOPE if volumes else worker.PLACED_SCOPE)
        if volumes:
            wire["cutters"] = [encode(raw) for raw in cura_cutter_stls(
                volumes, bed, shapes=plate.public()["negative_cutter_shapes"],
            )]
        selection, digest, models = worker._decode(json.dumps(wire).encode(), worker.MAX_MODEL_BYTES)
        result = worker._slice(selection, digest, models)
        assert result["preview_only"] and result["receipt"] == receipt
        assert result.get("negative_cutter_count", 0) == len(volumes)
        preview = generated_preview(base64.b64decode(result["gcode"], validate=True).decode("utf-8"))
        assert preview["complete"] and not preview["sampled"]
        return preview["segments"]

    witnesses = rounded_witnesses(x, y)
    base = run()
    evidence = {}
    for first, second in rounded_pairs():
        first_result, second_result, both = run(first), run(second), run(first, second)
        for volume, single, other in ((first, first_result, second_result), (second, second_result, first_result)):
            name = volume["shape"]
            center, radius, z0, z1 = witnesses[name]
            length = lambda rows: _deposition(rows, center, radius, z0, z1)
            before, after, paired = length(base), length(single), length(both)
            assert min(before, length(other)) > 5 and max(after, paired) < .01, (machine, name, before, after, paired)
            above = _deposition(both, center, radius, 10.4, 11.8)
            below = _deposition(both, center, radius, .3, 1.8)
            assert min(above, below) > 5, (machine, name, below, above)
            evidence[name] = {"baseline_mm": round(before, 2), "single_mm": round(after, 2),
                              "pair_mm": round(paired, 2), "above_mm": round(above, 2), "below_mm": round(below, 2)}
        if second["shape"] == "torus":
            core = _deposition(both, (x + 8, y), 2, 5.0, 6.8)
            assert core > 1, (machine, "torus must leave the centre island", core)
            evidence["torus"]["centre_island_mm"] = round(core, 2)
        # Curved cutters must remain non-printing, even with a hollow mesh.
        assert all(abs(px - x) <= SIZE[0] / 2 + .1 and abs(py - y) <= SIZE[1] / 2 + .1
                   for row in both if row[5] in FEATURES
                   for px, py in ((row[0], row[1]), (row[2], row[3]))), machine
    return evidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, required=True)
    args = parser.parse_args()
    combined_service.block_worker_outbound_connections()
    runtime, qualification = read_qualified_cura_version(args.store, VERSION)
    receipt = qualification["source_receipt_sha256"]
    with (patch.object(combined_service, "INSTALLER_UID", os.geteuid()),
          patch.object(worker, "ENGINE_STORE", args.store.parent)):
        report = {machine: verify(runtime, receipt, machine) for machine in VOLUME_WITNESS_SELECTIONS}
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
