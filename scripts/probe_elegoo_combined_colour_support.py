"""Official Elegoo 1.5.3.5 combined native CANVAS colour + support research.

Reuse the same existing MakerVault support-paint and colour-face exporters,
one genuine CC2 native machine and two native logical filaments. This is
software acceptance only and does not certify physical CANVAS tool changes.
"""
import argparse
import json
import tempfile
from pathlib import Path

from scripts.probe_elegoo_native import native_profiles
from scripts.build_snapmaker_semantic_fixture import make
from core.slicer_plate_3mf import _triangles, build_plate_3mf
from core.slicer_native_support_paint import _fingerprint
from core.slicer_elegoo_adapter import prepare_canvas_process
from core.slicer_elegoo_material_audit import audit_elegoo_canvas_plate
from core.slicer_snapmaker_semantic_process import apply_semantic_modes
from slicer_worker.orca_runner import run_orca
from slicer_worker.snapmaker_semantic_probe import native_support_spatial_evidence
from slicer_worker.three_mf_validation import validate_worker_3mf

PRINTER_ID = "00000000-0000-0000-0000-000000000001"


def combined_project():
    _original_project, (item, mesh) = make(
        "support", preserve_native_placement=True,
        full_facet=True, return_source=True)
    faces = list(_triangles(mesh))
    minimum = [min(p[k] for face in faces for p in face) for k in range(3)]
    maximum = [max(p[k] for face in faces for p in face) for k in range(3)]
    centre = [(minimum[0]+maximum[0])/2,
              (minimum[1]+maximum[1])/2, minimum[2]]
    local = [[tuple(p[k]-centre[k] for k in range(3)) for p in face]
             for face in faces]
    patches = []
    for face in (16, 17):
        points = local[face]
        midpoint = [sum(p[k] for p in points)/3 for k in range(3)]
        polygon = [[midpoint[k]+.94*(p[k]-midpoint[k]) for k in range(3)]
                   for p in points]
        patches.append({"face": face, "polygon": polygon})
    item = {
        **item,
        "material_slot": {
            "printer_id": PRINTER_ID, "slot_id": "slot-0", "slot_index": 0},
        "colour_paint": {
            "version": 2, "signature": _fingerprint(local),
            "palette": [{"color": "#FADD4D", "label": "Native tool 1",
                         "printer_id": PRINTER_ID,
                         "slot_id": "slot-1", "slot_index": 1}],
            "regions": [{"slot": 0, "patches": patches}],
        },
    }
    project = build_plate_3mf(
        [(item, mesh)], bed_width=220, bed_depth=220,
        preserve_native_object_placement=True,
        native_tool_indices=[0], native_colour_tools=[{0: 1}])
    validate_worker_3mf(project, native_tool_count=2,
                        allow_elegoo_research_colour_support=True)
    return project, (item, mesh)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apprun", required=True, type=Path)
    parser.add_argument("--profiles", required=True, type=Path)
    args = parser.parse_args()
    upstream = native_profiles(args.profiles, "cc2")
    encoded = {key: json.dumps(value).encode("utf-8")
               for key, value in upstream.items()}
    filament = encoded["filament"]
    process = json.loads(prepare_canvas_process(
        encoded["printer"], encoded["process"],
        [filament, filament], ["#7C7D7E", "#FADD4D"]))
    project, source = combined_project()
    apply_semantic_modes(process, [source[0]], {"support_paint"})
    with tempfile.TemporaryDirectory(prefix="elegoo-canvas-colour-support-") as root:
        folder = Path(root)
        (folder / "elegoo-colour-support-research.marker").touch()
        (folder / "input.3mf").write_bytes(project)
        (folder / "printer.json").write_bytes(encoded["printer"])
        (folder / "process.json").write_text(
            json.dumps(process, separators=(",", ":")), encoding="utf-8")
        (folder / "filament.json").write_bytes(filament)
        for i in range(2):
            (folder / f"filament-{i}.json").write_bytes(filament)
        generated = run_orca(args.apprun.resolve(strict=True), folder,
                             timeout_seconds=180)
        gcode = Path(generated["gcode_path"]).read_bytes()
    material = audit_elegoo_canvas_plate(
        gcode, [source], [0], bed_width=220, bed_depth=220,
        printer_id=PRINTER_ID,
        tool_bindings={"slot-0": 0, "slot-1": 1})
    support = native_support_spatial_evidence(gcode)
    if (support["painted_right_support_e_moves"] < 50 or
            support["plain_left_support_e_moves"] > 5):
        raise ValueError(
            "Official Elegoo combined CANVAS colour/support output did not "
            "retain the original localized support enforcer.")
    print(json.dumps({
        "engine": "elegooslicer", "native_version": "1.5.3.5",
        "native_combined_colour_support": True,
        "model_tool_deposition": material,
        "localized_support_deposition": support,
        "printer_submission_verified": False,
    }, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
