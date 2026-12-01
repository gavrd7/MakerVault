"""Isolated official Elegoo 1.5.3.5 native seam strategy comparisons.

Never modify the upstream AppRun. Use existing source-fingerprinted MakerVault
V2 facet patches, the original CC2 machine/presets and the standard 3MF
exporter. Compare independently enforced, explicitly blocked or combined
physical surfaces; all conclusions require actual deposited seam positions.
"""
import argparse
import json
from pathlib import Path
import tempfile

from scripts.build_snapmaker_semantic_fixture import make
from scripts.probe_elegoo_native import native_profiles
from core.slicer_plate_3mf import build_plate_3mf
from core.slicer_snapmaker_seam_audit import audit_snapmaker_seam
from core.slicer_material_gcode_audit import MaterialGcodeAuditError
from slicer_worker.orca_runner import run_orca
from slicer_worker.snapmaker_semantic_probe import _native_cube_seam_starts


def painted_source(enforcer, blockers):
    base, (item, mesh) = make(
        "seam", preserve_native_placement=True, full_facet=True,
        seam_face=enforcer, return_source=True)
    _ = base
    region = dict(item["seam_paint"]["regions"][0])
    painted = [region]
    for face in blockers:
        _, (blocking_item, _mesh) = make(
            "seam", preserve_native_placement=True, full_facet=True,
            seam_face=face, return_source=True)
        blocking = dict(blocking_item["seam_paint"]["regions"][0])
        painted.append({**blocking, "slot": 1})
    source = ({**item, "seam_paint": {
        **item["seam_paint"], "regions": painted}}, mesh)
    return build_plate_3mf(
        [source], bed_width=220, bed_depth=220,
        preserve_native_object_placement=True), source


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apprun", type=Path, required=True)
    parser.add_argument("--profiles", type=Path, required=True)
    args = parser.parse_args()
    profiles = native_profiles(args.profiles, "cc2")
    if str(profiles["printer"].get("support_mms")) != "1":
        raise ValueError("Expected official CC2 native machine profile.")
    # A symmetric cube highlights how native seam placement responds to
    # enforcing one face while excluding otherwise dominant corner choices.
    trials = (
        ("left", (), "random"),
        ("left", ("right",), "random"),
        ("left", ("right", "back"), "random"),
        ("left", ("right", "back", "front"), "random"),
        ("left", ("right",), "aligned"),
        ("left", ("right", "back", "front"), "aligned"),
        ("back", (), "random"),
        ("back", ("right",), "random"),
        ("back", ("right", "front"), "random"),
    )
    results = {}
    for target, excluded, algorithm in trials:
        name = target + ("+block-" + "-".join(excluded) if excluded else "") + ":" + algorithm
        try:
            data, source = painted_source(target, excluded)
            process = {**profiles["process"], "seam_position": algorithm}
            with tempfile.TemporaryDirectory(prefix="elegoo-native-seam-variants-") as temp:
                folder = Path(temp)
                (folder/"input.3mf").write_bytes(data)
                for kind in ("printer", "filament", "process"):
                    native = process if kind == "process" else profiles[kind]
                    (folder/(kind+".json")).write_text(
                        json.dumps(native, separators=(",", ":")), encoding="utf-8")
                output = run_orca(args.apprun.resolve(strict=True), folder, timeout_seconds=180)
                gcode = Path(output["gcode_path"]).read_bytes()
                nearest = _native_cube_seam_starts(gcode)
                if not excluded:
                    precise = audit_snapmaker_seam(
                        gcode, source, bed_width=220, bed_depth=220,
                        first_extrusion_start=True, research_diagnostics=True)
                    passed = precise["native_seam_qualified"]
                else:
                    try:
                        precise = audit_snapmaker_seam(
                            gcode, source, bed_width=220, bed_depth=220,
                            first_extrusion_start=True)
                        passed = True
                    except (ValueError, MaterialGcodeAuditError) as exc:
                        precise = {"error_type": type(exc).__name__, "passed": False}
                        passed = False
                results[name] = {
                    "passed": passed, "nearest_first_89": nearest,
                    "audit": precise,
                    "enforced_face": target, "blocked_faces": excluded}
        except Exception as exc:
            results[name] = {"passed": False,
                             "experiment_error_type": type(exc).__name__}
    print(json.dumps({
        "official_version": "1.5.3.5", "engine": "elegooslicer",
        "native_enforcer_blocker_seam_strategies": results,
        "printer_submission_verified": False}, sort_keys=True), flush=True)
    if not any(row.get("passed") for name, row in results.items()
               if name.startswith("left")):
        raise ValueError(
            "Official Elegoo left-face seam is not qualified by native "
            "enforcer/blocker combinations; see source-local A/B results.")


if __name__ == "__main__":
    main()
