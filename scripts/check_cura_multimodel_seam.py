"""Verify two independent seam masks against the signed CuraEngine 5.14 CLI.

This operator-only acceptance check exercises the native filename binding,
not the MakerVault HTTP worker. It never submits a job to a printer.

Run at repository root:
    PYTHONPATH=. python scripts/check_cura_multimodel_seam.py --store /path/to/cura-versions
"""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.core.slicer_cura_brush_regions import prepare_cura_brush_model
from backend.core.slicer_placed_stl import build_placed_stl
from backend.core.slicer_preview import generated_preview
from scripts.check_cura_brush_preview import (
    MACHINES, MATERIAL, POSITION, QUALITY, VERSION, _brush, _cube, _seam_starts, _stl,
)
from slicer_worker.combined_service import block_worker_outbound_connections
from slicer_worker.cura_acceptance import run_staged_acceptance
from slicer_worker.cura_placed_plate import native_placed_stl, signed_cura_plate
from slicer_worker.cura_profile_binding import bind_signed_cura_profiles
from slicer_worker.cura_version_store import read_qualified_cura_version


_MESHES = (("input", -38), ("model_1", 38))
_MASKS = {
    "left": {0: (4, 5, 10, 11), 1: (6, 7, 8, 9)},
    "right": {0: (6, 7, 8, 9), 1: (4, 5, 10, 11)},
}


def check(store, machine):
    runtime, record = read_qualified_cura_version(store, VERSION)
    receipt = record["source_receipt_sha256"]
    if record["status"] != "baseline_qualified" or record["candidate_only"] is not True:
        raise ValueError("Expected a qualified signed Cura candidate.")
    plate = signed_cura_plate(runtime, VERSION, machine, receipt=receipt)
    if not plate.brush_qualified or plate.tools != 1 or plate.centre_origin:
        raise ValueError("Expected a qualified single-tool, corner-origin plate.")
    binding = bind_signed_cura_profiles(
        runtime, VERSION, machine, 1, quality_path=QUALITY,
        material_paths={0: MATERIAL}, preserve_placement=True,
    )
    triangles = _cube()
    source = _stl(triangles)
    reports = {}

    def slice_pair(sides):
        with TemporaryDirectory(prefix="makervault-cura-multimodel-seam-") as directory:
            scratch = Path(directory)
            for (name, position), side in zip(_MESHES, sides):
                pose = dict(POSITION, x_mm=position)
                if side is None:
                    mesh = build_placed_stl([(pose, source)], bed_width=plate.width, bed_depth=plate.depth)
                else:
                    painted = prepare_cura_brush_model(
                        dict(pose, seam_paint=_brush(triangles, _MASKS[side])), source,
                        bed_width=plate.width, bed_depth=plate.depth, tool_count=1, base_tool=0,
                    )
                    mesh = painted.stl
                    (scratch / (name + ".uv")).write_bytes(painted.uv)
                    (scratch / (name + ".png")).write_bytes(painted.png)
                (scratch / (name + ".stl")).write_bytes(native_placed_stl(plate, mesh)[0])
            run_staged_acceptance(
                runtime, scratch, machine_id=machine, layer_height=binding.settings["layer_height"],
                extra_models=(("model_1.stl", 0),), supports=False, timeout_seconds=45,
                _profile_binding=binding, _preserve_placement=True,
            )
            preview = generated_preview((scratch / "output.gcode").read_text())
        if not preview["complete"] or preview["sampled"]:
            raise AssertionError("Expected complete, unsampled native toolpaths.")
        return preview

    for label, sides in (("unpainted", (None, None)), ("left-right", ("left", "right")),
                         ("right-left", ("right", "left"))):
        preview = slice_pair(sides)
        observations = {}
        for (name, dx), side in zip(_MESHES, sides):
            x, y = dx + plate.width / 2, POSITION["y_mm"] + plate.depth / 2
            # Non-overlapping XY windows avoid attributing one object's
            # first outer-wall start to the other object on the same layer.
            segments = [row for row in preview["segments"]
                        if all(abs(row[n] - x) < 11 for n in (0, 2))
                        and all(abs(row[n] - y) < 11 for n in (1, 3))]
            starts = _seam_starts({"segments": segments}, (x, y))
            expected = side or "right"
            if starts[expected] <= 0.85 * starts.total():
                raise AssertionError(f"{label} {name}: expected {expected}, observed {starts}")
            observations[name] = dict(starts)
        counts = {feature: preview["feature_counts"][feature] for feature in ("WALL-OUTER", "WALL-INNER", "SKIN")}
        if label == "unpainted":
            baseline_counts = counts
        elif counts != baseline_counts:
            raise AssertionError(f"{label} changed wall or skin counts: {counts} != {baseline_counts}")
        reports[label] = {"starts": observations, "feature_counts": counts}
    return {"version": VERSION, "machine": machine, "receipt": receipt, "cases": reports}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", required=True, type=Path, help="Installer cura-versions directory")
    parser.add_argument("--machine", default=MACHINES[0], choices=MACHINES)
    arguments = parser.parse_args()
    block_worker_outbound_connections()
    print(json.dumps(check(arguments.store, arguments.machine), sort_keys=True))
