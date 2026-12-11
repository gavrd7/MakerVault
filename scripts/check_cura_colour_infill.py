"""Compare signed S5 colour-only and regional-infill paths without enabling the combination.

From the repo root: PYTHONPATH=. python scripts/check_cura_colour_infill.py --store /absolute/cura-versions
The diagnostic uses fixed synthetic geometry. It has no API or printer access.
"""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.core.slicer_cura_brush_regions import prepare_cura_brush_model
from backend.core.slicer_preview import generated_preview
from scripts.check_cura_brush_preview import _cube, _stl
from scripts.check_cura_colour_preview import CASES, MATERIAL, PLACEMENT, VERSION, _brush
from scripts.check_cura_multimodel_colour import POLYGONS, scale_z
from scripts.check_cura_positive_modifier import _box_stl, _fill
from slicer_worker import cura_runner
from slicer_worker.combined_service import block_worker_outbound_connections
from slicer_worker.cura_acceptance import run_staged_acceptance
from slicer_worker.cura_placed_plate import native_placed_stl, signed_cura_plate
from slicer_worker.cura_profile_binding import bind_signed_cura_profiles
from slicer_worker.cura_toolpath_audit import audit_cura_colour_walls
from slicer_worker.cura_version_store import read_qualified_cura_version

MACHINE = "ultimaker_s5"
LAYERS = (4.3, 10.6)


def _outer_walls(rows):
    result = defaultdict(list)
    for x, y, x1, y1, z, feature, _, tool in rows:
        if feature == "WALL-OUTER":
            result[(round(z, 4), tool)].append((x, y, x1, y1))
    return result


def _distance(point, segment):
    x, y, x1, y1 = segment
    dx, dy = x1 - x, y1 - y
    squared = dx * dx + dy * dy
    k = min(1, max(0, ((point[0] - x) * dx + (point[1] - y) * dy) / squared)) if squared else 0
    return math.hypot(point[0] - x - k * dx, point[1] - y - k * dy)


def _max_outer_wall_shift(reference, other):
    # Compare centreline geometry, not segment counts or iteration order.
    # Native repeat slices can split the same deposited line differently.
    a, b = _outer_walls(reference), _outer_walls(other)
    assert a.keys() == b.keys(), "Cura changed which layers/tools have outer walls."
    result = {tool: (0.0, None) for _, tool in a}
    for key, original in a.items():
        for source, target in ((original, b[key]), (b[key], original)):
            for x, y, x1, y1 in source:
                for point in ((x, y), (x1, y1), ((x + x1) / 2, (y + y1) / 2)):
                    delta = min(_distance(point, segment) for segment in target)
                    if delta > result[key[1]][0]:
                        result[key[1]] = (delta, key[0])
    return {tool: {"shift_mm": round(delta, 4), "layer_z_mm": z} for tool, (delta, z) in result.items()}


