"""Exercise the real prepared Cura preview worker with a signed, qualified store."""
import argparse
from collections import Counter
import base64
import json
import os
from pathlib import Path
from unittest.mock import patch

from backend.core.slicer_placed_stl import build_placed_stl
from backend.core.slicer_preview import generated_preview
from slicer_worker import combined_service, cura_preview_service
from slicer_worker.cura_placed_plate import CuraTowerPlacementError, signed_cura_plate
from slicer_worker.cura_version_store import read_qualified_cura_version
from slicer_worker.cura_toolpath_audit import inspect_cura_gcode_tools

VERSION = "5.14.0"
CASES = {
    "ultimaker_s5": ("ultimaker_s5", "um_s5", 22),
    "ultimaker_s3": ("ultimaker_s3", "um_s3", 22),
    "ultimaker_s7": ("ultimaker_s5", "um_s5", 22),
    "ultimaker_s8": ("ultimaker_s8", "um_s8", 22),
    "ultimaker3": ("ultimaker3", "um3", 18),
    "ultimaker3_extended": ("ultimaker3", "um3", 18),
}


def tower_tool_witness(path, plate, position):
    """Collect native per-tool tower flow, wall moves, and in-tower travels."""
    extrusion, walls = Counter(), Counter()

    def observe(tool, a, b, z, feature, amount):
        if z > .6 and feature == b"PRIME-TOWER":
            extrusion[tool] += amount
        elif feature == b"WALL-OUTER":
            walls[tool] += 1

    inspect_cura_gcode_tools(path, _observe_flow=observe)
    moves = Counter()
    xy, tool, z = (0., 0.), 0, 0.
    left, bottom = position["x"] - 2, position["y"] - 2
    with Path(path).open("rb") as stream:
        for line in stream:
            tokens = line.split(b";", 1)[0].split()
            if not tokens:
                continue
            mode = tokens[0]
            if mode in (b"T0", b"T1"):
                tool = int(mode[1:])
            elif mode == b"G91":
                raise AssertionError("Unexpected relative XY in signed S5 tower witness.")
            elif mode in (b"G0", b"G1", b"G92"):
                axes = {token[:1]: float(token[1:]) for token in tokens[1:] if token[:1] in (b"X", b"Y", b"Z")}
                z = axes.get(b"Z", z)
                previous, xy = xy, (axes.get(b"X", xy[0]), axes.get(b"Y", xy[1]))
                if mode != b"G0" or not .6 < z < 9.8 or previous == xy:
                    continue
                dx, dy = plate.tool_offsets[tool]
                a, b = ((round(x + dx, 3), round(y + dy, 3)) for x, y in (previous, xy))
                if all(left <= x <= left + 44 and bottom <= y <= bottom + 44 for x, y in (a, b)):
                    moves[tool, z, a, b] += 1
    return extrusion, walls, moves


