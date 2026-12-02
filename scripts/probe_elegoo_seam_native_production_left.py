"""Mandatory native proof: unchanged Elegoo 1.5.3.5 left-face seam works.

Native CC2 G-code stores carriage, not nozzle, coordinates. The official
machine's extruder_offset 0x1.5 must be applied to the strict G-code audit.
The original STL, original face-painted 3MF, and official AppRun are NEVER
modified and no synthetic face patches or native slicer rebuild are used.
"""
import argparse
import json
from pathlib import Path
import tempfile

from core.slicer_elegoo_seam_offset import elegoo_seam_tool_offset
from core.slicer_plate_3mf import build_plate_3mf
from core.slicer_snapmaker_seam_audit import audit_snapmaker_seam
from scripts.build_snapmaker_semantic_fixture import make
from scripts.probe_elegoo_native import native_profiles
from slicer_worker.orca_runner import run_orca
from slicer_worker.three_mf_validation import validate_worker_3mf


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apprun", type=Path, required=True)
    parser.add_argument("--profiles", type=Path, required=True)
    args = parser.parse_args()
    profiles = native_profiles(args.profiles, "cc2")
    if str(profiles["printer"].get("support_mms")) != "1":
        raise ValueError("Official CC2 machine selection differs from production.")
    offset = elegoo_seam_tool_offset(profiles["printer"])
    _unused, source = make(
        "seam", preserve_native_placement=True,
        full_facet=True, seam_face="left", return_source=True)
    project = build_plate_3mf(
        [source], bed_width=220, bed_depth=220,
        preserve_native_object_placement=True)
    validate_worker_3mf(project)
    with tempfile.TemporaryDirectory(prefix="elegoo-unmodified-native-left-") as temp:
        folder = Path(temp)
        (folder / "input.3mf").write_bytes(project)
        for kind in ("printer", "process", "filament"):
            preset = dict(profiles[kind])
            if kind == "process":
                preset["seam_position"] = "random"
            (folder / (kind + ".json")).write_text(
                json.dumps(preset, separators=(",", ":")), encoding="utf-8")
        native = run_orca(
            args.apprun.resolve(strict=True), folder, timeout_seconds=180)
        gcode = Path(native["gcode_path"]).read_bytes()
    proof = audit_snapmaker_seam(
        gcode, source, bed_width=220, bed_depth=220,
        first_extrusion_start=True, nozzle_xy_offset=offset)
    if (proof["sampled_layers"] < 80 or
            proof["left_external_wall_starts"] < 80):
        raise ValueError("Unchanged native CC2 failed original left-face seam deposition.")
    print(json.dumps({
        "engine": "elegooslicer", "official_version": "1.5.3.5",
        "native_original_left_face_verified": True,
        "unmodified_source_native_gcode": proof,
        "printer_submission_verified": False,
    }, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
