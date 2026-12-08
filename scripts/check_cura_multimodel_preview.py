"""Exercise the real prepared S5 preview worker with a signed, qualified store."""
import argparse
import base64
import json
import os
from pathlib import Path
from unittest.mock import patch

from backend.core.slicer_placed_stl import build_placed_stl
from slicer_worker import combined_service, cura_preview_service
from slicer_worker.cura_placed_plate import signed_cura_plate
from slicer_worker.cura_version_store import read_qualified_cura_version

VERSION = "5.14.0"
MACHINE = "ultimaker_s5"


def verify_preview(store):
    runtime, qualification = read_qualified_cura_version(store, VERSION)
    receipt = qualification["source_receipt_sha256"]
    plate = signed_cura_plate(runtime, VERSION, MACHINE, receipt=receipt)
    source = (Path(__file__).resolve().parents[1] / "slicer_worker/fixtures/tetrahedron.stl").read_bytes()
    models = [
        base64.b64encode(build_placed_stl([
            (dict(x_mm=x, y_mm=y, rotation_deg=(i * 17) % 90, scale_percent=100 - i * 2), source),
        ], bed_width=plate.width, bed_depth=plate.depth)).decode("ascii")
        for i, (x, y) in enumerate((x, y) for y in (-55, 0, 55) for x in (-90, -30, 30, 90))
    ]
    evidence = {}
    with (patch.object(combined_service, "INSTALLER_UID", os.geteuid()),
          patch.object(cura_preview_service, "ENGINE_STORE", store.parent)):
        cases = [([1, 0, 1], None), ([0, 1] * 6, None),
                 ([0, 1, 0], {"x": 140, "y": 90}), ([1, 0, 1], {"x": 180, "y": 150})]
        for tools, tower in cases:
            request = {
                "scope": cura_preview_service.DUAL_PLACED_SCOPE,
                "version": VERSION, "machine": MACHINE, "receipt": receipt,
                "quality": "quality/ultimaker_s5/um_s5_global_Normal_Quality.inst.cfg",
                "material": "materials/generic_pla.xml.fdm_material",
                "material_2": "materials/generic_tough_pla.xml.fdm_material",
                "models": models[:len(tools)], "tools": tools,
            }
            if tower is not None:
                request["prime_tower"] = tower
            request_selection, digest, stream = cura_preview_service._decode(
                json.dumps(request).encode("utf-8"), cura_preview_service.MAX_MODEL_BYTES)
            output = cura_preview_service._slice(request_selection, digest, stream)
            walls = output["placed_tool_evidence"]
            assert output["preview_only"] and output["receipt"] == receipt
            assert output["placed_tool_offsets"] == ((0, 0), (22, 0))
            assert [row["tool"] for row in walls] == tools
            assert all(row["outer_wall_moves"] > 50 for row in walls)
            if tower is None:
                assert "prime_tower_evidence" not in output
                assert b";TYPE:PRIME-TOWER" not in base64.b64decode(output["gcode"])
                evidence[f"{len(tools)}-models"] = walls
            else:
                counts = output["prime_tower_evidence"]
                assert output["prime_tower"] == tower and min(counts) > 50
                evidence[f"tower-at-{tower['x']}-{tower['y']}"] = counts
    return evidence


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", required=True, type=Path, help="Qualified cura-versions store")
    args = parser.parse_args()
    if args.store.name != "cura-versions":
        parser.error("The store must be the cura-versions directory")
    combined_service.block_worker_outbound_connections()
    print(json.dumps(verify_preview(args.store), sort_keys=True))
