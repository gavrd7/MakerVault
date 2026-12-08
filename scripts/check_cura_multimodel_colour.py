"""Verify independent colour atlases on separated S5 models in signed Cura 5.14.

Operator-only, no app or printer submission. From the repository root:
    PYTHONPATH=. python scripts/check_cura_multimodel_colour.py --store /path/to/cura-versions
"""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.core.slicer_cura_brush_regions import prepare_cura_brush_model
from backend.core.slicer_placed_stl import build_placed_stl
from scripts.check_cura_brush_preview import _cube, _stl
from scripts.check_cura_colour_preview import CASES, MATERIAL, VERSION, _brush
from scripts.check_cura_positive_modifier import _inside_length
from slicer_worker.combined_service import block_worker_outbound_connections
from slicer_worker.cura_acceptance import run_staged_acceptance
from slicer_worker.cura_placed_plate import native_placed_stl, native_prime_tower, signed_cura_plate
from slicer_worker.cura_toolpath_audit import audit_cura_prime_tower, inspect_cura_gcode_tools
from slicer_worker.cura_profile_binding import bind_signed_cura_profiles
from slicer_worker.cura_version_store import read_qualified_cura_version

MACHINE = "ultimaker_s5"
PLACEMENT = {"y_mm": 10, "rotation_deg": 0, "scale_percent": 100}
PAIR = ((-42, 10), (42, 10))
GRID = tuple((x, y) for y in (-45, 10, 65) for x in (-100, -34, 34, 100))
POLYGONS = {
    "front": (
        [[10, -10, 0], [10, 0, 0], [10, 0, 5]],
        [[10, -10, 0], [10, 0, 5], [10, 0, 10], [10, -10, 10]],
    ),
    "back": (
        [[10, 0, 0], [10, 10, 0], [10, 10, 10], [10, 0, 5]],
        [[10, 0, 5], [10, 10, 10], [10, 0, 10]],
    ),
}


def scale_z(rows, height_scale):
    return [[[x, y, z * height_scale] for x, y, z in row] for row in rows]


def colour_wall_witness(path, plate, positions, sides, *, height_scale=1):
    """Audit every native outer wall, independently of display sampling."""
    names = ["input", *(f"model_{i}" for i in range(1, len(positions)))]
    centers = [(plate.width / 2 + x, plate.depth / 2 + y) for x, y in positions]
    objects = {name: {0: [], 1: []} for name in names}

    def wall(tool, start, end):
        assert tool in (0, 1)
        dx, dy = plate.tool_offsets[tool]
        nozzle = tuple((point[b"X"] + dx, point[b"Y"] + dy) for point in (start, end))
        matching = [name for name, (cx, cy) in zip(names, centers, strict=True)
                    if all(abs(x - cx) <= 11 and abs(y - cy) <= 11 for x, y in nozzle)]
        assert len(matching) == 1, nozzle
        objects[matching[0]][tool].append(nozzle)

    inspect_cura_gcode_tools(path, _observe_wall=wall)
    report = {}
    for name, (cx, cy), side in zip(names, centers, sides, strict=True):
        t0, t1 = objects[name][0], objects[name][1]
        assert len(t0) > 100
        opposite_length = 0.0
        if side is None:
            assert not t1, (name, len(t1))
        else:
            assert len(t1) > 100
            band = (cy - 11, cy + .15) if side == "front" else (cy - .15, cy + 11)
            t1_points = [point for segment in t1 for point in segment]
            assert all(cx + 5 <= x <= cx + 11 and band[0] <= y <= band[1] for x, y in t1_points)
            assert max(y for _, y in t1_points) - min(y for _, y in t1_points) > 7
            opposite = (cy + .5, cy + 11) if side == "front" else (cy - 11, cy - .5)
            witness = (cx + 9, opposite[0], cx + 11, opposite[1])
            opposite_length = sum(
                _inside_length((start[0], start[1], end[0], end[1]), witness) for start, end in t0
            )
            assert opposite_length > 500 * height_scale, (name, opposite_length)
            assert any(all(x <= cx - 9 for x, _ in segment) for segment in t0)
        report[name] = {"t0_outer_walls": len(t0), "t1_outer_walls": len(t1),
                        "t0_unpainted_right_mm": round(opposite_length, 3),
                        "t1_nozzle_y": ([round(min(y for segment in t1 for _, y in segment), 3),
                                         round(max(y for segment in t1 for _, y in segment), 3)] if t1 else [])}
    return report


