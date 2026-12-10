"""Operator-only signed Cura witness for tree supports and raft with support paint.

Two separated overhangs share one model. Only one is painted; the other
shows whether paint introduces unrelated support. No app admission is granted
by this script. Run with --store pointing to an isolated signed store.
"""
import argparse
from collections import Counter
from itertools import accumulate
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.core.slicer_cura_brush_regions import prepare_cura_brush_model
from backend.core.slicer_placed_stl import build_placed_stl
from scripts.check_cura_brush_preview import _fingerprint, _cantilever, _stl, POSITION
from scripts.check_cura_nozzle_variant import (
    VERSION, MACHINE, QUALITY, MATERIAL, STOCK_VARIANT, STOCK_VARIANT_QUALITY, VARIANT, VARIANT_QUALITY,
)
from slicer_worker.combined_service import block_worker_outbound_connections
from slicer_worker.cura_acceptance import run_staged_acceptance
from slicer_worker.cura_placed_plate import native_placed_stl, signed_cura_plate
from slicer_worker.cura_profile_binding import bind_signed_cura_profiles
from slicer_worker.cura_runtime_lock import cura_runtime_lease
from slicer_worker.cura_toolpath_audit import inspect_cura_gcode_tools
from slicer_worker.cura_version_store import read_qualified_cura_version


def _model_fixture():
    faces = _cantilever()
    faces += [[(x, y + 45, z) for x, y, z in triangle] for triangle in faces]
    local = [[(x - 10, y - 32.5, z) for x, y, z in triangle] for triangle in faces]
    return _stl(faces), local


def _slice(runtime, receipt, plate, lease, variant, tool_quality, style, auto, slot):
    source, local = _model_fixture()
    binding = bind_signed_cura_profiles(
        runtime, VERSION, MACHINE, 1, quality_path=QUALITY, material_paths={0: MATERIAL},
        preserve_placement=True, variant_path=variant, variant_quality_path=tool_quality,
        source_receipt=receipt, _tree_supports=style == "tree", _raft_adhesion=style == "raft",
        _adhesion_mode="raft" if style == "raft" else "none",
    )
    bounds = {"bed_width": plate.width, "bed_depth": plate.depth}
    with TemporaryDirectory(prefix="cura-support-paint-tree-raft-") as directory:
        scratch = Path(directory)
        if slot is not None:
            brush = {"version": 2, "signature": _fingerprint(local), "regions": [{
                "slot": slot, "patches": [{"face": i, "polygon": [list(p) for p in local[i]]} for i in (12, 13)],
            }]}
            prepared = prepare_cura_brush_model(
                {**POSITION, "support_paint": brush}, source, **bounds, tool_count=1, base_tool=0,
            )
            stl = prepared.stl
            (scratch / "input.png").write_bytes(prepared.png)
            (scratch / "input.uv").write_bytes(prepared.uv)
        else:
            stl = build_placed_stl([(POSITION, source)], **bounds)
        stl, _ = native_placed_stl(plate, stl)
        (scratch / "input.stl").write_bytes(stl)
        run_staged_acceptance(
            runtime, scratch, machine_id=MACHINE, layer_height=binding.settings["layer_height"],
            supports=auto, adhesion="raft" if style == "raft" else None, _profile_binding=binding,
            _preserve_placement=True, _runtime_lease_fd=lease,
        )
        model, support = Counter(), Counter()

        def observe(tool, start, end, z, feature, delta):
            assert tool == 0
            key = (z, feature, *sorted((start, end)))
            if feature in {b"WALL-OUTER", b"WALL-INNER", b"SKIN", b"FILL"}:
                model[key] += 1
            if feature.startswith(b"SUPPORT"):
                support[key] += 1

        inspect_cura_gcode_tools(scratch / "output.gcode", _observe_flow=observe)
    raft_levels = ()
    if style == "raft":
        tool = binding.tools[0]
        raft_levels = tuple(accumulate([
            tool["raft_base_thickness"],
            *[tool["raft_interface_thickness"]] * tool["raft_interface_layers"],
            *[tool["raft_surface_thickness"]] * tool["raft_surface_layers"],
        ]))
    return model, support, raft_levels