def check(store):
    runtime, record = read_qualified_cura_version(store.resolve(strict=True), VERSION)
    receipt = record["source_receipt_sha256"]
    plate = signed_cura_plate(runtime, VERSION, MACHINE, receipt=receipt)
    profile = bind_signed_cura_profiles(
        runtime, VERSION, MACHINE, 2, quality_path=f"quality/{CASES[MACHINE][0]}_global_Normal_Quality.inst.cfg",
        material_paths={0: MATERIAL, 1: MATERIAL}, preserve_placement=True,
    )
    cx, cy = plate.width / 2 + PLACEMENT["x_mm"], plate.depth / 2 + PLACEMENT["y_mm"]
    triangles = scale_z(_cube(), 1.5)
    paint = prepare_cura_brush_model(
        {**PLACEMENT, "colour_paint": _brush(triangles, scale_z(POLYGONS["front"], 1.5))},
        _stl(triangles), bed_width=plate.width, bed_depth=plate.depth, tool_count=2, base_tool=0,
        colour_tool_indices={0: 1},
    )
    native_command = cura_runner.cura_offline_command

    def run(density=None, crosses=False):
        def diagnostic_command(*args, **kwargs):
            command = native_command(*args, **kwargs)
            assert density in (0, 60, 100) and command[-2] == "-o"
            assert command[command.index("-l", command.index("-l") + 1) - 1] == "-e0"
            # Fixed operator-only equivalent of the existing single-tool
            # per-mesh controls. Do not grant any additional worker/API scope.
            pattern = "lines" if density == 100 else "grid"
            distance = .4 if density == 100 else round(80 / density, 6) if density else 0
            fields = ("infill_mesh=true", "wall_line_count=0", "top_layers=0", "bottom_layers=0",
                      f"infill_pattern={pattern}", "infill_line_width=0.4",
                      f"infill_sparse_density={density}", f"infill_line_distance={distance}")
            return [*command[:-2], *(v for key in fields for v in ("-s", key)), *command[-2:]]

        with TemporaryDirectory(prefix="cura-s5-colour-infill-") as d:
            scratch = Path(d)
            bounds = []
            (scratch / "input.stl").write_bytes(native_placed_stl(plate, paint.stl, xy_bounds=bounds)[0])
            (scratch / "input.uv").write_bytes(paint.uv)
            (scratch / "input.png").write_bytes(paint.png)
            models = ()
            if density is not None:
                offset, width = (8, 12) if crosses else (3, 8)
                raw = bytes(_box_stl((cx + offset, cy, 7.5), (width, 12, 7)))
                (scratch / "model_1.stl").write_bytes(native_placed_stl(plate, raw, nonprinting=True)[0])
                models = (("model_1.stl", 0),)
            with patch.object(cura_runner, "cura_offline_command", diagnostic_command if models else native_command):
                run_staged_acceptance(
                    runtime, scratch, machine_id=MACHINE, layer_height=profile.settings["layer_height"],
                    extruder_count=2, extra_models=models, supports=False, prime_tower=False, timeout_seconds=45,
                    _profile_binding=profile, _preserve_placement=True,
                )
            path = scratch / "output.gcode"
            audit_cura_colour_walls(path, bounds[0], offsets=plate.tool_offsets)
            preview = generated_preview(path.read_text())
            assert preview["complete"] and not preview["sampled"]
            rows = []
            for x, y, x1, y1, z, kind, feed, tool in preview["segments"]:
                dx, dy = plate.tool_offsets[tool]
                rows.append((x + dx, y + dy, x1 + dx, y1 + dy, z, kind, feed, tool))
            return rows

    base, repeat = run(), run()
    repeated = _max_outer_wall_shift(base, repeat)
    result = {"receipt": receipt, "repeat_control": repeated, "cases": {}}
    for crosses in (False, True):
        interior = (cx + .5, cy - 5, cx + 5.5, cy + 5)
        straddle = (cx + 3, cy - 5, cx + 8.5, cy + 5)
        selected = straddle if crosses else interior
        disjoint = (cx - 8, cy - 5, cx - 3, cy + 5)
        baseline = _fill(base, selected, LAYERS)
        assert baseline > 500
        for density in (0, 60, 100):
            rows = run(density, crosses)
            inside = _fill(rows, selected, LAYERS)
            t1 = _fill([row for row in rows if row[7] == 1], selected, LAYERS)
            shift = _max_outer_wall_shift(base, rows)
            assert abs(_fill(rows, disjoint, LAYERS) - _fill(base, disjoint, LAYERS)) < .2
            assert abs(_fill(rows, selected, (11.5, 13)) - _fill(base, selected, (11.5, 13))) < .1
            if crosses:
                assert t1 > 100, "The previously retained T1 infill disappeared; requalify the combination."
                assert shift[1]["shift_mm"] >= .32 > repeated[1]["shift_mm"], (
                    "No clear painted-wall displacement over the no-modifier repeat; requalify the combination."
                )
                if density == 0:
                    assert abs(inside - t1) < .1, "Only unmodified T1 infill should remain."
            else:
                assert t1 < .01
                if density == 0:
                    assert inside < .01
                else:
                    assert inside / baseline > (1.3 if density == 60 else 2.2)
            result["cases"][f"{'straddle' if crosses else 'interior'}-{density}"] = {
                "baseline_infill_mm": round(baseline, 3), "infill_mm": round(inside, 3),
                "T1_infill_mm": round(t1, 3), "outer_wall_shift": shift,
            }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", required=True, type=Path)
    arguments = parser.parse_args()
    block_worker_outbound_connections()
    print(json.dumps(check(arguments.store), sort_keys=True))
