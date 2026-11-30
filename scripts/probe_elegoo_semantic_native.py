"""Official Elegoo semantic paint native CLI research using MakerVault's exporter.

The source-identical A/B comparison verifies native CLI motion effects only;
physical printer delivery or generalized mask compatibility is not implied.
"""
import argparse
import json
from pathlib import Path

from scripts.probe_elegoo_native import native_profiles
from scripts.build_snapmaker_semantic_fixture import make
from slicer_worker.snapmaker_semantic_probe import probe_semantic_effect


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--apprun", required=True, type=Path)
    p.add_argument("--profiles", required=True, type=Path)
    p.add_argument("--kind", choices=("support", "support-blocker", "seam", "seam-faces", "fuzzy"), required=True)
    args = p.parse_args()
    originals = native_profiles(args.profiles, "cc2")
    if str(originals["printer"].get("support_mms")) != "1":
        p.error("Expected original CC2 native machine profile")
    if args.kind == "seam-faces":
        from slicer_worker.snapmaker_semantic_probe import probe_native_seam_faces
        raw = {name: json.dumps(originals[name]).encode("utf-8")
               for name in ("printer", "filament", "process")}
        evidence = probe_native_seam_faces(
            args.apprun.resolve(strict=True), raw["printer"],
            raw["filament"], raw["process"],
            directions=("back", "left", "right"))
        print(json.dumps({
            "engine": "elegooslicer",
            "official_profile": "Elegoo Centauri Carbon 2 0.4 nozzle",
            "native_seam_face_research": evidence["native_seam_face_research"],
            "printer_submission_verified": False,
        }, sort_keys=True))
        return
    if args.kind == "support-blocker":
        from slicer_worker.snapmaker_semantic_probe import probe_native_support_blocker
        raw = {name: json.dumps(originals[name]).encode("utf-8")
               for name in ("printer", "filament", "process")}
        evidence = probe_native_support_blocker(
            args.apprun.resolve(strict=True), raw["printer"],
            raw["filament"], raw["process"])
        print(json.dumps({
            "engine": "elegooslicer",
            "official_profile": "Elegoo Centauri Carbon 2 0.4 nozzle",
            "native_support_blocker_effect": evidence["native_support_blocker_effect"],
            "reference": evidence["reference"],
            "blocked": evidence["blocked"],
            "printer_submission_verified": False,
        }, sort_keys=True))
        return
    model = make(args.kind, preserve_native_placement=True, full_facet=True)
    profile_blobs = {
        kind: json.dumps(originals[kind]).encode("utf-8")
        for kind in ("printer", "filament", "process")
    }
    proof = probe_semantic_effect(
        args.apprun.resolve(strict=True), model,
        profile_blobs["printer"], profile_blobs["filament"],
        profile_blobs["process"], args.kind,
        seam_random=args.kind == "seam")
    print(json.dumps({
        "engine": "elegooslicer",
        "official_profile": "Elegoo Centauri Carbon 2 0.4 nozzle",
        "semantic": args.kind,
        "native_motion_changed": proof["native_motion_changed"],
        "annotated_facets": proof["annotated_facets"],
        "localized_effect_verified": proof["localized_effect_verified"],
        "printer_submission_verified": False,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
