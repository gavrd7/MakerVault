"""Official 1.5.3.5 Elegoo seam + independent native modifier/negative trial.

Research-only: unchanged publisher CLI and strict MakerVault nested-region
validator (including original seam facets on its printable parent). No public
worker protocol change or production feature approval from this experiment.
"""
import argparse
import json
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory

from core.slicer_elegoo_seam_audit import audit_elegoo_seam
from core.slicer_elegoo_seam_offset import elegoo_seam_tool_offset
from core.slicer_modifier_3mf import export_modifier_3mf_fixture
from core.slicer_plate_3mf import build_plate_3mf
from core.slicer_snapmaker_semantic_process import apply_semantic_modes
from scripts.build_snapmaker_semantic_fixture import make
from scripts.probe_elegoo_native import native_profiles
from slicer_worker.modifier_acceptance_probe import regional_extrusion
from slicer_worker.modifier_gcode_audit import audit_modifier_positive_e
from slicer_worker.orca_runner import run_orca
from slicer_worker.three_mf_validation import validate_worker_3mf

BED = dict(bed_width=220, bed_depth=220)


def native_output(binary, profiles, item, mesh, *, modified, seam_preference="random"):
    source = [(item, mesh)]
    if modified:
        archive = export_modifier_3mf_fixture(source, **BED)
        validate_worker_3mf(
            archive, allow_native_modifier_fixture=True, snapmaker_single_material=True)
    else:
        archive = build_plate_3mf(source, **BED, preserve_native_object_placement=True)
        validate_worker_3mf(archive)
    with TemporaryDirectory(prefix="elegoo-seam-native-region-") as tmp:
        folder = Path(tmp)
        (folder / "input.3mf").write_bytes(archive)
        process = dict(profiles["process"])
        apply_semantic_modes(process, [item], {"seam_paint"}, seam_preference=seam_preference)
        for key in ("printer", "filament", "process"):
            (folder / (key + ".json")).write_text(
                json.dumps(process if key == "process" else profiles[key],
                           separators=(",", ":")), encoding="utf-8")
        if modified:
            (folder / "native-modifier-project.marker").write_bytes(b"v1")
            if item["modifier_volumes"][0]["kind"] == "negative":
                from slicer_worker.modifier_3mf_validation import validate_elegoo_seam_negative_3mf
                validate_elegoo_seam_negative_3mf(archive)
                (folder / "elegoo-seam-negative.marker").write_bytes(b"v1")
            else:
                from slicer_worker.modifier_3mf_validation import validate_elegoo_seam_modifier_3mf
                validate_elegoo_seam_modifier_3mf(archive)
                (folder / "elegoo-seam-modifier.marker").write_bytes(b"v1")
            result = run_orca(binary, folder, timeout_seconds=180)
        else:
            result = run_orca(binary, folder, timeout_seconds=180)
        return archive, Path(result["gcode_path"]).read_bytes()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apprun", required=True, type=Path)
    parser.add_argument("--profiles", required=True, type=Path)
    parser.add_argument("--kind", choices=("modifier", "negative"), required=True)
    parser.add_argument("--shape", choices=("box", "cylinder", "sphere", "cone"), default="box")
    parser.add_argument("--side", type=float, default=16)
    args = parser.parse_args()
    official = native_profiles(args.profiles, "cc2")
    offset = elegoo_seam_tool_offset(official["printer"])
    _, (source, mesh) = make(
        "seam", preserve_native_placement=True, full_facet=True,
        seam_face="back", return_source=True)
    baseline_project, baseline = native_output(
        args.apprun.resolve(strict=True), official, source, mesh, modified=False)
    prior_seam = audit_elegoo_seam(baseline, (source, mesh), **BED,
                                  nozzle_xy_offset=offset)
    volume = {
        "id": str(uuid.uuid5(uuid.NAMESPACE_DNS, "makervault-elegoo-seam-volume")),
        "shape": args.shape, "width_mm": args.side, "depth_mm": args.side,
        "height_mm": 8, "x_mm": 0, "y_mm": 0, "z_mm": 14,
        "coordinate_space": "world", "rotation_xyz_deg": [0, 0, 0],
        "scale_xyz_percent": [100, 100, 100],
        "kind": args.kind,
        "settings": {"sparse_infill_density": 50} if args.kind == "modifier" else {},
    }
    edited = {**source, "modifier_volumes": [volume]}
    project, after = native_output(
        args.apprun.resolve(strict=True), official, edited, mesh, modified=True)
    # Modifier audit uses (G-code XY - translation), unlike seam audit,
    # which adds the native carriage->nozzle offset. Preserve this sign.
    volume_proof = audit_modifier_positive_e(
        after, project, "elegooslicer",
        translation_xy=tuple(-value for value in offset))
    seam = audit_elegoo_seam(
        after, (edited, mesh), **BED, nozzle_xy_offset=offset,
        research_diagnostics=True)
    if not seam["native_seam_qualified"]:
        print(json.dumps({
            "native_version": "1.5.3.5", "kind": args.kind, "shape": args.shape, "side": args.side,
            "unqualified_seam_diagnostics": seam,
            "regional_volume": volume_proof,
            "physical_printer_verified": False,
        }, sort_keys=True), flush=True)
        raise ValueError(
            "Native Elegoo region changes must preserve source-local seam starts.")
    effect = {}
    if args.kind == "modifier":
        before = regional_extrusion(baseline)
        now = regional_extrusion(after)
        lower = before["totals"]["control"]
        upper = before["totals"]["changed"]
        if (lower <= 0 or upper <= 0
                or now["totals"]["changed"] < upper * 1.2
                or abs(now["totals"]["control"] - lower) > lower * .12):
            raise ValueError("Painted native modifier lost its regional A/B effect.")
        effect = {"changed_ratio": round(now["totals"]["changed"] / upper, 3),
                  "control_ratio": round(now["totals"]["control"] / lower, 3)}
    print(json.dumps({
        "native_version": "1.5.3.5", "kind": args.kind,
        "seam_control": prior_seam, "seam_with_volume": seam,
        "regional_volume": volume_proof, "relative_deposition": effect,
        "physical_printer_verified": False,
    }, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
