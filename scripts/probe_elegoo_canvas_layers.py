"""Official Elegoo 1.5.3.5 research: native CANVAS colour with layer bands.

Uses the existing exact source model/facet exporter, owner-style 3MF layer
metadata and official unchanged binary. A *local* test-only validator patch
permits the shared layer metadata while the production contract remains
fail-closed; this cannot be set through the signed worker API.
"""
import argparse
import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from core.slicer_elegoo_adapter import prepare_canvas_process
from core.slicer_elegoo_material_audit import audit_elegoo_canvas_plate
from core.slicer_plate_3mf import build_plate_3mf
from core.slicer_variable_layers import audit_native_positive_e_variable_layers
from scripts.probe_elegoo_colour_native import paint_fixture, PRINTER_ID
from scripts.probe_elegoo_native import native_profiles
from scripts.probe_elegoo_paint_layers import BANDS
from slicer_worker.orca_runner import run_orca
from slicer_worker.three_mf_validation import validate_worker_3mf
from slicer_worker.elegoo_native_colour_face_probe import (
    count_native_painted_face_moves, verify_four_canvas_face_tools,
)

BED = dict(bed_width=220, bed_depth=220)
COLOURS = ["#7C7D7E", "#FADD4D", "#2B83C5", "#DF4E66"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apprun", type=Path, required=True)
    parser.add_argument("--profiles", type=Path, required=True)
    parser.add_argument("--tools", type=int, choices=(2, 4), required=True)
    parser.add_argument("--without-prime-tower", action="store_true",
                        help="Research explicit user-disabled prime tower with variable layers.")
    args = parser.parse_args()
    native = native_profiles(args.profiles, "cc2")
    encoded = {key: json.dumps(doc).encode("utf-8")
               for key, doc in native.items()}
    filaments = [encoded["filament"]] * args.tools
    process = prepare_canvas_process(
        encoded["printer"], encoded["process"], filaments, COLOURS[:args.tools])
    if args.without_prime_tower:
        settings = json.loads(process)
        settings["enable_prime_tower"] = "0"
        process = json.dumps(settings).encode("utf-8")
    _, (original, mesh) = paint_fixture("front", four_colours=args.tools == 4)
    item = copy.deepcopy(original)
    item["variable_layer_profile"] = {"version": 1, "bands": copy.deepcopy(BANDS)}
    source = (item, mesh)
    archive = build_plate_3mf(
        [source], **BED, preserve_native_object_placement=True,
        native_tool_indices=[0],
        native_colour_tools=[{i: i + 1 for i in range(args.tools - 1)}])
    # The existing native Snapmaker test dialect understands both reviewed
    # palette/colour and native layer-range metadata; research-only patch.
    # The public worker does not enable this extension for Elegoo.
    validate_worker_3mf(
        archive, native_tool_count=args.tools,
        **({"allow_elegoo_colour_layer_ranges": True} if args.tools == 2 or args.without_prime_tower
           else {"allow_snapmaker_semantics": True}))
    with TemporaryDirectory(prefix="elegoo-native-canvas-layers-") as temp:
        folder = Path(temp)
        (folder / "input.3mf").write_bytes(archive)
        (folder / "printer.json").write_bytes(encoded["printer"])
        (folder / "process.json").write_bytes(process)
        (folder / "filament.json").write_bytes(filaments[0])
        for idx, raw in enumerate(filaments):
            (folder / f"filament-{idx}.json").write_bytes(raw)
        if args.tools == 2 or args.without_prime_tower:
            # Exercise the actual authenticated-worker marker and native
            # structural contract, rather than a patched research validator.
            (folder / "elegoo-colour-layers.marker").write_bytes(b"v1")
            result = run_orca(args.apprun.resolve(strict=True), folder,
                              timeout_seconds=180)
        else:
            # Four tools are still research-only: upstream currently exits 154.
            with patch("slicer_worker.orca_runner.validate_worker_3mf",
                       side_effect=lambda data, **kwargs: validate_worker_3mf(
                           data, native_tool_count=args.tools,
                           allow_snapmaker_semantics=True)):
                result = run_orca(args.apprun.resolve(strict=True), folder,
                                  timeout_seconds=180)
        gcode = Path(result["gcode_path"]).read_bytes()
    material = audit_elegoo_canvas_plate(
        gcode, [source], [0], **BED, printer_id=PRINTER_ID,
        tool_bindings={f"slot-{i}": i for i in range(args.tools)})
    layer_proof = audit_native_positive_e_variable_layers(gcode, BANDS)
    native_faces = (verify_four_canvas_face_tools(gcode)
                    if args.tools == 4 else count_native_painted_face_moves(gcode))
    print(json.dumps({
        "engine": "elegooslicer", "native_version": "1.5.3.5",
        "tools": args.tools, "material": material,
        "prime_tower_disabled": args.without_prime_tower,
        "native_layer_ranges": layer_proof,
        "native_colour_faces": native_faces,
        "hardware_verified": False, "production_gate_changed": False,
    }, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
