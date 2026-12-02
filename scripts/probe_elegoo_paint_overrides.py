"""Check native Elegoo V2 painting with two real per-object infill overrides.

The two sources retain identical mesh, location and paint masks, and differ
only in MakerVault's existing validated sparse-infill override. Both require
strict source-local painting audits; changes in the original 3MF metadata
alone do not count as native implementation.
"""
import argparse
import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from core.slicer_plate_3mf import build_plate_3mf
from core.slicer_snapmaker_semantic_process import apply_semantic_modes
from core.slicer_elegoo_seam_audit import audit_elegoo_seam
from core.slicer_elegoo_seam_offset import elegoo_seam_tool_offset
from core.slicer_elegoo_fuzzy_audit import audit_elegoo_fuzzy_region
from core.slicer_elegoo_support_enforcer_audit import audit_elegoo_support_enforcer
from scripts.build_snapmaker_semantic_fixture import make
from scripts.probe_elegoo_native import native_profiles
from slicer_worker.modifier_acceptance_probe import regional_extrusion
from slicer_worker.orca_runner import run_orca
from slicer_worker.three_mf_validation import validate_worker_3mf

BED = dict(bed_width=220, bed_depth=220)
CHANNELS = {"support": "support_paint", "seam": "seam_paint",
            "fuzzy": "fuzzy_skin_paint"}


def run_case(binary, original, source, percent, *, setting="sparse_infill_density"):
    item, mesh = source
    edited = copy.deepcopy(item)
    edited["process_overrides"] = {setting: percent}
    archive = build_plate_3mf(
        [(edited, mesh)], **BED, preserve_native_object_placement=True)
    validate_worker_3mf(archive)
    process = dict(original["process"])
    apply_semantic_modes(process, [edited], {key for key in CHANNELS.values()
                                            if (edited.get(key) or {}).get("regions")})
    with TemporaryDirectory(prefix="elegoo-object-paint-overrides-") as tmp:
        folder = Path(tmp)
        (folder / "input.3mf").write_bytes(archive)
        for kind in ("printer", "filament", "process"):
            (folder / (kind + ".json")).write_text(
                json.dumps(process if kind == "process" else original[kind],
                           separators=(",", ":")), encoding="utf-8")
        result = run_orca(binary, folder, timeout_seconds=180)
        gcode = Path(result["gcode_path"]).read_bytes()
    offset = elegoo_seam_tool_offset(original["printer"])
    if (edited.get("seam_paint") or {}).get("regions"):
        proof = audit_elegoo_seam(gcode, (edited, mesh), **BED,
                                  nozzle_xy_offset=offset)
    elif (edited.get("fuzzy_skin_paint") or {}).get("regions"):
        proof = audit_elegoo_fuzzy_region(gcode, (edited, mesh), **BED,
                                          nozzle_xy_offset=offset)
    else:
        proof = audit_elegoo_support_enforcer(gcode, (edited, mesh), **BED)
    return regional_extrusion(gcode), proof


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apprun", required=True, type=Path)
    parser.add_argument("--profiles", required=True, type=Path)
    parser.add_argument("--kind", choices=tuple(CHANNELS), required=True)
    parser.add_argument("--setting", choices=("sparse_infill_density", "wall_loops"),
                        default="sparse_infill_density")
    args = parser.parse_args()
    originals = native_profiles(args.profiles, "cc2")
    _, source = make(args.kind, preserve_native_placement=True,
                     full_facet=True, return_source=True,
                     **({"seam_face": "back"} if args.kind == "seam" else {}))
    binary = args.apprun.resolve(strict=True)
    values = (5, 60) if args.setting == "sparse_infill_density" else (1, 5)
    low, low_paint = run_case(binary, originals, source, values[0], setting=args.setting)
    high, high_paint = run_case(binary, originals, source, values[1], setting=args.setting)
    ratios = {}
    for region in ("control", "changed"):
        before, after = low["totals"][region], high["totals"][region]
        if before <= 0 or after <= before * 1.2:
            raise ValueError("Official native object setting did not change " + region)
        ratios[region] = round(after / before, 3)
    print(json.dumps({
        "kind": args.kind, "setting": args.setting, "values": values,
        "native_version": "1.5.3.5",
        "low_density_paint": low_paint, "high_density_paint": high_paint,
        "regional_infill_effect_ratio": ratios,
        "physical_printer_verified": False,
    }, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