def check(store, *, with_tower=False, model_count=2, with_plain=False):
    positions = PAIR if model_count == 2 else GRID[:model_count]
    # The crowded fixture stays within the authenticated preview's 4 MiB
    # output envelope without weakening the per-model spatial witnesses.
    height_scale = .45 if model_count == 12 else 1
    names = ["input", *(f"model_{i}" for i in range(1, len(positions)))]
    runtime, record = read_qualified_cura_version(store, VERSION)
    receipt = record["source_receipt_sha256"]
    if record["status"] != "baseline_qualified" or record["candidate_only"] is not True:
        raise ValueError("Expected a qualified signed Cura candidate.")
    plate = signed_cura_plate(runtime, VERSION, MACHINE, receipt=receipt)
    if not plate.colour_qualified or plate.tools != 2 or plate.centre_origin:
        raise ValueError("Expected a qualified dual-tool, corner-origin S5 plate.")
    assert plate.tool_offsets == ((0, 0), (CASES[MACHINE][1], 0))
    binding = bind_signed_cura_profiles(
        runtime, VERSION, MACHINE, 2, quality_path=f"quality/{CASES[MACHINE][0]}_global_Normal_Quality.inst.cfg",
        material_paths={0: MATERIAL, 1: MATERIAL}, preserve_placement=True,
    )
    triangles = scale_z(_cube(), height_scale)
    source = _stl(triangles)

    def slice_plate(sides, tower):
        with TemporaryDirectory(prefix="makervault-cura-multimodel-colour-") as directory:
            scratch = Path(directory)
            bounds = []
            for name, (x, y), side in zip(names, positions, sides, strict=True):
                pose = dict(PLACEMENT, x_mm=x, y_mm=y)
                if side is None:
                    mesh = build_placed_stl([(pose, source)], bed_width=plate.width, bed_depth=plate.depth)
                else:
                    painted = prepare_cura_brush_model(
                        dict(pose, colour_paint=_brush(triangles, scale_z(POLYGONS[side], height_scale))), source,
                        bed_width=plate.width, bed_depth=plate.depth, tool_count=2,
                        base_tool=0, colour_tool_indices={0: 1},
                    )
                    assert painted.used_tools == {0, 1}
                    mesh = painted.stl
                    (scratch / (name + ".uv")).write_bytes(painted.uv)
                    (scratch / (name + ".png")).write_bytes(painted.png)
                (scratch / (name + ".stl")).write_bytes(native_placed_stl(plate, mesh, xy_bounds=bounds)[0])
            xy, region = native_prime_tower(plate, tower, bounds) if tower else (None, None)
            run_staged_acceptance(
                runtime, scratch, machine_id=MACHINE, layer_height=binding.settings["layer_height"],
                extruder_count=2, extra_models=tuple((name + ".stl", 0) for name in names[1:]),
                supports=False, prime_tower=tower is not None, prime_tower_xy=xy, timeout_seconds=45,
                _profile_binding=binding, _preserve_placement=True,
            )
            output = scratch / "output.gcode"
            report = colour_wall_witness(output, plate, positions, sides, height_scale=height_scale)
            if tower:
                counts = audit_cura_prime_tower(output, region, offsets=plate.tool_offsets)
                report["tower"] = {"position": tower, "deposition_moves": counts}
            return report

    reports = {}
    a, b = [tuple(("front", "back")[(index + shift) % 2] for index in range(model_count))
            for shift in (0, 1)]
    cases = [("paint-forward", a, None), ("paint-reversed", b, None)]
    if model_count == 2:
        cases.insert(0, ("unpainted", (None, None), None))
    if with_tower:
        y = 60 if model_count == 2 else 10
        cases += [("paint-forward-tower", a, {"x": 55, "y": y}),
                  ("paint-reversed-moved-tower", b, {"x": 215, "y": y})]
    if with_plain:
        cases += [("plain-first", (None, *a[1:]), None),
                  ("plain-last", (*b[:-1], None), {"x": 215, "y": 60 if model_count == 2 else 10}
                   if with_tower else None)]
    for label, sides, tower in cases:
        reports[label] = slice_plate(sides, tower)
    return {"version": VERSION, "machine": MACHINE, "receipt": receipt, "offsets": plate.tool_offsets,
            "cases": reports}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", required=True, type=Path, help="Installer cura-versions directory")
    parser.add_argument("--with-tower", action="store_true", help="Also audit the movable tower with opposite paint masks")
    parser.add_argument("--model-count", type=int, choices=range(2, 13), default=2)
    parser.add_argument("--with-plain", action="store_true", help="Also audit plain T0 companions")
    arguments = parser.parse_args()
    block_worker_outbound_connections()
    print(json.dumps(check(arguments.store, with_tower=arguments.with_tower, model_count=arguments.model_count, with_plain=arguments.with_plain), sort_keys=True))
