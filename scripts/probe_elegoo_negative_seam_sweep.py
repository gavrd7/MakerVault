"""Official native 1.5.3.5 research: seam mask + interior negative cut.

Compare exact unchanged upstream seam strategies and truly cut interior
volumes, without moving, regenerating or extending the user's paint mask.
This is not production permission.  Per-case true seam-start and native
regional negative G-code audits must both pass to be considered viable.
"""
import argparse
import json
import uuid
from pathlib import Path

from core.slicer_elegoo_seam_audit import audit_elegoo_seam
from core.slicer_elegoo_seam_offset import elegoo_seam_tool_offset
from scripts.build_snapmaker_semantic_fixture import make
from scripts.probe_elegoo_native import native_profiles
from scripts.probe_elegoo_seam_modifier import BED, native_output
from slicer_worker.modifier_gcode_audit import audit_modifier_positive_e


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apprun", type=Path, required=True)
    parser.add_argument("--profiles", type=Path, required=True)
    args = parser.parse_args()
    binary = args.apprun.resolve(strict=True)
    profiles = native_profiles(args.profiles, "cc2")
    offset = elegoo_seam_tool_offset(profiles["printer"])
    _, (item, mesh) = make("seam", preserve_native_placement=True,
                          full_facet=True, seam_face="back", return_source=True)
    trials = [
        ("original-16-random", 16, 14, "random"),
        ("original-16-aligned", 16, 14, "aligned"),
        ("interior-8-random", 8, 14, "random"),
        ("interior-8-aligned", 8, 14, "aligned"),
        ("interior-16-low-random", 16, 4, "random"),
    ]
    evidence = {}
    for name, side, z, preference in trials:
        volume = {
            "id": str(uuid.uuid5(uuid.NAMESPACE_DNS, name)),
            "shape": "box", "width_mm": side, "depth_mm": side,
            "height_mm": 8, "x_mm": 0, "y_mm": 0, "z_mm": z,
            "coordinate_space": "world", "rotation_xyz_deg": [0, 0, 0],
            "scale_xyz_percent": [100, 100, 100],
            "kind": "negative", "settings": {},
        }
        edited = {**item, "modifier_volumes": [volume]}
        try:
            project, code = native_output(
                binary, profiles, edited, mesh, modified=True,
                seam_preference=preference)
            volume_proof = audit_modifier_positive_e(
                code, project, "elegooslicer",
                translation_xy=tuple(-v for v in offset))
            seam_proof = audit_elegoo_seam(
                code, (edited, mesh), **BED,
                nozzle_xy_offset=offset, research_diagnostics=True)
            approved = bool(seam_proof["native_seam_qualified"]
                            and volume_proof["negative_volume_count"] == 1
                            and volume_proof["modifier_region_paths"] == [0])
            evidence[name] = {
                "native_qualified": approved,
                "seam": seam_proof,
                "negative_volume": volume_proof,
            }
        except Exception as exc:
            evidence[name] = {
                "native_qualified": False, "error_type": type(exc).__name__,
                "error": str(exc)[:250],
            }
        print(json.dumps({"trial": name, **evidence[name]}, sort_keys=True),
              flush=True)
    summary = {
        "engine": "elegooslicer", "version": "1.5.3.5",
        "native_negative_seam_experiments": evidence,
        "any_qualified": any(x["native_qualified"] for x in evidence.values()),
        "printer_hardware_verified": False,
        "production_gate_changed": False,
    }
    print(json.dumps(summary, sort_keys=True), flush=True)
    if (not evidence["interior-8-random"]["native_qualified"]
            or evidence["original-16-random"]["native_qualified"]):
        raise ValueError("Negative seam must accept the verified interior cut "
                         "and reject the seam-displacing larger cut.")


if __name__ == "__main__":
    main()
