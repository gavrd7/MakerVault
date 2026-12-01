"""Unchanged official Elegoo CC2 native A/B for real seam BLOCKER painting.

Use original source-identical 3MF with and without paint_seam=8 and native
random/aligned seam modes. Measure FIRST POSITIVE-E external-wall starts in
the correct nozzle/model coordinate frame from the verified CC2 machine
extruder_offset. A G-code change or label alone never proves blocker effect.
No upstream code or emitted toolpaths are modified.
"""
import argparse
import json
from pathlib import Path
import tempfile

from core.slicer_elegoo_seam_offset import elegoo_seam_tool_offset
from core.slicer_snapmaker_seam_audit import audit_snapmaker_seam
from scripts.build_snapmaker_semantic_fixture import make
from scripts.probe_elegoo_native import native_profiles
from slicer_worker.orca_runner import run_orca
from slicer_worker.snapmaker_semantic_probe import remove_semantic_attribute


def run_project(apprun, project, original, native, offset, mode):
    with tempfile.TemporaryDirectory(prefix="elegoo-seam-blocker-native-") as temp:
        folder = Path(temp)
        (folder / "input.3mf").write_bytes(project)
        for kind in ("printer", "filament", "process"):
            profile = dict(native[kind])
            if kind == "process":
                profile["seam_position"] = mode
            (folder/(kind+".json")).write_text(
                json.dumps(profile, separators=(",", ":")), encoding="utf-8")
        output = run_orca(apprun, folder, timeout_seconds=180)
        raw = Path(output["gcode_path"]).read_bytes()
    return audit_snapmaker_seam(
        raw, original, bed_width=220, bed_depth=220,
        first_extrusion_start=True, nozzle_xy_offset=offset,
        research_diagnostics=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apprun", type=Path, required=True)
    parser.add_argument("--profiles", type=Path, required=True)
    args = parser.parse_args()
    profiles = native_profiles(args.profiles, "cc2")
    offset = elegoo_seam_tool_offset(profiles["printer"])
    apprun = args.apprun.resolve(strict=True)
    evidence = {}
    for mode in ("random", "aligned"):
        for face in ("front", "back", "left", "right"):
            model, source = make(
                "seam", preserve_native_placement=True,
                full_facet=True, seam_face=face, seam_blocker=True,
                return_source=True)
            baseline, _ = remove_semantic_attribute(model, "seam")
            try:
                before = run_project(apprun, baseline, source, profiles, offset, mode)
                after = run_project(apprun, model, source, profiles, offset, mode)
                key = f"{face}:{mode}"
                begin = before[f"{face}_external_wall_starts"]
                end = after[f"{face}_external_wall_starts"]
                real_delta = begin - end
                evidence[key] = {
                    "baseline": before, "painted": after,
                    "suppressed_external_wall_starts": real_delta,
                    "source_local_blocker_passed": (
                        after["native_seam_qualified"] and real_delta >= 8
                        and begin >= 10)}
            except Exception as exc:
                evidence[f"{face}:{mode}"] = {
                    "source_local_blocker_passed": False,
                    "error_type": type(exc).__name__,
                    "error": str(exc)[:170]}
    print(json.dumps({
        "engine": "elegooslicer", "official_version": "1.5.3.5",
        "seam_blocker_native_source_local_AB": evidence,
        "printer_submission_verified": False}, sort_keys=True), flush=True)
    if not all(evidence[f"{face}:random"].get("source_local_blocker_passed")
               for face in ("front", "back", "left", "right")):
        raise ValueError(
            "Official CC2 random-mode seam blocker must suppress first "
            "positive-E outer-wall starts on EVERY face, not merely slice.")


if __name__ == "__main__":
    main()
