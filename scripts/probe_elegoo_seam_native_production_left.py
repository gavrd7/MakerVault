"""Mandatory real-binary qualification of the production Elegoo left seam adapter.

Runs the unchanged SHA-checked v1.5.3.5 CC2 AppRun with the real import
profiles, identical original owned STL and original V2 painted left face.
The only change to native 3MF is made by the actual PRODUCTION adapter.
Compare the original, unadapted native run and adapted run, then require
strict positive-E first-wall starts on the ORIGINAL painted left face.
"""
import argparse
import json
from pathlib import Path
import tempfile

from core.slicer_elegoo_seam_corner import augment_elegoo_left_seam_for_native
from core.slicer_elegoo_seam_offset import elegoo_seam_tool_offset
from core.slicer_material_gcode_audit import MaterialGcodeAuditError
from core.slicer_plate_3mf import build_plate_3mf
from core.slicer_snapmaker_seam_audit import audit_snapmaker_seam
from scripts.build_snapmaker_semantic_fixture import make
from scripts.probe_elegoo_native import native_profiles
from slicer_worker.orca_runner import run_orca
from slicer_worker.three_mf_validation import validate_worker_3mf


def run_native(binary, original, working_sources, profiles):
    project = build_plate_3mf(
        working_sources, bed_width=220, bed_depth=220,
        preserve_native_object_placement=True)
    validate_worker_3mf(project)
    with tempfile.TemporaryDirectory(prefix="elegoo-native-left-production-") as temp:
        workdir = Path(temp)
        (workdir/"input.3mf").write_bytes(project)
        for kind in ("printer", "process", "filament"):
            native = dict(profiles[kind])
            if kind == "process":
                native["seam_position"] = "random"
            (workdir/(kind+".json")).write_text(
                json.dumps(native, separators=(",", ":")), encoding="utf-8")
        result = run_orca(binary, workdir, timeout_seconds=180)
        raw = Path(result["gcode_path"]).read_bytes()
        if not raw:
            raise ValueError("Official native left seam yielded empty G-code.")
    return raw


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apprun", type=Path, required=True)
    parser.add_argument("--profiles", type=Path, required=True)
    args = parser.parse_args()
    native = native_profiles(args.profiles, "cc2")
    if str(native["printer"].get("support_mms")) != "1":
        raise ValueError("Official CC2 machine selection differs from production.")
    offset = elegoo_seam_tool_offset(native["printer"])
    _archive, original = make(
        "seam", preserve_native_placement=True,
        full_facet=True, seam_face="left", return_source=True)
    # The adapt call must not alter any user persisted painting or source.
    saved_item = json.dumps(original[0], sort_keys=True)
    adapted = augment_elegoo_left_seam_for_native(original)
    if json.dumps(original[0], sort_keys=True) != saved_item:
        raise ValueError("Left seam native mapping mutated the user source.")
    binary = args.apprun.resolve(strict=True)
    baseline = run_native(binary, original, [original], native)
    baseline_proof = audit_snapmaker_seam(
        baseline, original, bed_width=220, bed_depth=220,
        first_extrusion_start=True, nozzle_xy_offset=offset,
        research_diagnostics=True)
    if baseline_proof["native_seam_qualified"]:
        raise ValueError("Native baseline unexpectedly passed; requalify masking hypothesis.")
    output = run_native(binary, original, [adapted], native)
    proof = audit_snapmaker_seam(
        output, original, bed_width=220, bed_depth=220,
        first_extrusion_start=True, nozzle_xy_offset=offset)
    # The original selected face, not the synthetic corner paint,
    # must have >=80% true first moving positive-E perimeter starts.
    if proof["left_external_wall_starts"] < 80 or proof["sampled_layers"] < 80:
        raise ValueError("Official source-local native left seam did not qualify.")
    print(json.dumps({
        "engine": "elegooslicer", "official_version": "1.5.3.5",
        "native_production_left_corner_adapter": True,
        "original_unadapted": {
            "passes_original_left_face": False,
            "left_external_wall_starts": baseline_proof["left_external_wall_starts"],
            "sampled_layers": baseline_proof["sampled_layers"]},
        "adapted_official_gcode_verified_on_original_face": proof,
        "printer_submission_verified": False,
    }, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
