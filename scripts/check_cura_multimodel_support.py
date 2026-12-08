"""Verify independent support masks and mixed seam/support sidecars in Cura 5.14.

Operator-only native signed fixture. Run at repository root:
    PYTHONPATH=. python scripts/check_cura_multimodel_support.py --store /path/to/cura-versions
"""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.core.slicer_cura_brush_regions import prepare_cura_brush_model
from backend.core.slicer_preview import generated_preview
from scripts.check_cura_brush_preview import (
    MACHINES, MATERIAL, POSITION, QUALITY, VERSION, _brush, _cantilever, _cube, _seam_starts, _stl,
)
from slicer_worker.combined_service import block_worker_outbound_connections
from slicer_worker.cura_acceptance import run_staged_acceptance
from slicer_worker.cura_placed_plate import native_placed_stl, signed_cura_plate
from slicer_worker.cura_profile_binding import bind_signed_cura_profiles
from slicer_worker.cura_version_store import read_qualified_cura_version


_MESHES = (("input", -38), ("model_1", 38))
_SEAM = {
    "left": {0: (4, 5, 10, 11), 1: (6, 7, 8, 9)},
    "right": {0: (6, 7, 8, 9), 1: (4, 5, 10, 11)},
}
_SUPPORT = {"enforcer": {0: (12, 13)}, "blocker": {1: (12, 13)}}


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
    reports = {}

    def slice_pair(brushes):
        with TemporaryDirectory(prefix="makervault-cura-multimodel-support-") as directory:
            scratch = Path(directory)
            for (name, position), (feature, effect) in zip(_MESHES, brushes):
                triangles, masks = (_cube(), _SEAM) if feature == "seam" else (_cantilever(), _SUPPORT)
                pose = dict(POSITION, x_mm=position)
                pose[feature + "_paint"] = _brush(triangles, masks[effect])
                painted = prepare_cura_brush_model(
                    pose, _stl(triangles), bed_width=plate.width, bed_depth=plate.depth,
                    tool_count=1, base_tool=0,
                )
                (scratch / (name + ".stl")).write_bytes(native_placed_stl(plate, painted.stl)[0])
                (scratch / (name + ".uv")).write_bytes(painted.uv)
                (scratch / (name + ".png")).write_bytes(painted.png)
            run_staged_acceptance(
                runtime, scratch, machine_id=machine, layer_height=binding.settings["layer_height"],
                extra_models=(("model_1.stl", 0),), supports=True, timeout_seconds=45,
                _profile_binding=binding, _preserve_placement=True,
            )
            preview = generated_preview((scratch / "output.gcode").read_text())
        if not preview["complete"] or preview["sampled"]:
            raise AssertionError("Expected complete, unsampled native toolpaths.")
        return preview

    cases = (
        ("enforcer-blocker", (("support", "enforcer"), ("support", "blocker"))),
        ("blocker-enforcer", (("support", "blocker"), ("support", "enforcer"))),
        ("both-blocked", (("support", "blocker"), ("support", "blocker"))),
        ("seam-left-support-enforcer", (("seam", "left"), ("support", "enforcer"))),
        ("seam-right-support-blocker", (("seam", "right"), ("support", "blocker"))),
    )
    counts_by_geometry = {}
    for label, brushes in cases:
        preview = slice_pair(brushes)
        observations = {}
        for (name, dx), (feature, effect) in zip(_MESHES, brushes):
            x, y = dx + plate.width / 2, POSITION["y_mm"] + plate.depth / 2
            segments = [row for row in preview["segments"]
                        if all(abs(row[n] - x) < 16 for n in (0, 2))
                        and all(abs(row[n] - y) < 16 for n in (1, 3))]
            supports = sum(row[5] == "SUPPORT" for row in segments)
            if effect == "enforcer":
                if supports < 1000:
                    raise AssertionError(f"{label} {name}: expected enforcer supports, observed {supports}")
            elif supports != 0:
                raise AssertionError(f"{label} {name}: expected zero supports, observed {supports}")
            observations[name] = {"support_segments": supports}
            if feature == "seam":
                starts = _seam_starts({"segments": segments}, (x, y))
                if starts[effect] <= 0.85 * starts.total():
                    raise AssertionError(f"{label} {name}: expected {effect}, observed {starts}")
                observations[name]["starts"] = dict(starts)
        counts = {feature: preview["feature_counts"][feature] for feature in ("WALL-OUTER", "WALL-INNER", "SKIN")}
        geometry = tuple(feature for feature, _ in brushes)
        if counts != counts_by_geometry.setdefault(geometry, counts):
            raise AssertionError(f"{label} changed wall or skin counts: {counts}")
        reports[label] = {"objects": observations, "feature_counts": counts}
    return {"version": VERSION, "machine": machine, "receipt": receipt, "cases": reports}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", required=True, type=Path, help="Installer cura-versions directory")
    parser.add_argument("--machine", default=MACHINES[0], choices=MACHINES)
    arguments = parser.parse_args()
    block_worker_outbound_connections()
    print(json.dumps(check(arguments.store, arguments.machine), sort_keys=True))
