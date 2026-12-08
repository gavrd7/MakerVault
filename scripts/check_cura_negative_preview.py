"""Compare signed Cura model deposition with/without Workbench negative cutters."""
import argparse
import base64
import json
import math
import os
from pathlib import Path
from unittest.mock import patch

from backend.core.slicer_cura_negative import cura_cutter_stls
from backend.core.slicer_placed_stl import build_placed_stl
from backend.core.slicer_preview import generated_preview
from scripts.check_cura_positive_modifier import VERSION, VOLUME_WITNESS_SELECTIONS
from slicer_worker import combined_service, cura_preview_service as worker
from slicer_worker.cura_placed_plate import CuraVolumePlacementError, signed_cura_plate
from slicer_worker.cura_version_store import read_qualified_cura_version

MODEL = (-27, -19)
SIZE = (42, 32, 12)
FEATURES = {"WALL-OUTER", "WALL-INNER", "SKIN", "FILL"}


def _solid_source():
    # A closed, unplaced rectangular block. Build the printable through the
    # same STL placement helper Django uses for uploaded models.
    from backend.core.slicer_modifier_3mf import _primitive_geometry
    vertices, facets = _primitive_geometry(dict(zip(("width_mm", "depth_mm", "height_mm"), SIZE), shape="box"))
    lines = ["solid fixture"]
    for facet in facets:
        lines.extend(("facet normal 0 0 0", "outer loop"))
        lines.extend("vertex " + " ".join(map(str, vertices[index])) for index in facet)
        lines.extend(("endloop", "endfacet"))
    return ("\n".join([*lines, "endsolid fixture"]) + "\n").encode()


def _volume(shape, x, angle):
    return dict(kind="negative", shape=shape, x_mm=x, y_mm=MODEL[1], z_mm=6,
                width_mm=11, depth_mm=10, height_mm=7,
                coordinate_space="world", rotation_xyz_deg=[0, 0, angle],
                scale_xyz_percent=[100, 100, 100], settings={})


def _clipped_length(segment, box):
    # Clip the whole segment, not just its endpoints. A path crossing the
    # cavity with both endpoints outside must still fail.
    x, y, x1, y1 = segment[:4]
    dx, dy = x1 - x, y1 - y
    a, b = 0.0, 1.0
    for origin, delta, lo, hi in ((x, dx, box[0], box[2]), (y, dy, box[1], box[3])):
        if abs(delta) < 1e-9:
            if not lo < origin < hi:
                return 0.0
        else:
            first, last = sorted(((lo - origin) / delta, (hi - origin) / delta))
            a, b = max(a, first), min(b, last)
    return max(0.0, b - a) * math.hypot(dx, dy)


def _deposition(segments, xy, size, z0, z1):
    x, y = xy
    box = (x - size, y - size, x + size, y + size)
    return sum(_clipped_length(row, box) for row in segments
               if row[5] in FEATURES and z0 <= row[4] <= z1)


def check_machine(runtime, receipt, machine):
    plate = signed_cura_plate(runtime, VERSION, machine, receipt=receipt)
    assert plate.cutters_qualified and not plate.centre_origin
    model = build_placed_stl([
        (dict(x_mm=MODEL[0], y_mm=MODEL[1], rotation_deg=0, scale_percent=100), _solid_source()),
    ], bed_width=plate.width, bed_depth=plate.depth)
    bed = (plate.width, plate.depth)
    witnesses = [_volume("box", MODEL[0] - 11, 23), _volume("cylinder", MODEL[0] + 10, 36)]
    quality, material = VOLUME_WITNESS_SELECTIONS[machine]
    req = {"version": VERSION, "machine": machine, "receipt": receipt,
           "quality": quality, "material": material,
           "models": [base64.b64encode(model).decode("ascii")]}

    def run(volumes):
        wire = dict(req, scope=worker.CUTTER_PLACED_SCOPE if volumes else worker.PLACED_SCOPE)
        if volumes:
            wire["cutters"] = [base64.b64encode(v).decode("ascii") for v in cura_cutter_stls(volumes, bed)]
        selection, digest, raw = worker._decode(json.dumps(wire).encode(), worker.MAX_MODEL_BYTES)
        response = worker._slice(selection, digest, raw)
        assert response["preview_only"] and response.get("negative_cutter_count", 0) == len(volumes)
        assert "_cutters" not in response and "cutters" not in response
        parsed = generated_preview(base64.b64decode(response["gcode"]).decode())
        assert not parsed["sampled"] and parsed["complete"] and parsed["segment_count"] > 0
        return parsed["segments"]

    base = run(())
    box = run(witnesses[:1])
    cylinder = run(witnesses[1:])
    both = run(witnesses)
    report = {}
    for i, volume in enumerate(witnesses):
        pos = (volume["x_mm"] + plate.width / 2, volume["y_mm"] + plate.depth / 2)
        initial = _deposition(base, pos, 2.4, 3.4, 8.6)
        cut = _deposition((box, cylinder)[i], pos, 2.4, 3.4, 8.6)
        uncut = _deposition((cylinder, box)[i], pos, 2.4, 3.4, 8.6)
        paired = _deposition(both, pos, 2.4, 3.4, 8.6)
        # The original contains real paths in both cavities. Each operation
        # must remove only its own XY witness and both must leave other Z
        # bands of the source model intact.
        assert initial > 20 and uncut > 20 and cut < 0.01 and paired < 0.01, (initial, uncut, cut, paired)
        below = _deposition(both, pos, 2.4, 0.2, 1.8)
        above = _deposition(both, pos, 2.4, 10.2, 11.9)
        assert min(below, above) > 20, (below, above)
        report[volume["shape"]] = {"baseline_mm": round(initial, 3), "single_cutter_mm": round(cut, 3),
                                   "paired_cutters_mm": round(paired, 3),
                                   "above_mm": round(above, 3), "below_mm": round(below, 3)}
    # A cutter is not a second solid: no model extrusion may appear beyond
    # the original model's footprint, and a detached cutter fails up front.
    min_x = MODEL[0] + plate.width / 2 - SIZE[0] / 2 - 0.1
    max_x = min_x + SIZE[0] + 0.2
    min_y = MODEL[1] + plate.depth / 2 - SIZE[1] / 2 - 0.1
    max_y = min_y + SIZE[1] + 0.2
    for row in both:
        if row[5] in FEATURES:
            assert all(min_x <= x <= max_x and min_y <= y <= max_y
                       for x, y in ((row[0], row[1]), (row[2], row[3]))), row
    try:
        run([_volume("box", 55, 0)])
    except CuraVolumePlacementError:
        report["detached_cutter"] = "rejected"
    else:
        raise AssertionError("A detached cutter was accepted.")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, required=True)
    args = parser.parse_args()
    combined_service.block_worker_outbound_connections()
    runtime, qualification = read_qualified_cura_version(args.store, VERSION)
    with (patch.object(combined_service, "INSTALLER_UID", os.geteuid()),
          patch.object(worker, "ENGINE_STORE", args.store.parent)):
        print(json.dumps({machine: check_machine(runtime, qualification["source_receipt_sha256"], machine)
                          for machine in VOLUME_WITNESS_SELECTIONS}, sort_keys=True))
