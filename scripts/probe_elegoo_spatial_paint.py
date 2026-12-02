"""Native research for independent painted sources and upright transformed masks."""
import argparse
import copy
import json
from pathlib import Path

from core.slicer_elegoo_seam_offset import elegoo_seam_tool_offset
from core.slicer_material_gcode_audit import MaterialGcodeAuditError
from scripts.build_snapmaker_semantic_fixture import make
from scripts.probe_elegoo_combined_semantics import audit_channel, slice_case
from scripts.probe_elegoo_native import native_profiles


def source(kind, index, x, pose):
    _, (item, mesh) = make(kind, preserve_native_placement=True,
                           full_facet=True, return_source=True,
                           **({"seam_face": "back"} if kind == "seam" else {}))
    item.update(instance_id=f"elegoo-spatial-{index}", x_mm=x, **pose)
    channel = {"support": "support_paint", "seam": "seam_paint",
               "fuzzy": "fuzzy_skin_paint"}[kind]
    return (item, mesh), channel


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apprun", type=Path, required=True)
    parser.add_argument("--profiles", type=Path, required=True)
    parser.add_argument("--case", required=True, choices=(
        "two-seam", "two-fuzzy", "mixed-models", "three-models",
        "rotated", "rotated-45", "rotated-180", "scaled", "scaled-80", "scaled-150"))
    args = parser.parse_args()
    presets = native_profiles(args.profiles, "cc2")
    offset = elegoo_seam_tool_offset(presets["printer"])
    configurations = {
        "two-seam": [("seam", -42, {}), ("seam", 42, {})],
        "two-fuzzy": [("fuzzy", -42, {}), ("fuzzy", 42, {})],
        "mixed-models": [("support", -42, {}), ("seam", 42, {})],
        "three-models": [("seam", -55, {}), ("support", 0, {}),
                         ("fuzzy", 55, {})],
        "rotated": [("seam", -55, {"rotation_deg": 90}),
                    ("support", 0, {"rotation_deg": 90}),
                    ("fuzzy", 55, {"rotation_deg": 90})],
        "scaled": [("seam", -65, {"scale_percent": 120, "scale_xyz_percent": [120]*3}),
                   ("support", 0, {"scale_percent": 120, "scale_xyz_percent": [120]*3}),
                   ("fuzzy", 65, {"scale_percent": 120, "scale_xyz_percent": [120]*3})],
    }
    if args.case in ("rotated-45", "rotated-180"):
        angle = 45 if args.case == "rotated-45" else 180
        configurations[args.case] = [
            (kind, x, {"rotation_deg": angle})
            for kind, x, _ in configurations["rotated"]]
    if args.case in ("scaled-80", "scaled-150"):
        factor = 80 if args.case == "scaled-80" else 150
        configurations[args.case] = [
            (kind, x, {"scale_percent": factor, "scale_xyz_percent": [factor]*3})
            for kind, x, _ in configurations["scaled"]]
    rows = [source(kind, index, x, pose)
            for index, (kind, x, pose) in enumerate(configurations[args.case])]
    sources = [row[0] for row in rows]
    modes = {row[1] for row in rows}
    evidence, failures = {}, []
    for removed in (None, *range(len(rows))):
        edited = copy.deepcopy(sources)
        if removed is not None:
            edited[removed][0].pop(rows[removed][1])
        raw = slice_case(args.apprun.resolve(strict=True), presets, edited, modes)
        label = "all" if removed is None else f"without-{removed}"
        evidence[label] = {}
        for i, (original, channel) in enumerate(rows):
            try:
                if args.case.startswith("rotated") and channel == "support_paint":
                    from core.slicer_elegoo_support_enforcer_audit import audit_elegoo_support_enforcer
                    proof = audit_elegoo_support_enforcer(
                        raw, original, **{"bed_width": 220, "bed_depth": 220},
                        nozzle_xy_offset=offset)
                else:
                    proof = audit_channel(channel, raw, original, offset)
                passed = True
            except MaterialGcodeAuditError as exc:
                proof = {"error": str(exc)}
                passed = False
            evidence[label][str(i)] = {"passed": passed, "proof": proof}
            if passed != (removed != i):
                failures.append(f"{label}:{i}:{channel}")
    print(json.dumps({"case": args.case, "native_version": "1.5.3.5",
                      "evidence": evidence, "failures": failures,
                      "production_gate_changed": False}, sort_keys=True), flush=True)
    if failures:
        raise ValueError("Independent painted-source A/B failed: " + ", ".join(failures))


if __name__ == "__main__":
    main()