def _partition(rows, raft_levels, split_y):
    regions = {name: Counter() for name in ("foundation", "painted", "control", "crossing")}
    for row, count in rows.items():
        z, _, start, end = row
        name = (
            "foundation" if raft_levels and z <= raft_levels[-1] + .005 else
            "painted" if max(start[1], end[1]) < split_y else
            "control" if min(start[1], end[1]) > split_y else "crossing"
        )
        regions[name][row] = count
    return regions


def _path_length(rows):
    return sum(math.dist(row[2], row[3]) * count for row, count in rows.items())


def prove(store, variants):
    with cura_runtime_lease(store, VERSION) as lease:
        runtime, qualification = read_qualified_cura_version(store, VERSION)
        receipt = qualification["source_receipt_sha256"]
        plate = signed_cura_plate(runtime, VERSION, MACHINE, receipt=receipt)
        split_y = POSITION["y_mm"] + plate.depth / 2
        results = {}
        for diameter, variant, tool_quality in variants:
            def slice_case(style, auto, slot=None):
                return _slice(runtime, receipt, plate, lease, variant, tool_quality, style, auto, slot)

            for style, auto in (("tree", True), ("tree", False), ("raft", False)):
                base_model, base_support, raft_levels = slice_case(style, auto)
                model_z = min(row[0] for row in base_model)
                base = _partition(base_support, raft_levels, split_y)
                if style == "raft":
                    assert raft_levels and model_z > raft_levels[-1] and base["foundation"]
                elif auto:
                    assert base["painted"] and base["control"]
                else:
                    assert not base_support
                for mode, slot in (("enforcer", 0), ("blocker", 1)):
                    model, support, selected_raft_levels = slice_case(style, auto, slot)
                    assert selected_raft_levels == raft_levels
                    assert model == base_model, "Paint changed native model deposition or first layer."
                    found = _partition(support, raft_levels, split_y)
                    if mode == "enforcer" and not auto:
                        assert _path_length(found["painted"]) > 100
                        assert not found["control"] and not found["crossing"]
                    if mode == "blocker" and auto:
                        assert not found["painted"] and found["control"] and not found["crossing"]
                    if mode == "blocker" and not auto:
                        assert support == base_support
                    levels = sorted({row[0] for row in found["foundation"]})
                    assert len(levels) == len(raft_levels) and all(
                        abs(actual - expected) <= .005 for actual, expected in zip(levels, raft_levels)
                    ), (diameter, style, auto, mode, levels, raft_levels)
                    key = f"{diameter}/{style}/{'automatic' if auto else 'manual'}/{mode}"
                    results[key] = {
                        "first_model_z_mm": model_z, "model_unchanged": True, "foundation_z_mm": levels,
                        "baseline_moves": {k: v.total() for k, v in base.items()},
                        "moves": {k: v.total() for k, v in found.items()},
                        "added_moves": {k: (v - base[k]).total() for k, v in found.items()},
                        "removed_moves": {k: (base[k] - v).total() for k, v in found.items()},
                        "deposited_mm": {k: round(_path_length(v), 2) for k, v in found.items()},
                    }
    return {"version": VERSION, "machine": MACHINE, "receipt": receipt, "cases": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, required=True)
    parser.add_argument("--include-alternate-nozzle", action="store_true")
    args = parser.parse_args()
    if args.store.name != "cura-versions":
        parser.error("Choose an isolated cura-versions store.")
    variants = [(0.4, STOCK_VARIANT, STOCK_VARIANT_QUALITY)]
    if args.include_alternate_nozzle:
        variants.append((0.6, VARIANT, VARIANT_QUALITY))
    block_worker_outbound_connections()
    print(json.dumps(prove(args.store.absolute(), variants), indent=2, sort_keys=True))
