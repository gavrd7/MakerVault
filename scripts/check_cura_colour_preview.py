"""Verify signed Cura colour brushes through the placed-preview worker."""
import argparse
import base64
import json
import os
from pathlib import Path
from unittest.mock import patch

from backend.core.slicer_cura_brush_regions import prepare_cura_brush_model
from backend.core.slicer_native_support_paint import _fingerprint
from backend.core.slicer_placed_stl import build_placed_stl
from backend.core.slicer_preview import generated_preview
from scripts.check_cura_brush_preview import _cube, _encode, _stl
from slicer_worker import combined_service, cura_preview_service as worker
from slicer_worker.cura_placed_plate import signed_cura_plate
from slicer_worker.cura_version_store import read_qualified_cura_version

VERSION = "5.14.0"
CASES = {
    "ultimaker_s3": ("ultimaker_s3/um_s3", 22),
    "ultimaker_s5": ("ultimaker_s5/um_s5", 22),
    "ultimaker_s7": ("ultimaker_s5/um_s5", 22),
    "ultimaker_s8": ("ultimaker_s8/um_s8", 22),
    "ultimaker3": ("ultimaker3/um3", 18),
    "ultimaker3_extended": ("ultimaker3/um3", 18),
}
MATERIAL = "materials/generic_pla.xml.fdm_material"
PLACEMENT = {"x_mm": 10, "y_mm": 10, "rotation_deg": 0, "scale_percent": 100}


def _brush(triangles, polygons):
    # The two polygons subdivide the original right-side triangles, not
    # whole source facets. The UI stores these in model-local coordinates.
    local = [[(x - 10, y - 10, z) for x, y, z in tri] for tri in triangles]
    return {
        "version": 2,
        "signature": _fingerprint(local),
        "palette": [{"color": "#ef5000", "label": "Second colour of the same PLA"}],
        "regions": [{"slot": 0, "patches": [
            {"face": face, "polygon": poly} for face, poly in zip((6, 7), polygons, strict=True)
        ]}],
    }


def _preview(machine, receipt, plate, triangles, polygons=None, tower=None):
    source = _stl(triangles)
    wire = {"version": VERSION, "machine": machine, "quality": f"quality/{CASES[machine][0]}_global_Normal_Quality.inst.cfg",
            "material": MATERIAL, "material_2": MATERIAL, "receipt": receipt}
    if polygons is None:
        model = build_placed_stl([(PLACEMENT, source)], bed_width=plate.width, bed_depth=plate.depth)
        wire.update(scope=worker.DUAL_PLACED_SCOPE, tools=[0])
    else:
        painted = prepare_cura_brush_model(
            {**PLACEMENT, "colour_paint": _brush(triangles, polygons)}, source,
            bed_width=plate.width, bed_depth=plate.depth, tool_count=2, base_tool=0,
            colour_tool_indices={0: 1},
        )
        assert painted.used_tools == {0, 1}
        model = painted.stl
        wire.update(scope=worker.COLOUR_PLACED_SCOPE, brush={"uv": _encode(painted.uv), "png": _encode(painted.png)})
    if tower is not None:
        wire["prime_tower"] = tower
    wire["models"] = [_encode(model)]
    selection, returned_receipt, models = worker._decode(json.dumps(wire).encode(), worker.MAX_MODEL_BYTES)
    reply = worker._slice(selection, returned_receipt, models)
    assert reply["scope"] == wire["scope"] and reply["receipt"] == receipt and reply["preview_only"] is True
    assert reply["material"] == reply["material_2"] == MATERIAL
    assert reply.get("brush_modes", []) == (["extruder"] if polygons else [])
    if tower is not None:
        assert reply["prime_tower"] == tower and min(reply["prime_tower_evidence"]) > 50
    else:
        assert "prime_tower_evidence" not in reply
    assert not any(key in reply for key in ("brush", "_brush", "uv", "png", "models")), "Brush data leaked."
    offsets = tuple(map(tuple, reply["placed_tool_offsets"]))
    assert offsets == plate.tool_offsets == ((0, 0), (CASES[machine][1], 0))
    preview = generated_preview(base64.b64decode(reply["gcode"], validate=True).decode("utf-8"))
    assert preview["complete"] and not preview["sampled"] and preview["segment_count"] > 0
    walls = {tool: [row for row in preview["segments"] if row[5] == "WALL-OUTER" and row[7] == tool]
             for tool in (0, 1)}
    return walls, offsets


def verify_preview(machine, receipt, plate):
    triangles = _cube()
    baseline, _ = _preview(machine, receipt, plate, triangles)
    assert len(baseline[0]) > 100 and not baseline[1]
    front = (
        [[10, -10, 0], [10, 0, 0], [10, 0, 5]],
        [[10, -10, 0], [10, 0, 5], [10, 0, 10], [10, -10, 10]],
    )
    back = (
        [[10, 0, 0], [10, 10, 0], [10, 10, 10], [10, 0, 5]],
        [[10, 0, 5], [10, 10, 10], [10, 0, 10]],
    )
    # Anchor the evidence to the translated model on the signed bed. The
    # 22 mm S5 T1 carriage offset must never be read as nozzle placement.
    cx = plate.width / 2 + PLACEMENT["x_mm"]
    cy = plate.depth / 2 + PLACEMENT["y_mm"]
    summary = {"unpainted_t0_outer_wall_moves": len(baseline[0]), "unpainted_t1_outer_wall_moves": 0}
    cases = [("front_half", front, (cy - 11, cy + .15), None),
             ("back_half", back, (cy - .15, cy + 11), None)]
    if plate.colour_tower_qualified:
        cases.extend((("front_and_tower", front, (cy - 11, cy + .15), {"x": 55, "y": 60}),
                      ("back_and_moved_tower", back, (cy - .15, cy + 11), {"x": 55, "y": 75})))
    for label, polygons, band, tower in cases:
        walls, offsets = _preview(machine, receipt, plate, triangles, polygons, tower)
        assert len(walls[0]) > 100 and len(walls[1]) > 100, (len(walls[0]), len(walls[1]))
        sx, sy = offsets[1]
        xs = [row[i] + sx for row in walls[1] for i in (0, 2)]
        ys = [row[i] + sy for row in walls[1] for i in (1, 3)]
        assert all(cx + 5 <= x <= cx + 11 for x in xs), (min(xs), max(xs))
        assert all(band[0] <= y <= band[1] for y in ys), (min(ys), max(ys))
        assert max(ys) - min(ys) > 7
        summary[label] = {
            "t0_outer_wall_moves": len(walls[0]), "t1_outer_wall_moves": len(walls[1]),
            "t1_nozzle_x": [round(min(xs), 3), round(max(xs), 3)],
            "t1_nozzle_y": [round(min(ys), 3), round(max(ys), 3)],
        }
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", required=True, type=Path, help="Qualified cura-versions store")
    parser.add_argument("--machine", choices=CASES)
    args = parser.parse_args()
    if args.store.name != "cura-versions":
        parser.error("The store must be the cura-versions directory")
    combined_service.block_worker_outbound_connections()
    runtime, qualification = read_qualified_cura_version(args.store, VERSION)
    receipt = qualification["source_receipt_sha256"]
    result = {}
    with (patch.object(combined_service, "INSTALLER_UID", os.geteuid()),
          patch.object(worker, "ENGINE_STORE", args.store.parent)):
        for machine in (args.machine,) if args.machine else CASES:
            plate = signed_cura_plate(runtime, VERSION, machine, receipt=receipt)
            assert plate.colour_qualified and plate.tools == 2 and not plate.centre_origin
            result[machine] = verify_preview(machine, receipt, plate)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
