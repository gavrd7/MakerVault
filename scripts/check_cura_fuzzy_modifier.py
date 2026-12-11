"""Contrast actual Cura 5.14 fuzzy skin with selective-paint substitutes.

This signed-engine operator fixture is not a Workbench feature route. It
checks a whole-model positive control, an infill mesh, and a cutting mesh
clipping the same surface patch of a printable model.
"""
import argparse
import hashlib
import json
from pathlib import Path
import statistics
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
RELEASE_SHA256 = "988a2a67cce7ee7b9b9a843aad65ec4754d2ceb0a72e70eeaf884b995b75990f"
MAIN = (-25, -12)
CONTROL = (33, 18)
Z_WITNESS = (4.2, 7.8)


def _box(cx, cy, x_radius, y_radius, bottom, top):
    points = [(cx + sx * x_radius, cy + sy * y_radius, z)
              for z in (bottom, top) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    faces = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7)]
    for j in range(4):
        k = (j + 1) % 4
        faces.extend(((j, k, k + 4), (j, k + 4, j + 4)))
    data = bytearray(80) + struct.pack("<I", len(faces))
    for face in faces:
        data.extend(struct.pack("<12fH", 0, 0, 0, *(axis for i in face for axis in points[i]), 0))
    return data


def _slice(runtime, binding, *, role):
    with TemporaryDirectory(prefix="mv-cura-fuzzy-") as directory:
        work = Path(directory)
        (work / "input.stl").write_bytes(_box(*MAIN, 17, 15, 0, 12))
        (work / "model_1.stl").write_bytes(_box(*CONTROL, 9, 9, 0, 12))
        added = [("model_1.stl", 0)]
        flags = {}
        if role in {"infill_mesh", "infill_mesh_pure", "cutting_mesh"}:
            (work / "model_2.stl").write_bytes(_box(MAIN[0] + 17, MAIN[1], 6, 7, 2, 10))
            added.append(("model_2.stl", 0))
            flags["model_2.stl"] = {role.removesuffix("_pure"): True}
        base_command = cura_runner.cura_offline_command

        def fixture_command(*args, **kwargs):
            argv = base_command(*args, **kwargs)
            if role != "baseline":
                end = (argv.index(str(work / "model_1.stl")) - 2 if role == "whole_mesh" else len(argv) - 2)
                assert argv[end] in {"-e0", "-o"}
                # Fuzzy strength and setback are fixed operator probes.
                # Production input never enters this raw argument branch.
                argv[end:end] = [
                    "-s", "magic_fuzzy_skin_enabled=true", "-s", "magic_fuzzy_skin_outside_only=true",
                    "-s", "magic_fuzzy_skin_thickness=0.3", "-s", "magic_fuzzy_skin_point_dist=0.5",
                ]
                if role == "infill_mesh_pure":
                    argv[end:end] = ["-s", "wall_line_count=0", "-s", "top_layers=0", "-s", "bottom_layers=0"]
            return argv

        with patch.object(cura_runner, "cura_offline_command", fixture_command):
            result = run_staged_acceptance(
                runtime, work, machine_id=MACHINE, layer_height=0.2, supports=False,
                adhesion="none", extra_models=tuple(added), mesh_settings=flags,
                _preserve_placement=True, _profile_binding=binding, timeout_seconds=45,
            )
        assert result["candidate_only"] and result["version"] == VERSION and result["status"] == "completed"
        preview = generated_preview((work / "output.gcode").read_text())
        assert preview["complete"] and not preview["sampled"] and preview["segment_count"]
        return [row for row in preview["segments"] if row[5] == "WALL-OUTER"
                and Z_WITNESS[0] <= row[4] <= Z_WITNESS[1]]


def _crossings(rows, y, x0, spread=1.0):
    """Interpolate x at fixed y; qualify an entire wall, not its endpoints."""
    xs = []
    for a, b, c, d, *_ in rows:
        if not min(b, d) <= y < max(b, d):
            continue
        x = a + (c - a) * (y - b) / (d - b)
        if abs(x - x0) <= spread:
            xs.append(x)
    return xs