def verify_printer(runtime, receipt, source, machine, quality, offset):
    plate = signed_cura_plate(runtime, VERSION, machine, receipt=receipt)
    assert plate.public()["tower_width_mm"] == 40
    if machine == "ultimaker_s5":
        layout = [(x, y, (i * 17) % 90, 100 - i * 2)
                  for i, (x, y) in enumerate((x, y) for y in (-55, 0, 55) for x in (-90, -30, 30, 90))]
        cases = [([1, 0, 1], None, False), ([0, 1] * 6, None, False),
                 ([0, 1, 0], {"x": 140, "y": 90}, False),
                 ([1, 0, 1], {"x": 180, "y": 150}, False),
                 ([1, 0, 1], {"x": 180, "y": 150}, True)]
    else:
        layout = [(-58, -40, 0, 90), (0, -26, 19, 80), (61, -35, 43, 70)]
        cases = [([0, 1, 0], None, False), ([1, 0, 1], {"x": 75, "y": 115}, False)]
    models = [
        base64.b64encode(build_placed_stl([
            (dict(x_mm=x, y_mm=y, rotation_deg=angle, scale_percent=scale), source),
        ], bed_width=plate.width, bed_depth=plate.depth)).decode("ascii")
        for x, y, angle, scale in layout
    ]
    evidence = {}
    tower_request = None
    for index, (tools, tower, same_material) in enumerate([*cases, ([0], None, False), ([1], None, False)]):
        selected_quality = quality
        if machine == "ultimaker_s8" and index == 1:
            selected_quality = "quality/ultimaker_s8/um_s8_global_Draft_Quality.inst.cfg"
        material = "materials/generic_pla.xml.fdm_material"
        request = {
            "scope": cura_preview_service.DUAL_PLACED_SCOPE,
            "version": VERSION, "machine": machine, "receipt": receipt,
            "quality": selected_quality,
            "material": material,
            "material_2": material if same_material else "materials/generic_tough_pla.xml.fdm_material",
            "models": models[:len(tools)], "tools": tools,
        }
        if tower is not None:
            request["prime_tower"] = tower
            tower_request = request
        request_selection, digest, stream = cura_preview_service._decode(
            json.dumps(request).encode("utf-8"), cura_preview_service.MAX_MODEL_BYTES)
        output = cura_preview_service._slice(request_selection, digest, stream)
        walls = output["placed_tool_evidence"]
        assert output["preview_only"] and output["receipt"] == receipt
        assert output["placed_tool_offsets"] == ((0, 0), (offset, 0))
        assert [row["tool"] for row in walls] == tools
        assert all(row["outer_wall_moves"] > 50 for row in walls)
        if machine == "ultimaker_s8" and index < 2:
            # Validate two different signed formulas against native deposited
            # layer heights, not just settings parsed on the Python side.
            height = 0.1 if index == 0 else 0.2
            gcode = base64.b64decode(output["gcode"]).decode("utf-8")
            layers = generated_preview(gcode)["layers"]
            increments = [round(b - a, 3) for a, b in zip(layers, layers[1:])]
            assert increments.count(height) > 10, increments
            evidence[f"layer-height-{height}"] = increments.count(height)
        if tower is None:
            assert "prime_tower_evidence" not in output
            assert b";TYPE:PRIME-TOWER" not in base64.b64decode(output["gcode"])
            case = f"{len(tools)}-models" if len(tools) > 1 else f"one-model-on-t{tools[0]}"
            evidence[case] = walls
        else:
            counts = output["prime_tower_evidence"]
            assert output["prime_tower"] == tower and min(counts) > 50
            case = f"tower-at-{tower['x']}-{tower['y']}"
            evidence[case + ("-same-material" if same_material else "")] = {"tower": counts, "models": walls}
    if machine in ("ultimaker3", "ultimaker3_extended"):
        # The front-right clip from the signed machine definition is inside
        # the rectangular bed. This position must fail despite fitting the rectangle.
        request = dict(tower_request, prime_tower={"x": 185, "y": 20})
        selection, digest, stream = cura_preview_service._decode(
            json.dumps(request).encode("utf-8"), cura_preview_service.MAX_MODEL_BYTES)
        try:
            cura_preview_service._slice(selection, digest, stream)
        except CuraTowerPlacementError:
            evidence["front-right-clip"] = "rejected"
        else:
            raise AssertionError("Cura accepted a tower at the signed bed clip.")
    return evidence


def verify_preview(store):
    runtime, qualification = read_qualified_cura_version(store, VERSION)
    receipt = qualification["source_receipt_sha256"]
    source = (Path(__file__).resolve().parents[1] / "slicer_worker/fixtures/tetrahedron.stl").read_bytes()
    with (patch.object(combined_service, "INSTALLER_UID", os.geteuid()),
          patch.object(cura_preview_service, "ENGINE_STORE", store.parent)):
        return {machine: verify_printer(runtime, receipt, source, machine,
                                       f"quality/{family}/{tag}_global_Normal_Quality.inst.cfg", offset)
                for machine, (family, tag, offset) in CASES.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", required=True, type=Path, help="Qualified cura-versions store")
    args = parser.parse_args()
    if args.store.name != "cura-versions":
        parser.error("The store must be the cura-versions directory")
    combined_service.block_worker_outbound_connections()
    print(json.dumps(verify_preview(args.store), sort_keys=True))
