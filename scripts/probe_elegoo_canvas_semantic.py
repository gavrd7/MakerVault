"""Native CANVAS colour plus seam or fuzzy on the same source cube.

Keep official profiles, MakerVault's native exporter, slot routing and
unchanged binary. Compare paint-on and paint-off with the same process.
This is isolated research, not public worker admission.
"""
import argparse
import copy
import json
from pathlib import Path
import tempfile

from core.slicer_elegoo_adapter import prepare_canvas_process
from core.slicer_elegoo_material_audit import audit_elegoo_canvas_plate
from core.slicer_elegoo_seam_offset import elegoo_seam_tool_offset
from core.slicer_elegoo_fuzzy_audit import audit_elegoo_fuzzy_region
from core.slicer_snapmaker_seam_audit import audit_snapmaker_seam
from core.slicer_plate_3mf import build_plate_3mf
from core.slicer_snapmaker_semantic_process import apply_semantic_modes
from scripts.build_snapmaker_semantic_fixture import make
from scripts.probe_elegoo_colour_native import paint_fixture, PRINTER_ID
from scripts.probe_elegoo_native import native_profiles
from slicer_worker.orca_runner import run_orca
from slicer_worker.three_mf_validation import validate_worker_3mf
from slicer_worker.elegoo_native_colour_face_probe import count_native_painted_face_moves

BED = {"bed_width": 220, "bed_depth": 220}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--apprun", required=True, type=Path)
    p.add_argument("--profiles", required=True, type=Path)
    p.add_argument("--kind", choices=("seam", "fuzzy"), required=True)
    args = p.parse_args()
    originals = native_profiles(args.profiles, "cc2")
    encoded = {key: json.dumps(value).encode() for key, value in originals.items()}
    filament = encoded["filament"]
    process = json.loads(prepare_canvas_process(
        encoded["printer"], encoded["process"], [filament, filament],
        ["#7C7D7E", "#FADD4D"]))
    # Put T1 on the back and the semantic paint on an uncoloured face.
    _, (item, mesh) = paint_fixture("back")
    _, (semantic, other_mesh) = make(
        args.kind, preserve_native_placement=True, full_facet=True,
        return_source=True)
    key = "seam_paint" if args.kind == "seam" else "fuzzy_skin_paint"
    if semantic[key]["signature"] != item["colour_paint"]["signature"]:
        raise ValueError("Combined native source fingerprints differ.")
    item[key] = semantic[key]
    source = (item, mesh)
    apply_semantic_modes(process, [item], {key})
    offset = elegoo_seam_tool_offset(originals["printer"])
    results = {}
    for painted in (False, True):
        current = copy.deepcopy(item)
        if not painted:
            current.pop(key)
        project = build_plate_3mf([(current, mesh)], **BED,
                                  preserve_native_object_placement=True,
                                  native_tool_indices=[0], native_colour_tools=[{0: 1}])
        attr = "paint_seam" if args.kind == "seam" else "paint_fuzzy_skin"
        validate_worker_3mf(project, native_tool_count=2,
                            elegoo_research_colour_semantic=attr if painted else None)
        with tempfile.TemporaryDirectory(prefix="elegoo-canvas-semantic-") as tmp:
            folder = Path(tmp)
            if painted:
                (folder / ("elegoo-colour-" + args.kind + "-research.marker")).touch()
            (folder / "input.3mf").write_bytes(project)
            (folder / "printer.json").write_bytes(encoded["printer"])
            (folder / "process.json").write_text(json.dumps(process), encoding="utf-8")
            for name in ("filament.json", "filament-0.json", "filament-1.json"):
                (folder / name).write_bytes(filament)
            result = run_orca(args.apprun.resolve(strict=True), folder, timeout_seconds=180)
            raw = Path(result["gcode_path"]).read_bytes()
        material = audit_elegoo_canvas_plate(
            raw, [source], [0], **BED, printer_id=PRINTER_ID,
            tool_bindings={"slot-0": 0, "slot-1": 1})
        faces = count_native_painted_face_moves(raw)
        if args.kind == "seam":
            proof = audit_snapmaker_seam(
                raw, source, **BED, base_tool=0, first_extrusion_start=True,
                force_region_audit=True, nozzle_xy_offset=offset, research_diagnostics=True)
            passed = proof["native_seam_qualified"]
        else:
            proof = audit_elegoo_fuzzy_region(
                raw, source, **BED, nozzle_xy_offset=offset, research_diagnostics=True)
            passed = proof["localized_effect_verified"]
        results["painted" if painted else "control"] = {
            "material": material, "colour_faces": faces, "semantic": proof,
            "localized": passed}
    print(json.dumps({"engine": "elegooslicer", "kind": args.kind,
                      "combined_canvas_semantic": results,
                      "printer_submission_verified": False}, sort_keys=True), flush=True)
    if (not results["painted"]["localized"] or results["control"]["localized"]
            or any(case["colour_faces"]["back"] < 20 or
                   case["colour_faces"]["front"] > max(5, case["colour_faces"]["back"] // 10)
                   for case in results.values())):
        raise ValueError("Combined CANVAS colour/semantic localization not verified.")


if __name__ == "__main__":
    main()