def _metric(rows, x, cy, offsets):
    return [p for dy in offsets for p in _crossings(rows, cy + dy, x)]


def check(store):
    runtime, qualification = read_qualified_cura_version(store, VERSION)
    receipt = qualification["source_receipt_sha256"]
    sealed = (runtime / "source-receipt.json").read_bytes()
    assert hashlib.sha256(sealed).hexdigest() == receipt
    assert json.loads(sealed)["appimage_sha256"] == RELEASE_SHA256
    plate = signed_cura_plate(runtime, VERSION, MACHINE, receipt=receipt)
    assert plate.tools == 1 and not plate.centre_origin
    binding = bind_signed_cura_profiles(runtime, VERSION, MACHINE, 1,
                                       quality_path="quality/creality/base/base_global_super.inst.cfg",
                                       material_paths={0: "materials/eryone_pla.xml.fdm_material"})
    cases = {role: _slice(runtime, binding, role=role)
             for role in ("baseline", "whole_mesh", "infill_mesh", "infill_mesh_pure", "cutting_mesh")}
    xy = (MAIN[0] + plate.width / 2, MAIN[1] + plate.depth / 2)
    control = (CONTROL[0] + plate.width / 2, CONTROL[1] + plate.depth / 2)
    witnesses = {
        "target_wall": (xy[0] + 17, xy[1], (-5, -2, 0, 2, 5)),
        "same_unpainted_wall": (xy[0] + 17, xy[1], (-12, -10, 10, 12)),
        "opposite_wall": (xy[0] - 17, xy[1], (-5, -2, 0, 2, 5)),
        "neighbor_wall": (control[0] + 9, control[1], (-5, -2, 0, 2, 5)),
    }
    smooth = {name: _metric(cases["baseline"], *args) for name, args in witnesses.items()}
    assert all(len(values) > 50 and max(values) - min(values) < 0.02 for values in smooth.values())
    expected = {name: statistics.median(values) for name, values in smooth.items()}
    result = {}
    for role, rows in cases.items():
        evidence = {}
        for name, args in witnesses.items():
            values = _metric(rows, *args)
            assert len(values) >= len(smooth[name]) * 0.7, (role, name, len(values), len(smooth[name]))
            rough = sum(0.07 < abs(v - expected[name]) <= 0.35 for v in values)
            straight = sum(abs(v - expected[name]) < 0.02 for v in values)
            evidence[name] = {"rough": rough, "straight": straight}
        # A closed cut/replacement adds an internal wall where the original
        # solid had none. Looking only at the external mask would miss this.
        evidence["new_internal_partition"] = len(_crossings(rows, xy[1], xy[0] + 11, spread=1.0))
        result[role] = evidence
    assert all(result["baseline"][wall]["rough"] == 0 for wall in witnesses)
    assert all(result["whole_mesh"][wall]["rough"] > 25
               for wall in ("target_wall", "opposite_wall", "same_unpainted_wall"))
    assert result["whole_mesh"]["neighbor_wall"] == result["baseline"]["neighbor_wall"]
    assert result["infill_mesh"]["target_wall"]["straight"] == result["baseline"]["target_wall"]["straight"]
    assert result["infill_mesh"]["new_internal_partition"] > 10
    for wall in witnesses:
        assert result["infill_mesh_pure"][wall] == result["baseline"][wall]
    assert result["infill_mesh_pure"]["new_internal_partition"] == 0
    assert result["cutting_mesh"]["target_wall"]["rough"] > 25
    assert result["baseline"]["new_internal_partition"] == 0
    assert result["cutting_mesh"]["new_internal_partition"] > 20
    assert result["cutting_mesh"]["opposite_wall"] == result["baseline"]["opposite_wall"]
    assert read_qualified_cura_version(store, VERSION) == (runtime, qualification)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, required=True)
    args = parser.parse_args()
    combined_service.block_worker_outbound_connections()
    print(json.dumps(check(args.store), sort_keys=True))
