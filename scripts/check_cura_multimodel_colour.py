"""Verify independent colour atlases on two placed S5 models in signed Cura 5.14.

Operator-only, no app or printer submission. From the repository root:
    PYTHONPATH=. python scripts/check_cura_multimodel_colour.py --store /path/to/cura-versions
"""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.core.slicer_cura_brush_regions import prepare_cura_brush_model
from backend.core.slicer_placed_stl import build_placed_stl
from backend.core.slicer_preview import generated_preview
from scripts.check_cura_brush_preview import _cube, _stl
from scripts.check_cura_colour_preview import CASES, MATERIAL, VERSION, _brush
from scripts.check_cura_positive_modifier import _inside_length
from slicer_worker.combined_service import block_worker_outbound_connections
from slicer_worker.cura_acceptance import run_staged_acceptance
from slicer_worker.cura_placed_plate import native_placed_stl, native_prime_tower, signed_cura_plate
from slicer_worker.cura_toolpath_audit import audit_cura_prime_tower
from slicer_worker.cura_profile_binding import bind_signed_cura_profiles
from slicer_worker.cura_version_store import read_qualified_cura_version

MACHINE = "ultimaker_s5"
PLACEMENT = {"y_mm": 10, "rotation_deg": 0, "scale_percent": 100}
MESHES = (("input", -42), ("model_1", 42))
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


def check(store, *, with_tower=False):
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
    triangles = _cube()
    source = _stl(triangles)

    def slice_pair(sides, tower):
        with TemporaryDirectory(prefix="makervault-cura-multimodel-colour-") as directory:
            scratch = Path(directory)
            bounds = []
            for (name, position), side in zip(MESHES, sides):
                pose = dict(PLACEMENT, x_mm=position)
                if side is None:
                    mesh = build_placed_stl([(pose, source)], bed_width=plate.width, bed_depth=plate.depth)
                else:
                    painted = prepare_cura_brush_model(
                        dict(pose, colour_paint=_brush(triangles, POLYGONS[side])), source,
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
                extruder_count=2, extra_models=(("model_1.stl", 0),),
                supports=False, prime_tower=tower is not None, prime_tower_xy=xy, timeout_seconds=45,
                _profile_binding=binding, _preserve_placement=True,
            )
            output = scratch / "output.gcode"
            preview = generated_preview(output.read_text())
            tower_counts = audit_cura_prime_tower(output, region, offsets=plate.tool_offsets) if tower else None
        assert preview["complete"] and not preview["sampled"]
        return preview, tower_counts

    reports = {}
    cases = [("unpainted", (None, None), None), ("front-back", ("front", "back"), None),
             ("back-front", ("back", "front"), None)]
    if with_tower:
        cases += [("front-back-tower", ("front", "back"), {"x": 55, "y": 60}),
                  ("back-front-moved-tower", ("back", "front"), {"x": 215, "y": 60})]
    for label, sides, tower in cases:
        preview, tower_counts = slice_pair(sides, tower)
        centers = [(plate.width / 2 + dx, plate.depth / 2 + PLACEMENT["y_mm"]) for _, dx in MESHES]
        objects = {name: {0: [], 1: []} for name, _ in MESHES}
        for row in preview["segments"]:
            if row[5] != "WALL-OUTER":
                continue
            tool = row[7]
            assert tool in (0, 1)
            sx, sy = plate.tool_offsets[tool]
            nozzle = ((row[0] + sx, row[1] + sy), (row[2] + sx, row[3] + sy))
            matching = [name for ((name, _), (cx, cy)) in zip(MESHES, centers)
                        if all(abs(x - cx) <= 11 and abs(y - cy) <= 11 for x, y in nozzle)]
            assert len(matching) == 1, (label, nozzle)
            objects[matching[0]][tool].append(nozzle)
        reports[label] = {"tower": {"position": tower, "deposition_moves": tower_counts}} if tower else {}
        for ((name, _), (cx, cy)), side in zip(zip(MESHES, centers), sides):
            t0, t1 = objects[name][0], objects[name][1]
            assert len(t0) > 100
            opposite_length = 0.0
            if side is None:
                assert not t1, (label, name, len(t1))
            else:
                assert len(t1) > 100
                band = (cy - 11, cy + .15) if side == "front" else (cy - .15, cy + 11)
                t1_points = [point for segment in t1 for point in segment]
                assert all(cx + 5 <= x <= cx + 11 and band[0] <= y <= band[1] for x, y in t1_points)
                assert max(y for _, y in t1_points) - min(y for _, y in t1_points) > 7
                # Native T0 must still print the unpainted half of the same
                # right face, as well as the far-left face on each object.
                opposite = (cy + .5, cy + 11) if side == "front" else (cy - 11, cy - .5)
                witness = (cx + 9, opposite[0], cx + 11, opposite[1])
                opposite_length = sum(
                    _inside_length((start[0], start[1], end[0], end[1]), witness) for start, end in t0
                )
                assert opposite_length > 500, (label, name, opposite_length)
                assert any(all(x <= cx - 9 for x, _ in segment) for segment in t0)
            reports[label][name] = {"t0_outer_walls": len(t0), "t1_outer_walls": len(t1),
                                    "t0_unpainted_right_mm": round(opposite_length, 3),
                                    "t1_nozzle_y": ([round(min(y for segment in t1 for _, y in segment), 3),
                                                     round(max(y for segment in t1 for _, y in segment), 3)] if t1 else [])}
    return {"version": VERSION, "machine": MACHINE, "receipt": receipt, "offsets": plate.tool_offsets,
            "cases": reports}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", required=True, type=Path, help="Installer cura-versions directory")
    parser.add_argument("--with-tower", action="store_true", help="Also audit the movable tower with opposite paint masks")
    arguments = parser.parse_args()
    block_worker_outbound_connections()
    print(json.dumps(check(arguments.store, with_tower=arguments.with_tower), sort_keys=True))
