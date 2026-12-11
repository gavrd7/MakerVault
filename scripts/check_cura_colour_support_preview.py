"""Qualify independent colour and support paint in the signed S5 preview lane."""
import argparse
import base64
import json
import os
from pathlib import Path
from unittest.mock import patch

from backend.core.slicer_cura_brush_regions import prepare_cura_brush_model
from backend.core.slicer_preview import generated_preview
from scripts.check_cura_brush_preview import _brush, _cantilever, _encode, _stl
from scripts.check_cura_colour_preview import CASES, MATERIAL, PLACEMENT, VERSION
from slicer_worker import combined_service, cura_preview_service as worker
from slicer_worker.cura_placed_plate import signed_cura_plate
from slicer_worker.cura_version_store import read_qualified_cura_version

MACHINE = "ultimaker_s5"


def _preview(plate, receipt, support_slot, automatic, *, control=False):
    triangles = _cantilever()
    colour = _brush(triangles, {0: (14, 15)})  # The cap's right wall.
    colour["palette"] = [{"color": "#ef5000", "label": "T1"}]
    model = {**PLACEMENT, "colour_paint": colour}
    if support_slot is not None:
        # The control puts its blocker on a bed-contact face, not the ledge.
        model["support_paint"] = _brush(triangles, {support_slot: (8, 9) if control else (12, 13)})
    paint = prepare_cura_brush_model(model, _stl(triangles), bed_width=plate.width,
                                     bed_depth=plate.depth, tool_count=2, base_tool=0,
                                     colour_tool_indices={0: 1})
    assert paint.used_tools == {0, 1}
    wire = {"scope": worker.COLOUR_PLACED_SCOPE, "version": VERSION, "machine": MACHINE,
            "quality": f"quality/{CASES[MACHINE][0]}_global_Normal_Quality.inst.cfg",
            "material": MATERIAL, "material_2": MATERIAL, "receipt": receipt,
            "models": [_encode(paint.stl)], "brush": {"uv": _encode(paint.uv), "png": _encode(paint.png)}}
    if support_slot is not None:
        wire["brush"]["auto_supports"] = automatic
    selection, receipt, placed = worker._decode(json.dumps(wire).encode(), worker.MAX_MODEL_BYTES)
    result = worker._slice(selection, receipt, placed)
    assert result["preview_only"] and result["receipt"] == receipt
    assert result["brush_modes"] == (["extruder", "support"] if support_slot is not None else ["extruder"])
    preview = generated_preview(base64.b64decode(result["gcode"], validate=True).decode("utf-8"))
    assert preview["complete"] and not preview["sampled"]
    support = [row for row in preview["segments"] if row[5].startswith("SUPPORT")]
    tool1 = [row for row in preview["segments"] if row[5] == "WALL-OUTER" and row[7] == 1]
    cx, cy = (plate.width / 2 + PLACEMENT["x_mm"], plate.depth / 2 + PLACEMENT["y_mm"])
    dx, dy = result["placed_tool_offsets"][1]
    assert len(tool1) > 50 and result["painted_tool_wall_moves"][0] > 50
    for x, y, x1, y1, z, *_ in tool1:
        assert 7.9 <= z <= 12.1 and all(
            cx + 5 <= px + dx <= cx + 11 and abs(py + dy - cy) <= 11
            for px, py in ((x, y), (x1, y1))
        ), (x, y, x1, y1, z)
    for x, y, x1, y1, z, _, _, tool in support:
        assert tool == 0 and 0 < z <= 8.2 and all(
            cx - 7 <= px <= cx + 13 and abs(py - cy) <= 13 for px, py in ((x, y), (x1, y1))
        ), (x, y, x1, y1, z, tool)
    return {"T0_support_moves": len(support), "T1_model_walls": len(tool1)}


def check(store):
    runtime, record = read_qualified_cura_version(store, VERSION)
    receipt = record["source_receipt_sha256"]
    plate = signed_cura_plate(runtime, VERSION, MACHINE, receipt=receipt)
    assert plate.colour_support_qualified and plate.tool_offsets == ((0, 0), (22, 0))
    with (patch.object(combined_service, "INSTALLER_UID", os.geteuid()),
          patch.object(worker, "ENGINE_STORE", store.parent)):
        results = {
            "colour_only": _preview(plate, receipt, None, False),
            "enforcer": _preview(plate, receipt, 0, False),
            "automatic": _preview(plate, receipt, 1, True, control=True),
            "blocker": _preview(plate, receipt, 1, True),
        }
    assert results["colour_only"]["T0_support_moves"] == results["blocker"]["T0_support_moves"] == 0
    assert min(results[key]["T0_support_moves"] for key in ("enforcer", "automatic")) > 100
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", required=True, type=Path)
    args = parser.parse_args()
    combined_service.block_worker_outbound_connections()
    print(json.dumps(check(args.store), sort_keys=True))
