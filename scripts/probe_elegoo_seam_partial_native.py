"""Native Elegoo 1.5.3.5 source-local seam patches at only a HEIGHT BAND.

This A/B uses exactly the same original STL and printable geometry in both
cases; the source-fingerprinted V2 seam paint covers only Z=5..15mm of one
outside vertical model face (not the full 20mm height). The real unchanged
CC2 native CLI must localize seam starts in that painted band, without
claiming a false pass from other, unpainted layers or a G-code comment.
"""
import argparse
import copy
import json
from pathlib import Path
import tempfile

from core.slicer_plate_3mf import build_plate_3mf
from core.slicer_elegoo_seam_offset import elegoo_seam_tool_offset
from core.slicer_elegoo_seam_audit import audit_elegoo_seam
from core.slicer_snapmaker_seam_audit import audit_snapmaker_seam
from scripts.build_snapmaker_semantic_fixture import make
from scripts.probe_elegoo_native import native_profiles
from slicer_worker.orca_runner import run_orca
from slicer_worker.snapmaker_semantic_probe import remove_semantic_attribute
from slicer_worker.three_mf_validation import validate_worker_3mf


def clip_z(poly, boundary, *, above):
    if not poly:
        return []
    output = []
    for old, new in zip(poly[-1:]+poly[:-1], poly):
        da = old[2]-boundary if above else boundary-old[2]
        db = new[2]-boundary if above else boundary-new[2]
        before, after = da >= -1e-7, db >= -1e-7
        if before != after:
            t = da/(da-db)
            output.append([
                old[i] + t*(new[i]-old[i]) for i in range(3)])
        if after:
            output.append(list(new))
    clean = []
    for point in output:
        if not clean or max(abs(point[i]-clean[-1][i]) for i in range(3)) > 1e-7:
            clean.append(point)
    if len(clean) > 1 and max(abs(clean[0][i]-clean[-1][i]) for i in range(3)) <= 1e-7:
        clean.pop()
    return clean if len(clean) >= 3 else []


def native_partial_face_project(face, *, blocker=False, mixed=False):
    _unused, (item, raw) = make(
        "seam", preserve_native_placement=True,
        full_facet=True, seam_face=face, return_source=True)
    edited = copy.deepcopy(item)
    patches = []
    for patch in edited["seam_paint"]["regions"][0]["patches"]:
        polygon = clip_z(patch["polygon"], 5.0, above=True)
        polygon = clip_z(polygon, 15.0, above=False)
        if len(polygon) >= 3:
            patches.append({"face":patch["face"], "polygon":polygon})
    if not patches:
        raise ValueError("Height-local native seam source is empty.")
    edited["seam_paint"]["regions"][0]["patches"] = patches
    if blocker:
        edited["seam_paint"]["regions"][0]["slot"] = 1
    if mixed:
        opposite = {"front": "back", "back": "front", "left": "right", "right": "left"}[face]
        _, (other, other_mesh) = make("seam", preserve_native_placement=True,
                                      full_facet=True, seam_face=opposite, return_source=True)
        if other_mesh != raw:
            raise ValueError("Mixed seam source mesh mismatch.")
        edited["seam_paint"]["regions"].append(other["seam_paint"]["regions"][0])
    source = (edited, raw)
    project = build_plate_3mf(
        [source], bed_width=220, bed_depth=220,
        preserve_native_object_placement=True)
    validate_worker_3mf(project)
    baseline, _ = remove_semantic_attribute(project, "seam")
    return baseline, project, source


def run_native(apprun, project, presets):
    with tempfile.TemporaryDirectory(prefix="elegoo-seam-height-band-") as temp:
        folder = Path(temp)
        (folder/"input.3mf").write_bytes(project)
        for kind in ("printer", "filament", "process"):
            profile = dict(presets[kind])
            if kind == "process":
                profile["seam_position"] = "random"
            (folder/(kind+".json")).write_text(
                json.dumps(profile, separators=(",",":")), encoding="utf-8")
        result = run_orca(apprun, folder, timeout_seconds=180)
        return Path(result["gcode_path"]).read_bytes()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apprun",type=Path,required=True)
    parser.add_argument("--profiles",type=Path,required=True)
    parser.add_argument("--mode", choices=("enforcer", "blocker", "mixed"), default="enforcer")
    args=parser.parse_args()
    official=native_profiles(args.profiles,"cc2")
    offset=elegoo_seam_tool_offset(official["printer"])
    apprun=args.apprun.resolve(strict=True)
    results={}
    for face in ("front","back","left","right"):
        try:
            original, painted, source = native_partial_face_project(
                face, blocker=args.mode != "enforcer", mixed=args.mode == "mixed")
            before = run_native(apprun, original, official)
            after = run_native(apprun, painted, official)
            reference = audit_snapmaker_seam(
                before, source, bed_width=220, bed_depth=220,
                nozzle_xy_offset=offset, first_extrusion_start=True,
                force_region_audit=True, research_diagnostics=True)
            outcome = audit_snapmaker_seam(
                after, source, bed_width=220, bed_depth=220,
                nozzle_xy_offset=offset, first_extrusion_start=True,
                force_region_audit=True, research_diagnostics=True)
            delta = outcome["enforcer_matches"] - reference["enforcer_matches"]
            suppression = reference["blocker_matches"] - outcome["blocker_matches"]
            passed = outcome["native_seam_qualified"]
            if args.mode != "blocker":
                passed = passed and outcome["enforcer_layers"] >= 25 and delta >= 8
            if args.mode != "enforcer":
                passed = passed and outcome["blocker_layers"] >= 25 and suppression >= 5
            results[face] = {
                "source_local_reference": reference,
                "source_local_painted": outcome,
                "real_matching_layer_increase": delta,
                "real_blocked_layer_decrease": suppression,
                "native_partial_seam_verified": passed}
        except Exception as exc:
            results[face] = {
                "native_partial_seam_verified":False,
                "error_type":type(exc).__name__,
                "error":str(exc)[:180]}
    print(json.dumps({
        "engine":"elegooslicer","official_version":"1.5.3.5",
        "mode": args.mode, "native_seam_partial_height_5_to_15mm":results,
        "printer_submission_verified":False},sort_keys=True),flush=True)
    if len(results) != 4 or not all(row.get("native_partial_seam_verified") for row in results.values()):
        raise ValueError(
            "Native Elegoo partial-height seam annotation has no verified "
            "source-local effect; leave arbitrary surface masks disabled.")


if __name__=="__main__":
    main()
