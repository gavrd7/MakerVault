"""Operator-only signed Cura witness for support painting with a negative cutter.

This compares prepared meshes and atlases directly in CuraEngine. The
separate signed application tests exercise Workbench and the private queue.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.core.slicer_cura_brush_regions import prepare_cura_brush_model
from backend.core.slicer_cura_negative import cura_cutter_stls
from backend.core.slicer_preview import generated_preview
from scripts.check_cura_brush_preview import MACHINES, POSITION, VERSION, _brush, _cantilever, _stl
from scripts.check_cura_positive_modifier import VOLUME_WITNESS_SELECTIONS, _inside_length
from slicer_worker.combined_service import block_worker_outbound_connections
from slicer_worker.cura_acceptance import run_staged_acceptance
from slicer_worker.cura_placed_plate import native_placed_stl, signed_cura_plate
from slicer_worker.cura_profile_binding import bind_signed_cura_profiles
from slicer_worker.cura_runtime_lock import cura_runtime_lease
from slicer_worker.cura_version_store import read_qualified_cura_version


def _slice(store, machine, *, automatic=False, slot=0, cutter=None, nozzle=None, shape_name="box"):
    with cura_runtime_lease(store, VERSION) as lease:
        runtime, qualification = read_qualified_cura_version(store, VERSION)
        receipt = qualification["source_receipt_sha256"]
        plate = signed_cura_plate(runtime, VERSION, machine, receipt=receipt)
        assert plate.tools == 1 and not plate.centre_origin
        quality, material = VOLUME_WITNESS_SELECTIONS[machine]
        variants = {}
        if nozzle is not None:
            quality, material, variant, tool_quality = nozzle
            variants = {"variant_path": variant, "variant_quality_path": tool_quality,
                        "source_receipt": receipt}
        binding = bind_signed_cura_profiles(
            runtime, VERSION, machine, 1, quality_path=quality,
            material_paths={0: material}, preserve_placement=True, **variants,
        )
        faces = _cantilever()
        painted = prepare_cura_brush_model(
            {**POSITION, "support_paint": _brush(faces, {slot: (12, 13)})},
            _stl(faces), bed_width=plate.width, bed_depth=plate.depth, tool_count=1, base_tool=0,
        )
        with TemporaryDirectory(prefix="cura-support-cutter-") as directory:
            scratch = Path(directory)
            stl, _ = native_placed_stl(plate, painted.stl)
            for name, data in (("stl", stl), ("uv", painted.uv), ("png", painted.png)):
                (scratch / f"input.{name}").write_bytes(data)
            options = {}
            if cutter is not None:
                dx, z = cutter
                shape = dict(kind="negative", shape=shape_name, coordinate_space="world", settings={},
                             x_mm=POSITION["x_mm"] + dx, y_mm=POSITION["y_mm"], z_mm=z,
                             width_mm=3, depth_mm=8, height_mm=6, rotation_xyz_deg=[0, 0, 0],
                             scale_xyz_percent=[100, 100, 100])
                raw, = cura_cutter_stls([shape], (plate.width, plate.depth), shapes=(shape_name,))
                stl, _ = native_placed_stl(plate, raw, nonprinting=True)
                (scratch / "model_1.stl").write_bytes(stl)
                options.update(extra_models=(("model_1.stl", 0),),
                               mesh_settings={"model_1.stl": {"cutting_mesh": True, "anti_overhang_mesh": True}})
            run_staged_acceptance(
                runtime, scratch, machine_id=machine, layer_height=binding.settings["layer_height"],
                supports=automatic, _profile_binding=binding, _preserve_placement=True,
                _runtime_lease_fd=lease, **options,
            )
            preview = generated_preview((scratch / "output.gcode").read_text())
        assert preview["complete"] and not preview["sampled"] and preview["segment_count"] > 0
        center = (plate.width / 2 + POSITION["x_mm"], plate.depth / 2 + POSITION["y_mm"])
        return preview["segments"], center


def _support(paths):
    return Counter(tuple(row) for row in paths if row[5].startswith("SUPPORT"))


def _local_model(paths, center, dx, z, *, shape="box"):
    x, y = center[0] + dx, center[1]
    half_x, half_y = (0.6, 2.5) if shape == "cylinder" else (1, 3.5)
    box = (x - half_x, y - half_y, x + half_x, y + half_y)
    return sum(_inside_length(row, box) for row in paths
               if row[5] in {"WALL-OUTER", "WALL-INNER", "SKIN", "FILL"}
               and z - 2 <= row[4] <= z + 2)


def prove(store, machine, *, nozzle=None, shape="box"):
    uncut, center = _slice(store, machine, nozzle=nozzle)
    stem, _ = _slice(store, machine, cutter=(-7, 4), nozzle=nozzle, shape_name=shape)
    original_support = _support(uncut)
    assert original_support.total() > 100
    assert _support(stem) == original_support, "The disjoint cut changed the painted support paths."
    before = _local_model(uncut, center, -7, 4, shape=shape)
    after = _local_model(stem, center, -7, 4, shape=shape)
    # The coarser explicit profile has fewer layers/deposition in the same
    # cavity. Still require a meaningful positive control and zero output.
    assert before > (20 if nozzle else 75) and after < .01, (before, after)
    evidence = {"disjoint": {"model_mm_before": round(before, 2), "model_mm_after": round(after, 2),
                             "unchanged_support_segments": original_support.total()}}
    if shape == "box" and nozzle is None and machine == MACHINES[0]:
        edge, _ = _slice(store, machine, cutter=(4, 9))
        edge_support = _support(edge)
        before = _local_model(uncut, center, 4, 9)
        after = _local_model(edge, center, 4, 9)
        added = (edge_support - original_support).total()
        removed = (original_support - edge_support).total()
        assert before > 100 and after < .01, (before, after)
        assert added > 0 and removed > 0, (added, removed)
        evidence["overlap"] = {"model_mm_before": round(before, 2), "model_mm_after": round(after, 2),
                               "added_support_segments": added, "removed_support_segments": removed}

    for slot, mode in ((0, "enforcer"), (1, "blocker")):
        uncut_auto, _ = _slice(store, machine, automatic=True, slot=slot, nozzle=nozzle)
        cut_auto, _ = _slice(store, machine, automatic=True, slot=slot, cutter=(-7, 4), nozzle=nozzle, shape_name=shape)
        prior = _support(uncut_auto)
        assert bool(prior) == (slot == 0), (mode, prior.total())
        cut_support = _support(cut_auto)
        assert not prior - cut_support, f"The cut changed existing automatic support with paint mode {mode}."
        cavity_support = cut_support - prior
        assert cavity_support.total() > 100, "Expected native auto support in the newly carved stem."
        assert _local_model(uncut_auto, center, -7, 4, shape=shape) > (20 if nozzle else 75)
        assert _local_model(cut_auto, center, -7, 4, shape=shape) < .01
        x, y = center
        for row in cavity_support:
            x0, y0, x1, y1, z = row[:5]
            assert 1 <= z <= 7 and all(x - 9 <= px <= x - 5 and abs(py - y) <= 4.5
                                       for px, py in ((x0, y0), (x1, y1))), row
        evidence[f"automatic_{mode}"] = {"uncut_support_segments": prior.total(),
                                         "new_cavity_support_segments": cavity_support.total()}
    return evidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, required=True)
    parser.add_argument("--explicit-nozzles", action="store_true",
                        help="witness disjoint enforcers and blockers on two signed Ender-3 nozzles")
    parser.add_argument("--shape", choices=("box", "cylinder"), default="box")
    args = parser.parse_args()
    if args.store.name != "cura-versions":
        parser.error("The store must be the cura-versions directory")
    block_worker_outbound_connections()
    store = args.store.absolute()
    if args.explicit_nozzles:
        from scripts.check_cura_nozzle_variant import (
            MATERIAL, QUALITY, STOCK_VARIANT, STOCK_VARIANT_QUALITY, VARIANT, VARIANT_QUALITY,
        )
        results = {width: prove(store, MACHINES[0], nozzle=(QUALITY, MATERIAL, variant, tool_quality), shape=args.shape)
                   for width, variant, tool_quality in (("0.4", STOCK_VARIANT, STOCK_VARIANT_QUALITY),
                                                         ("0.6", VARIANT, VARIANT_QUALITY))}
    else:
        results = {machine: prove(store, machine, shape=args.shape) for machine in MACHINES}
    print(json.dumps(results, sort_keys=True))


if __name__ == "__main__":
    main()
