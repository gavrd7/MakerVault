"""Check why Cura 5.14 native mesh roles are not regional wall overrides."""
import argparse
from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.core.slicer_preview import generated_preview
from scripts.check_cura_positive_modifier import MACHINES, MATERIAL, QUALITY, VERSION, _box_stl
from slicer_worker import combined_service, cura_runner
from slicer_worker.cura_acceptance import run_staged_acceptance
from slicer_worker.cura_placed_plate import signed_cura_plate
from slicer_worker.cura_profile_binding import bind_signed_cura_profiles
from slicer_worker.cura_version_store import read_qualified_cura_version


def _slice(runtime, machine, binding, case):
    with TemporaryDirectory(prefix="mv-cura-wall-modifier-") as temp:
        work = Path(temp)
        (work / "input.stl").write_bytes(_box_stl((-25, -12, 6), (34, 30, 12)))
        mesh_role = case in {"infill_mesh", "cutting_mesh"}
        if mesh_role:
            (work / "model_1.stl").write_bytes(_box_stl((-8, -12, 6), (12, 14, 8)))
        original_command = cura_runner.cura_offline_command

        def fixture_command(*args, **kwargs):
            command = original_command(*args, **kwargs)
            if mesh_role:
                # Operator-only probe; never part of the preview request schema.
                assert command[-2] == "-o"
                command[-2:-2] = ["-s", "wall_line_count=4", "-s", "top_layers=0", "-s", "bottom_layers=0"]
            return command

        with patch.object(cura_runner, "cura_offline_command", fixture_command):
            run_staged_acceptance(
                runtime, work, machine_id=machine, layer_height=0.2,
                supports=False, wall_count=4 if case == "whole_model" else None,
                adhesion="none", extra_models=(("model_1.stl", 0),) if mesh_role else (),
                mesh_settings={"model_1.stl": {case: True}} if mesh_role else {},
                _preserve_placement=True, _profile_binding=binding,
            )
        preview = generated_preview((work / "output.gcode").read_text())
        assert preview["complete"] and not preview["sampled"]
        return preview["segments"]


def _wall_crossings(segments, edge, at_y):
    hits = Counter()
    for x, y, end_x, end_y, z, feature, *_ in segments:
        if feature not in ("WALL-OUTER", "WALL-INNER") or not 4 <= z <= 8:
            continue
        if not min(y, end_y) <= at_y < max(y, end_y):
            continue
        cross_x = x + (end_x - x) * (at_y - y) / (end_y - y)
        if edge - 8 <= cross_x <= edge:
            hits[feature, round(cross_x - edge, 1)] += 1
    return hits


def check(store):
    runtime, qualification = read_qualified_cura_version(store, VERSION)
    evidence = {}
    for machine in MACHINES:
        plate = signed_cura_plate(runtime, VERSION, machine, receipt=qualification["source_receipt_sha256"])
        binding = bind_signed_cura_profiles(runtime, VERSION, machine, 1,
                                           quality_path=QUALITY, material_paths={0: MATERIAL})
        edge, center_y = plate.width / 2 - 8, plate.depth / 2 - 12
        candidates = {case: _slice(runtime, machine, binding, case)
                      for case in ("baseline", "whole_model", "infill_mesh", "cutting_mesh")}
        # Trace the same real perimeter inside and outside the selected strip.
        target = {case: _wall_crossings(paths, edge, center_y + 0.1) for case, paths in candidates.items()}
        outside = {case: _wall_crossings(paths, edge, center_y + 11) for case, paths in candidates.items()}
        assert target["baseline"] == outside["baseline"] and len(target["baseline"]) == 2
        assert target["whole_model"] == outside["whole_model"] and len(target["whole_model"]) == 4

        def partitions(crossings):
            # A native 4-wall model puts all wall paths within 1.5 mm
            # of the exterior. A new outer wall deep inside is a partition.
            return sum(count for (kind, offset), count in crossings.items()
                       if kind == "WALL-OUTER" and offset < -3)

        assert partitions(target["baseline"]) == partitions(target["whole_model"]) == 0
        for case in ("infill_mesh", "cutting_mesh"):
            assert outside[case] == outside["baseline"]
            assert partitions(target[case]) >= 20, (machine, case, target[case])
        evidence[machine] = {
            "baseline_wall_lines": len(target["baseline"]),
            "whole_model_wall_lines_outside_selection": len(outside["whole_model"]),
            "unintended_internal_outer_wall_crossings": {case: partitions(target[case])
                                                        for case in ("infill_mesh", "cutting_mesh")},
        }
    return evidence


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, required=True)
    args = parser.parse_args()
    combined_service.block_worker_outbound_connections()
    print(json.dumps(check(args.store), sort_keys=True))
