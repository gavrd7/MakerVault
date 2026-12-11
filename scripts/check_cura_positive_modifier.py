"""Verify native regional infill through the signed Cura Workbench preview."""
import argparse
import base64
import os
import json
import math
from pathlib import Path
import struct
from unittest.mock import patch

from backend.core.slicer_modifier_3mf import _primitive_geometry
from backend.core.slicer_preview import generated_preview
from backend.core.slicer_cura_negative import cura_infill_region
from slicer_worker import combined_service, cura_preview_service as worker
from slicer_worker.cura_placed_plate import signed_cura_plate
from slicer_worker.cura_version_store import read_qualified_cura_version

VERSION = "5.14.0"
MACHINES = ("creality_ender3", "creality_ender3v2neo")
QUALITY = "quality/creality/base/base_global_super.inst.cfg"
MATERIAL = "materials/eryone_pla.xml.fdm_material"
# These are exact native witnesses, not runtime profile defaults.
VOLUME_WITNESS_SELECTIONS = {
    **{machine: (QUALITY, MATERIAL) for machine in MACHINES},
    "anycubic_kobra": ("quality/anycubic_kobra/anycubic_kobra_pla.inst.cfg",
                      "materials/generic_pla_175.xml.fdm_material"),
    "snapmaker2_A250": ("quality/snapmaker2/snapmaker2_fast.inst.cfg",
                       "materials/generic_pla_175.xml.fdm_material"),
    "creality_k1max": (QUALITY, MATERIAL),
}
CENTER = (-27.0, -19.0)
LAYER_BAND = (3.8, 8.2)
MODEL_WALLS = {"WALL-OUTER", "WALL-INNER"}


def _box_stl(center, dimensions):
    """Cura CLI meshes enter relative to the center, with the bed at Z=0."""
    verts, facets = _primitive_geometry(dict(zip(("width_mm", "depth_mm", "height_mm"), dimensions), shape="box"))
    raw = bytearray(80)
    raw.extend(struct.pack("<I", len(facets)))
    for facet in facets:
        points = [verts[idx][axis] + center[axis] for idx in facet for axis in range(3)]
        raw.extend(struct.pack("<12fH", 0, 0, 0, *points, 0))
    return raw


def _inside_length(row, box):
    # Clip the whole deposition segment. Endpoints alone would miss lines
    # that traverse a witness from one outside edge to the other.
    x, y, x1, y1 = row[:4]
    first, last = 0.0, 1.0
    for origin, delta, low, high in ((x, x1 - x, box[0], box[2]), (y, y1 - y, box[1], box[3])):
        if delta == 0:
            if not low < origin < high:
                return 0.0
        else:
            near, far = sorted(((low - origin) / delta, (high - origin) / delta))
            first, last = max(near, first), min(far, last)
    return max(0.0, last - first) * math.hypot(x1 - x, y1 - y)


def _fill(segments, box, z=LAYER_BAND):
    return sum(_inside_length(row, box) for row in segments if row[5] == "FILL" and z[0] <= row[4] <= z[1])


def _walls(segments):
    # Compare the entire wall path, independent of traversal order/direction.
    return sorted((row[4], row[5], *sorted(((row[0], row[1]), (row[2], row[3]))))
                  for row in segments if row[5] in MODEL_WALLS)


def _preview(machine, receipt, plate, region_density=None, *, shape="box"):
    # The wire carries the already posed printable in corner coordinates.
    # The modifier goes through the shared independent-volume converter.
    x, y = CENTER[0] + plate.width / 2, CENTER[1] + plate.depth / 2
    printable = _box_stl((x, y, 6), (42, 32, 12))
    quality, material = VOLUME_WITNESS_SELECTIONS[machine]
    wire = {"version": VERSION, "machine": machine, "receipt": receipt, "quality": quality,
            "material": material, "scope": worker.PLACED_SCOPE,
            "models": [base64.b64encode(printable).decode("ascii")]}
    if region_density is not None:
        region = dict(x_mm=CENTER[0] + 8, y_mm=CENTER[1], z_mm=6, width_mm=16,
                      depth_mm=18, height_mm=7, shape=shape, kind="modifier",
                      coordinate_space="world", rotation_xyz_deg=[0, 0, 0],
                      scale_xyz_percent=[100, 100, 100],
                      settings={"sparse_infill_density": region_density})
        stl, density = cura_infill_region([region], (plate.width, plate.depth))
        wire.update(scope=worker.INFILL_PLACED_SCOPE,
                    infill={"model": base64.b64encode(stl).decode("ascii"), "density": density})
    selection, returned_receipt, models = worker._decode(json.dumps(wire).encode(), worker.MAX_MODEL_BYTES)
    result = worker._slice(selection, returned_receipt, models)
    assert result["preview_only"] and result["receipt"] == receipt
    assert result.get("infill_modifier_density") == region_density and "_infill" not in result
    preview = generated_preview(base64.b64decode(result["gcode"]).decode())
    assert preview["complete"] and not preview["sampled"] and preview["segment_count"] > 0
    return preview["segments"]


