"""Witness Cura 5.14 Z schedules on two disjoint footprints using its signed engine.

This regression documents a native limitation, not a Workbench feature gate:
Cura emits one mesh-group schedule for simultaneous prints. Its separate
global adaptive option responds to geometry, not user-requested object bands.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.core.slicer_preview import generated_preview
from slicer_worker import combined_service, cura_runner
from slicer_worker.cura_acceptance import run_staged_acceptance
from slicer_worker.cura_placed_plate import signed_cura_plate
from slicer_worker.cura_profile_binding import bind_signed_cura_profiles
from slicer_worker.cura_version_store import read_qualified_cura_version

VERSION = "5.14.0"
MACHINE = "creality_ender3"
QUALITY = "quality/creality/base/base_global_super.inst.cfg"
MATERIAL = "materials/eryone_pla.xml.fdm_material"
RELEASE_SHA256 = "988a2a67cce7ee7b9b9a843aad65ec4754d2ceb0a72e70eeaf884b995b75990f"
CENTERS = ((-32, -17), (33, 19))


def _roof_fixture(cx, cy, *, taper):
    """Closed, equal-height solids; only one has shallow slopes above Z=6."""
    points = [(cx + sx * r, cy + sy * r, z)
              for z, r in ((0, 11), (6, 11), (12, 5 if taper else 11))
              for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    faces = [(0, 2, 1), (0, 3, 2), (8, 9, 10), (8, 10, 11)]
    for row in (0, 4):
        for j in range(4):
            first, nxt = row + j, row + (j + 1) % 4
            faces.extend(((first, nxt, nxt + 4), (first, nxt + 4, first + 4)))
    result = bytearray(80) + struct.pack("<I", len(faces))
    for face in faces:
        result.extend(struct.pack("<12fH", 0, 0, 0, *(axis for i in face for axis in points[i]), 0))
    return result


def _wall_heights(gcode, plate):
    view = generated_preview(gcode)
    assert view["complete"] and not view["sampled"]
    result = []
    for cx, cy in CENTERS:
        if not plate.centre_origin:
            cx, cy = cx + plate.width / 2, cy + plate.depth / 2
        def in_bounds(x, y):
            return abs(x - cx) <= 11.2 and abs(y - cy) <= 11.2
        heights = sorted({round(row[4], 4) for row in view["segments"]
                          if row[5] == "WALL-OUTER" and 0.7 <= row[4] <= 10.5
                          and in_bounds(*row[:2]) and in_bounds(*row[2:4])})
        assert len(heights) > 25, "A footprint lacks real deposited outer walls."
        result.append(heights)
    return result


def _probe(runtime, plate, binding, *, taper, adaptive=False, conflicting_mesh_settings=False):
    with TemporaryDirectory(prefix="mv-cura-layer-schedule-") as directory:
        work = Path(directory)
        (work / "input.stl").write_bytes(_roof_fixture(*CENTERS[0], taper=False))
        (work / "model_1.stl").write_bytes(_roof_fixture(*CENTERS[1], taper=taper))
        command_builder = cura_runner.cura_offline_command

        def probe_command(*args, **kwargs):
            argv = command_builder(*args, **kwargs)
            if conflicting_mesh_settings:
                # Both arguments are deliberately in opposite *mesh* scopes.
                # This is an operator probe, not a public override exception.
                end = len(argv) - 2
                assert argv[end:] == ["-o", str(work / "output.gcode")]
                argv[end:end] = ["-s", "layer_height=0.28", "-s", "adaptive_layer_height_enabled=true"]
                first_end = argv.index(str(work / "model_1.stl")) - 2
                assert argv[first_end:first_end + 2] == ["-e0", "-l"]
                argv[first_end:first_end] = ["-s", "layer_height=0.12", "-s", "layer_height_0=0.16"]
            return argv

        with patch.object(cura_runner, "cura_offline_command", probe_command):
            result = run_staged_acceptance(
                runtime, work, machine_id=MACHINE, layer_height=0.2, adaptive_layers=adaptive,
                adaptive_variation=0.08 if adaptive else None, supports=False,
                extra_models=(("model_1.stl", 0),), adhesion="none", _profile_binding=binding,
                _preserve_placement=True, timeout_seconds=45,
            )
        assert result["candidate_only"] and result["status"] == "completed" and result["version"] == VERSION
        return _wall_heights((work / "output.gcode").read_text(), plate)


def _increments(heights, band=(0.7, 10.5)):
    return Counter(round(second - first, 3) for first, second in zip(heights, heights[1:])
                   if band[0] <= first < second <= band[1])


def check(store):
    runtime, qualification = read_qualified_cura_version(store, VERSION)
    receipt = qualification["source_receipt_sha256"]
    sealed = (runtime / "source-receipt.json").read_bytes()
    assert hashlib.sha256(sealed).hexdigest() == receipt
    assert json.loads(sealed)["appimage_sha256"] == RELEASE_SHA256
    plate = signed_cura_plate(runtime, VERSION, MACHINE, receipt=receipt)
    assert plate.tools == 1
    binding = bind_signed_cura_profiles(runtime, VERSION, MACHINE, 1, quality_path=QUALITY,
                                       material_paths={0: MATERIAL})
    fixed = _probe(runtime, plate, binding, taper=True)
    per_mesh = _probe(runtime, plate, binding, taper=True, conflicting_mesh_settings=True)
    adaptive = _probe(runtime, plate, binding, taper=True, adaptive=True)
    adaptive_boxes = _probe(runtime, plate, binding, taper=False, adaptive=True)
    assert fixed[0] == fixed[1] == per_mesh[0] == per_mesh[1], "Mesh-local heights changed the group Z schedule."
    assert set(_increments(fixed[0])) == {0.2}
    assert adaptive[0] == adaptive[1], "Two footprints did not share adaptive Z coordinates."
    assert adaptive_boxes[0] == adaptive_boxes[1], "Two boxes did not share adaptive Z coordinates."
    assert adaptive[0] != adaptive_boxes[0] and adaptive[0] != fixed[0], "Taper did not modify the shared adaptive schedule."
    slope = _increments(adaptive[0], (7, 10.5))
    straight = _increments(adaptive[0], (1, 5.5))
    assert slope and straight and min(slope) < max(straight), "Adaptive schedule does not thin on the taper."
    assert read_qualified_cura_version(store, VERSION) == (runtime, qualification)
    return dict(
        signed_release=VERSION, machine=MACHINE,
        fixed_on_each_footprint=_increments(fixed[0]),
        mesh_override_on_each_footprint=_increments(per_mesh[0]),
        adaptive_both_shapes_shared_increments=_increments(adaptive[0]),
        adaptive_two_boxes_shared_increments=_increments(adaptive_boxes[0]),
        slope_band_increments_on_both_footprints=slope,
        straight_band_increments_on_both_footprints=straight,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, required=True)
    args = parser.parse_args()
    combined_service.block_worker_outbound_connections()
    print(json.dumps(check(args.store), sort_keys=True))
