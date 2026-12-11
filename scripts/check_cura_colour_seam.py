"""Reproduce the signed S5 colour+seam limitation, without enabling the mode.

Use only an isolated qualified Cura store. This operator fixture constructs
its own masks and uses native CuraEngine; no application or printer traffic.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.core.slicer_cura_brush_regions import prepare_cura_brush_model
from backend.core.slicer_preview import generated_preview
from scripts.check_cura_brush_preview import _brush, _cube, _stl
from scripts.check_cura_colour_preview import CASES, MATERIAL, PLACEMENT, VERSION
from slicer_worker.combined_service import block_worker_outbound_connections
from slicer_worker.cura_acceptance import run_staged_acceptance
from slicer_worker.cura_placed_plate import native_placed_stl, signed_cura_plate
from slicer_worker.cura_profile_binding import bind_signed_cura_profiles
from slicer_worker.cura_runtime_lock import cura_runtime_lease
from slicer_worker.cura_version_store import read_qualified_cura_version

_MACHINE = "ultimaker_s5"
_SIDE_FACES = (4, 5, 6, 7, 8, 9, 10, 11)


def check(store):
    with cura_runtime_lease(store, VERSION) as lease:
        runtime, report = read_qualified_cura_version(store, VERSION)
        assert report["status"] == "baseline_qualified" and report["candidate_only"] is True
        receipt = report["source_receipt_sha256"]
        plate = signed_cura_plate(runtime, VERSION, _MACHINE, receipt=receipt)
        assert plate.colour_qualified and plate.tool_offsets == ((0, 0), (22, 0))
        binding = bind_signed_cura_profiles(
            runtime, VERSION, _MACHINE, 2,
            quality_path=f"quality/{CASES[_MACHINE][0]}_global_Normal_Quality.inst.cfg",
            material_paths={0: MATERIAL, 1: MATERIAL}, preserve_placement=True,
        )
        triangles = _cube()
        # T1 covers *both* target walls and their common right-hand side, so
        # the comparison does not ask Cura to start T1 on a T0-only surface.
        colour = _brush(triangles, {0: _SIDE_FACES[:6]})
        colour["palette"] = [{"color": "#ef5000", "label": "T1"}]
        centre = (plate.width / 2 + PLACEMENT["x_mm"], plate.depth / 2 + PLACEMENT["y_mm"])
        cases = {}
        for label, target in (("colour_only", ()), ("front", (4, 5)), ("back", (8, 9))):
            item = {**PLACEMENT, "colour_paint": colour}
            if target:
                item["seam_paint"] = _brush(triangles, {0: target, 1: tuple(
                    face for face in _SIDE_FACES if face not in target)})
            generated = prepare_cura_brush_model(
                item, _stl(triangles), bed_width=plate.width, bed_depth=plate.depth,
                tool_count=2, base_tool=0, colour_tool_indices={0: 1},
            )
            with TemporaryDirectory(prefix="mv-cura-s5-colour-seam-") as directory:
                root = Path(directory)
                (root / "input.stl").write_bytes(native_placed_stl(plate, generated.stl)[0])
                (root / "input.uv").write_bytes(generated.uv)
                (root / "input.png").write_bytes(generated.png)
                run_staged_acceptance(
                    runtime, root, machine_id=_MACHINE, layer_height=binding.settings["layer_height"],
                    supports=False, prime_tower=False, extruder_count=2, timeout_seconds=45,
                    _profile_binding=binding, _preserve_placement=True, _runtime_lease_fd=lease,
                )
                preview = generated_preview((root / "output.gcode").read_text())
            assert preview["complete"] and not preview["sampled"]
            case = {}
            for tool, (dx, dy) in enumerate(plate.tool_offsets):
                rows = [row for row in preview["segments"] if row[5] == "WALL-OUTER" and row[7] == tool]
                assert len(rows) > 100 and all(abs(row[i] + dx - centre[0]) < 11 for row in rows for i in (0, 2))
                assert all(abs(row[i] + dy - centre[1]) < 11 for row in rows for i in (1, 3))
                starts = {}
                for x, y, _ex, _ey, z, *_ in rows:
                    starts.setdefault(z, "back" if y + dy > centre[1] else "front")
                assert len(starts) > 80
                bands = Counter(starts.values())
                if tool == 1:
                    for sign in (-1, 1):
                        assert sum(all((row[i] + dy - centre[1]) * sign > 8 for i in (1, 3))
                                   for row in rows) > 50, "T1 must deposit on both target walls"
                case[f"T{tool}"] = {"first_wall_starts": dict(bands), "outer_walls": len(rows)}
            cases[label] = case
        assert cases["front"]["T0"]["first_wall_starts"]["front"] > 85
        assert cases["back"]["T0"]["first_wall_starts"]["back"] > 85
        assert all(cases[label]["T1"]["first_wall_starts"]["back"] > 85 for label in cases), (
            "Native T1 seam behaviour changed; review mixed colour/seam qualification."
        )
        assert read_qualified_cura_version(store, VERSION) == (runtime, report)
    return {"machine": _MACHINE, "receipt": receipt, "cases": cases}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", required=True, type=Path)
    args = parser.parse_args()
    block_worker_outbound_connections()
    print(json.dumps(check(args.store), sort_keys=True))