def _prove_machine(runtime, receipt, machine):
    plate = signed_cura_plate(runtime, VERSION, machine, receipt=receipt)
    assert plate.infill_qualified and plate.tools == 1 and not plate.centre_origin
    x, y = (CENTER[0] + plate.width / 2, CENTER[1] + plate.depth / 2)
    right = (x + 3, y - 5, x + 13, y + 5)
    left = (x - 15, y - 5, x - 5, y + 5)
    opposite_y = (x - 14, y + 10, x + 14, y + 13)
    base = _preview(machine, receipt, plate)
    expected = _fill(base, right)
    assert expected > 100
    by_density = {}
    for density in (0, 10, 60, 100):
        paths = _preview(machine, receipt, plate, density)
        by_density[density] = _fill(paths, right)
        assert _walls(paths) == _walls(base), "An infill-only modifier changed shell geometry."
        for witness in (left, opposite_y):
            assert abs(_fill(paths, witness) - _fill(base, witness)) < 1
        for outside_z in ((0.8, 2.1), (10.0, 11.1)):
            assert _fill(base, right, outside_z) > 100
            assert abs(_fill(paths, right, outside_z) - _fill(base, right, outside_z)) < 1
    assert by_density[0] < 0.01
    assert 0.1 < by_density[10] / expected < 0.45
    assert by_density[60] / expected > 1.35
    assert by_density[100] / expected > 2.3
    return {"baseline_mm": round(expected, 2), "modified_mm_by_density": {
        density: round(length, 2) for density, length in by_density.items()
    }, "unchanged_wall_segments": len(_walls(base))}


def prove_stock_shapes(runtime, receipt):
    """One signed reference profile, one model, observable shape boundaries."""
    from backend.core.slicer_cura_preview_contract import CURA_INFILL_MODIFIER_SHAPES

    machine = MACHINES[0]
    plate = signed_cura_plate(runtime, VERSION, machine, receipt=receipt)
    x, y = (CENTER[0] + plate.width / 2 + 8, CENTER[1] + plate.depth / 2)

    def field(dx, dy, radius, heights=(5.6, 6.2)):
        return ((x + dx - radius, y + dy - radius, x + dx + radius, y + dy + radius), heights)

    base = _preview(machine, receipt, plate)
    shape_controls = {
        "box": (field(0, 0, 2.5), ()),
        "cylinder": (field(0, 0, 2.5), (field(6.9, 7.7, .9),)),
        "disc": (field(0, 0, 2.5), (field(6.9, 7.7, .9),)),
        "sphere": (field(0, 0, 2.5), (field(6.9, 7.7, .9), field(6.25, 0, .8, (8.6, 9.1)))),
        "cone": (field(0, 0, 2.5, (3.6, 4.6)), (field(6, 0, 1.3),)),
        "torus": (field(6, 0, 1.3), (field(0, 0, .9, (4.8, 7.0)),)),
    }
    outside = (field(-17, 0, 3), field(0, 0, 2.5, (1, 2.2)), field(0, 0, 2.5, (9.8, 11.2)))
    witnesses = {}
    walls = _walls(base)
    for shape in CURA_INFILL_MODIFIER_SHAPES:
        target, untouched = shape_controls[shape]
        baseline = _fill(base, *target)
        assert baseline > 10, (shape, baseline)
        lengths = {"baseline_mm": round(baseline, 2)}
        for density in (0, 100):
            paths = _preview(machine, receipt, plate, density, shape=shape)
            deposition = _fill(paths, *target)
            assert deposition < .01 if density == 0 else deposition > 1.75 * baseline, (shape, density, deposition)
            assert _walls(paths) == walls, (shape, "Infill changed the native exterior/interior wall paths")
            for control in (*outside, *untouched):
                original = _fill(base, *control)
                assert original > 10 and abs(_fill(paths, *control) - original) < 1, (shape, density, control)
            lengths[f"density_{density}_mm"] = round(deposition, 2)
        if shape == "cylinder":
            upper_side = field(6.25, 0, .8, (8.6, 9.1))
            assert _fill(base, *upper_side) > 10 and _fill(paths, *upper_side) > 1.5 * _fill(base, *upper_side)
        witnesses[shape] = lengths
    return {"receipt": receipt, "wall_segments_unchanged": len(walls), "shape_witnesses": witnesses}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, required=True)
    parser.add_argument("--stock-shapes", action="store_true")
    args = parser.parse_args()
    combined_service.block_worker_outbound_connections()
    runtime, qualification = read_qualified_cura_version(args.store, VERSION)
    with (patch.object(combined_service, "INSTALLER_UID", os.geteuid()),
          patch.object(worker, "ENGINE_STORE", args.store.parent)):
        receipt = qualification["source_receipt_sha256"]
        result = (prove_stock_shapes(runtime, receipt) if args.stock_shapes else
                  {machine: _prove_machine(runtime, receipt, machine) for machine in VOLUME_WITNESS_SELECTIONS})
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
