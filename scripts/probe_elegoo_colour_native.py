"""Real binary acceptance of MakerVault colour-facet 3MF on native Elegoo CANVAS.

This is a research qualification fixture, not a printer submission. A native
toolchange or wipe-tower-only extrusion cannot count as painted model colour.
"""
import argparse
import io
import json
import tempfile
import zipfile
from pathlib import Path

from scripts.probe_elegoo_native import native_profiles
from scripts.build_slicer_multimodel_fixture import cube_fixture_stl
from core.slicer_native_support_paint import _fingerprint
from core.slicer_plate_3mf import _triangles, build_plate_3mf
from core.slicer_elegoo_adapter import prepare_canvas_process
from core.slicer_elegoo_material_audit import audit_elegoo_canvas_plate
from slicer_worker.orca_runner import run_orca
from slicer_worker.three_mf_validation import validate_worker_3mf


PRINTER_ID = "00000000-0000-0000-0000-000000000001"


def paint_fixture(face="front", *, four_colours=False):
    mesh = cube_fixture_stl(20)
    triangles = list(_triangles(mesh))
    low = [min(p[k] for face in triangles for p in face) for k in range(3)]
    high = [max(p[k] for face in triangles for p in face) for k in range(3)]
    centre = [(low[0] + high[0]) / 2, (low[1] + high[1]) / 2, low[2]]
    local = [[tuple(p[k] - centre[k] for k in range(3)) for p in face]
             for face in triangles]
    # Three different painted faces plus the unpainted base are four
    # independent colours on ONE object, not four independently coloured cubes.
    paint_faces = ((4, 5), (6, 7), (8, 9)) if four_colours else (
        ((4, 5) if face == "front" else (8, 9)),)
    regions = []
    for index, face_ids in enumerate(paint_faces):
        patches = []
        for face_index in face_ids:
            vertices = local[face_index]
            centroid = [sum(p[k] for p in vertices) / 3 for k in range(3)]
            polygon = [[centroid[k] + .94 * (point[k] - centroid[k])
                        for k in range(3)] for point in vertices]
            patches.append({"face": face_index, "polygon": polygon})
        regions.append({"slot": index, "patches": patches})
    item = {
        "instance_id": "elegoo-canvas-native-front-paint",
        "material_slot": {"printer_id": PRINTER_ID, "slot_id": "slot-0", "slot_index": 0},
        "x_mm": -35, "y_mm": 0, "z_mm": 0, "rotation_deg": 0,
        "rotation_xyz_deg": [0, 0],
        "scale_percent": 100, "scale_xyz_percent": [100, 100, 100],
        "colour_paint": {
            "version": 2, "signature": _fingerprint(local),
            "palette": [
                {"color": colour, "label": f"Native tool {index + 1}",
                 "printer_id": PRINTER_ID, "slot_id": f"slot-{index + 1}",
                 "slot_index": index + 1}
                for index, colour in enumerate(
                    ("#FADD4D", "#2B83C5", "#DF4E66")[:len(regions)])
            ],
            "regions": regions,
        },
    }
    project = build_plate_3mf(
        [(item, mesh)], bed_width=220, bed_depth=220,
        native_tool_indices=[0],
        native_colour_tools=[{index: index + 1 for index in range(len(regions))}])
    validate_worker_3mf(project, native_tool_count=4 if four_colours else 2)
    with zipfile.ZipFile(io.BytesIO(project)) as archive:
        native = archive.read("3D/3dmodel.model")
        if b'paint_color=' not in native:
            raise ValueError("MakerVault did not export native colour facets.")
    return project, (item, mesh)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--apprun", required=True, type=Path)
    p.add_argument("--profiles", required=True, type=Path)
    p.add_argument("--verify-four-faces", action="store_true",
                   help="Research source-local T1/front T2/right T3/back native tool deposition")
    p.add_argument("--four-colour-paint", action="store_true",
                   help="Qualify T0/T1/T2/T3 actual deposition on one three-face painted CC2 cube")
    p.add_argument("--swap-faces", action="store_true",
                   help="Require actual T1 deposition to follow front and back source-face masks")
    args = p.parse_args()
    if args.swap_faces and args.four_colour_paint:
        p.error("Use separate source-identical two-colour and four-colour probes")
    if args.verify_four_faces and not args.four_colour_paint:
        p.error("Four-face checks require a four-colour painted cube")
    original = native_profiles(args.profiles, "cc2")
    if str(original["printer"].get("support_mms")) != "1":
        p.error("Official native CC2 MMS profile missing.")
    encoded = {key: json.dumps(doc).encode("utf-8")
               for key, doc in original.items()}
    materials = [encoded["filament"]] * (4 if args.four_colour_paint else 2)
    colours = ["#7C7D7E", "#FADD4D", "#2B83C5", "#DF4E66"][:len(materials)]
    derived = prepare_canvas_process(
        encoded["printer"], encoded["process"], materials, colours)
    from slicer_worker.elegoo_native_colour_face_probe import verify_native_paint_face_swap
    outputs = {}
    for face in (("front", "back") if args.swap_faces else ("front",)):
        project, source = paint_fixture(face, four_colours=args.four_colour_paint)
        with tempfile.TemporaryDirectory(prefix="elegoo-native-colour-") as temp:
            folder = Path(temp)
            (folder / "input.3mf").write_bytes(project)
            (folder / "printer.json").write_bytes(encoded["printer"])
            (folder / "process.json").write_bytes(derived)
            (folder / "filament.json").write_bytes(materials[0])
            for index, material in enumerate(materials):
                (folder / f"filament-{index}.json").write_bytes(material)
            result = run_orca(args.apprun.resolve(strict=True), folder,
                              timeout_seconds=180)
            raw = Path(result["gcode_path"]).read_bytes()
            proof = audit_elegoo_canvas_plate(
                raw, [source], [0], bed_width=220, bed_depth=220,
                tool_bindings={f"slot-{index}": index for index in range(len(materials))},
                printer_id=PRINTER_ID)
            outputs[face] = raw
            if args.verify_four_faces:
                from slicer_worker.elegoo_native_colour_face_probe import verify_four_canvas_face_tools
                proof_faces = verify_four_canvas_face_tools(raw)
            else:
                proof_faces = None
            print(json.dumps({
                "engine": "elegooslicer", "official_version": "1.5.3.5",
                "painted_face": face, "native_canvas_paint_region_deposition": proof,
                "four_colour_model_deposition_verified": args.four_colour_paint,
                "four_colour_painted_face_proof": proof_faces,
                "hardware_submission_verified": False,
            }, sort_keys=True), flush=True)
    if args.swap_faces:
        evidence = verify_native_paint_face_swap(outputs["front"], outputs["back"])
        print(json.dumps({"native_canvas_colour_face_swap": evidence},
                         sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
