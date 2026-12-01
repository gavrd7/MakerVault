"""Qualify four original seam-painted faces on official third-party profiles."""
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

PRINTERS = {
    "k1": ("Creality K1 (0.4 nozzle)", 220, 220),
    "k2": ("Creality K2 0.4 nozzle", 260, 260),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apprun", type=Path, required=True)
    parser.add_argument("--profiles", type=Path, required=True)
    parser.add_argument("--printer", choices=tuple(PRINTERS), required=True)
    args = parser.parse_args()
    name, width, depth = PRINTERS[args.printer]
    profiles = native_profiles(args.profiles, name, "Creality")
    area = {tuple(map(float, point.split("x")))
            for point in profiles["printer"]["printable_area"]}
    if area != {(0, 0), (width, 0), (width, depth), (0, depth)}:
        raise ValueError("Official native bed differs from acceptance fixture.")
    offset = elegoo_seam_tool_offset(profiles["printer"])
    runtime = args.apprun.resolve(strict=True)
    failures = []
    for face in ("front", "back", "left", "right"):
        _, source = make("seam", preserve_native_placement=True,
                         full_facet=True, seam_face=face, return_source=True)
        project = build_plate_3mf(
            [source], bed_width=width, bed_depth=depth,
            preserve_native_object_placement=True)
        validate_worker_3mf(project)
        try:
            with tempfile.TemporaryDirectory(prefix="elegoo-cross-vendor-seam-") as temp:
                folder = Path(temp)
                (folder / "input.3mf").write_bytes(project)
                for kind in ("printer", "process", "filament"):
                    preset = dict(profiles[kind])
                    if kind == "process":
                        preset["seam_position"] = "random"
                    (folder / (kind + ".json")).write_text(
                        json.dumps(preset, separators=(",", ":")), encoding="utf-8")
                native = run_orca(runtime, folder, timeout_seconds=90)
                gcode = Path(native["gcode_path"]).read_bytes()
            proof = audit_snapmaker_seam(
                gcode, source, bed_width=width, bed_depth=depth,
                first_extrusion_start=True, nozzle_xy_offset=offset,
                research_diagnostics=True)
            print(json.dumps({"printer": name, "face": face, "proof": proof},
                             sort_keys=True), flush=True)
            if not proof["native_seam_qualified"]:
                failures.append(face)
        except Exception as exc:
            print(json.dumps({"printer": name, "face": face,
                              "error": type(exc).__name__}), flush=True)
            failures.append(face)
    if failures:
        raise ValueError("Native seam qualification failed: " + ", ".join(failures))


if __name__ == "__main__":
    main()
