"""Offline qualification of the unchanged official Elegoo Slicer runtime.

Use the existing Orca worker, not a separate slicing implementation.
The caller supplies a SHA-verified extracted AppRun and official profile tree.
"""
import argparse
import base64
import uuid
import json
import math
import re
from pathlib import Path
import shutil
import tempfile

VERSION = "1.5.3.5"
MODELS = {
    "cc": "Elegoo Centauri Carbon 0.4 nozzle",
    "cc2": "Elegoo Centauri Carbon 2 0.4 nozzle",
}


def resolve_profile(root, manifest, kind, name, seen=()):
    if name in seen or len(seen) >= 16:
        raise ValueError("Circular or excessively deep native profile inheritance")
    index = {row["name"]: row["sub_path"] for row in manifest[kind + "_list"]}
    base = (root / manifest["name"]).resolve()
    path = (base / index[name]).resolve()
    if not path.is_relative_to(base) or path.suffix != ".json":
        raise ValueError("Invalid native profile path")
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if payload.get("name") != name:
        raise ValueError("Native profile identity mismatch")
    parent = payload.pop("inherits", None)
    if parent:
        inherited = resolve_profile(root, manifest, kind, parent, seen + (name,))
        inherited.update(payload)
        return inherited
    return payload


def native_profiles(root, model, vendor="Elegoo"):
    if not vendor or Path(vendor).name != vendor or vendor in {".", ".."}:
        raise ValueError("Invalid vendor catalogue name")
    manifest = json.loads((root / (vendor + ".json")).read_text(encoding="utf-8-sig"))
    if manifest.get("name") != vendor:
        raise ValueError("Native catalogue identity mismatch")
    machine = resolve_profile(root, manifest, "machine", MODELS.get(model, model) if vendor == "Elegoo" else model)
    process = resolve_profile(root, manifest, "process", machine["default_print_profile"])
    filament = resolve_profile(root, manifest, "filament", machine["default_filament_profile"][0])
    return {"printer": machine, "process": process, "filament": filament}



def verify_native_layer_bands(raw):
    """Require real positive-E layers with both requested native Z schedules."""
    z = e = 0.0
    relative_z = relative_e = False
    layers = set()
    cmd = re.compile(r"^\s*(G0?0|G0?1|G90|G91|G92|M82|M83)(?=\s|$)", re.I)
    words_rx = re.compile(r"(?:^|\s)([ZE])([-+]?(?:\d+(?:\.\d*)?|\.\d+))(?=\s|$)", re.I)
    for line in raw.decode("utf-8", "strict").splitlines():
        code = line.partition(";")[0].strip().upper()
        found = cmd.match(code)
        if not found:
            continue
        op = found.group(1)
        if op in {"G90", "G91"}:
            relative_z = op == "G91"
            continue
        if op in {"M82", "M83"}:
            relative_e = op == "M83"
            continue
        words = {k: float(v) for k, v in words_rx.findall(code)}
        if op == "G92":
            z, e = words.get("Z", z), words.get("E", e)
            continue
        next_z = z + words["Z"] if relative_z and "Z" in words else words.get("Z", z)
        next_e = words.get("E")
        delta = next_e if relative_e else next_e - e if next_e is not None else 0.0
        if next_e is not None:
            e = e + next_e if relative_e else next_e
        if op in {"G1", "G01"} and next_e is not None and delta > 1e-6:
            if not math.isfinite(next_z):
                raise ValueError("Nonfinite native Elegoo layer height")
            layers.add(round(next_z, 4))
        z = next_z
        if len(layers) > 10000:
            raise ValueError("Native Elegoo variable layer fixture exceeds layer count")
    heights = sorted(layers)
    schedules = []
    for low, high, expected in ((2, 8, .12), (11, 17, .24)):
        steps = [
            round(b-a, 4) for a,b in zip(heights, heights[1:])
            if low + .5 < a < b < high - .5
        ]
        count = sum(abs(step-expected) < .015 for step in steps)
        if count < 4:
            raise ValueError(f"Native Elegoo ignored variable-layer height {expected}")
        schedules.append({"requested_mm": expected, "matching_positive_e_steps": count})
    return {"native_variable_layers": schedules, "deposited_layer_count": len(layers)}


def verify_independent_object_extrusion(raw):
    """Require separated positive-E paths from both native 3MF objects."""
    positions = []
    x = y = e = 0.0
    relative_xyz = relative_e = False
    command = re.compile(r"^\s*(G0?0|G0?1|G90|G91|G92|M82|M83)(?=\s|$)", re.I)
    word = re.compile(r"(?:^|\s)([XYE])([-+]?(?:\d+(?:\.\d*)?|\.\d+))(?=\s|$)", re.I)
    for line in raw.decode("utf-8", "strict").splitlines():
        code = line.partition(";")[0].strip().upper()
        match = command.match(code)
        if not match:
            continue
        op = match.group(1)
        if op == "G90":
            relative_xyz = False
            continue
        if op == "G91":
            relative_xyz = True
            continue
        if op == "M82":
            relative_e = False
            continue
        if op == "M83":
            relative_e = True
            continue
        words = {key: float(value) for key, value in word.findall(code)}
        if op == "G92":
            x, y, e = words.get("X", x), words.get("Y", y), words.get("E", e)
            continue
        nx = x + words["X"] if relative_xyz and "X" in words else words.get("X", x)
        ny = y + words["Y"] if relative_xyz and "Y" in words else words.get("Y", y)
        amount = words.get("E")
        delta = amount if relative_e else amount - e if amount is not None else 0
        if amount is not None:
            e = (e + amount) if relative_e else amount
        if (op in {"G1", "G01"} and amount is not None and delta > 1e-6
                and (nx != x or ny != y) and all(map(math.isfinite, (nx, ny, e)))):
            positions.append((nx, delta))
        x, y = nx, ny
        if len(positions) > 2_000_000:
            raise ValueError("Elegoo source extrusion audit exceeds bounded move budget")
    positions.sort(key=lambda entry: entry[0])
    xs = [entry[0] for entry in positions]
    if len(xs) < 50 or xs[-1] - xs[0] < 45:
        raise ValueError("Elegoo native 3MF produced insufficient separated source extrusion")
    gaps = ((xs[i] - xs[i - 1], i) for i in range(20, len(xs) - 20))
    separation, index = max(gaps)
    if separation < 20:
        raise ValueError("Elegoo native 3MF has no two separated extrusion footprints")
    return {"independent_objects_with_positive_e": 2,
            "left_moves": index, "right_moves": len(xs) - index,
            "positive_e_left": round(sum(row[1] for row in positions[:index]), 4),
            "positive_e_right": round(sum(row[1] for row in positions[index:]), 4),
            "separation_mm": round(separation, 3)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apprun", type=Path, required=True)
    parser.add_argument("--profiles", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--validate-worker-envelope", action="store_true",
                        help="Validate the actual isolated worker job envelope")
    parser.add_argument("--vendor", default="Elegoo", help="Native upstream catalogue name")
    parser.add_argument("--printer", default="cc", help="Exact native machine profile name (or cc/cc2 for Elegoo)")
    parser.add_argument("--two-tool-plate", action="store_true",
                        help="Qualify actual CC2 MMS two-tool G-code from MakerVault native 3MF")
    parser.add_argument("--four-tool-plate", action="store_true",
                        help="Qualify four independent CC2 CANVAS material slots with four source-local model regions")
    parser.add_argument("--three-tool-four-part-plate", action="store_true",
                        help="Qualify four CC2 CANVAS parts where the last two share one material")
    parser.add_argument("--distinct-canvas-filaments", action="store_true",
                        help="Test two genuinely different official ECC2 native material profiles")
    parser.add_argument("--probe-canvas-tower", action="store_true",
                        help="Observe native CANVAS tower positioning with the production material vectors")
    parser.add_argument("--probe-canvas-flush-multiplier", action="store_true",
                        help="Compare official CANVAS native purge with two different flush multipliers")
    parser.add_argument("--probe-canvas-flush", action="store_true",
                        help="Observe explicit native directional flush settings in CANVAS output")
    parser.add_argument("--seed-native-vectors", action="store_true",
                        help="Test explicit native material vectors in the ephemeral process preset")
    parser.add_argument("--variable-layers", action="store_true",
                        help="Qualify single-model variable Z layer bands")
    parser.add_argument("--multi-object", action="store_true",
                        help="Slice native two-object 3MF with independent settings")
    parser.add_argument("--reverse-object-settings", action="store_true",
                        help="Swap wall/infill assignments between unchanged models")
    parser.add_argument("--evidence-file", type=Path,
                        help="Write bounded offline G-code audit evidence to a JSON file")
    args = parser.parse_args()
    four_parts = args.four_tool_plate or args.three_tool_four_part_plate
    canvas_plate = args.two_tool_plate or four_parts
    tool_indices = ([0, 1, 2, 2] if args.three_tool_four_part_plate else
                    [0, 1, 2, 3] if args.four_tool_plate else [0, 1])
    if args.distinct_canvas_filaments and not (args.seed_native_vectors and args.two_tool_plate):
        parser.error("Distinct CANVAS filament qualification requires production vector preparation")
    if (args.probe_canvas_tower or args.probe_canvas_flush or args.probe_canvas_flush_multiplier) and not (args.seed_native_vectors and args.two_tool_plate):
        parser.error("Native CANVAS tower/flush research needs the production two-tool vectors")
    if four_parts and (args.two_tool_plate or args.distinct_canvas_filaments or
                                 args.probe_canvas_tower or args.probe_canvas_flush or
                                 args.probe_canvas_flush_multiplier):
        parser.error("Four-part acceptance is separate from two-tool purge experiments")
    if four_parts and not args.seed_native_vectors:
        parser.error("Four-part CANVAS acceptance requires explicit native material vectors")
    if args.seed_native_vectors and not canvas_plate:
        parser.error("Native material vector experiment requires a CANVAS multi-tool plate")
    if args.reverse_object_settings and not args.multi_object:
        parser.error("Reverse settings require the native two-object project")
    if sum(bool(v) for v in (args.variable_layers, args.multi_object, args.two_tool_plate,
                             args.four_tool_plate, args.three_tool_four_part_plate)) > 1:
        parser.error("Select only one specialised native 3MF acceptance fixture")
    from slicer_worker.orca_runner import run_orca
    from scripts.probe_snapmaker_native import verify_gcode
    runtime = args.apprun.resolve(strict=True)
    model = args.model.resolve(strict=True)
    if model.suffix.lower() != ".stl":
        parser.error("Baseline qualification requires an STL fixture")
    input_blob = model.read_bytes()
    model_format = "stl"
    if args.multi_object:
        from core.slicer_plate_3mf import build_plate_3mf
        from slicer_worker.three_mf_validation import validate_worker_3mf
        from scripts.build_slicer_multimodel_fixture import cube_fixture_stl
        # Use a real 20 mm cube with measurable wall and infill regions.
        input_blob = cube_fixture_stl(20)
        objects = [
            ({"instance_id": f"elegoo-two-model-{i}", "x_mm": x, "y_mm": 0,
              "z_mm": 0, "rotation_deg": 0, "scale_percent": 100,
              "rotation_xyz_deg": [0, 0], "scale_xyz_percent": [100, 100, 100],
              "process_overrides": {
                  "wall_loops": (5 if (i == 1) != args.reverse_object_settings else 2),
                  "sparse_infill_density": (80 if (i == 1) != args.reverse_object_settings else 0)}},
             input_blob)
            for i, x in enumerate((-35, 35))
        ]
        input_blob = build_plate_3mf(objects, bed_width=220, bed_depth=220)
        validate_worker_3mf(input_blob)
        model_format = "3mf"
    if args.two_tool_plate:
        from core.slicer_plate_3mf import build_plate_3mf
        from slicer_worker.three_mf_validation import validate_worker_3mf
        from scripts.build_slicer_multimodel_fixture import cube_fixture_stl
        cubes = cube_fixture_stl(20)
        rows = [
            ({"instance_id": f"elegoo-mms-tool-{i}", "x_mm": x, "y_mm": 0,
              "z_mm": 0, "rotation_deg": 0, "scale_percent": 100,
              "rotation_xyz_deg": [0, 0],
              "scale_xyz_percent": [100, 100, 100]}, cubes)
            for i, x in enumerate((-35, 35))
        ]
        input_blob = build_plate_3mf(
            rows, bed_width=220, bed_depth=220, native_tool_indices=[0, 1])
        validate_worker_3mf(input_blob, native_tool_count=2)
        model_format = "3mf"
    if four_parts:
        from core.slicer_plate_3mf import build_plate_3mf
        from slicer_worker.three_mf_validation import validate_worker_3mf
        from scripts.build_slicer_multimodel_fixture import cube_fixture_stl
        cubes = cube_fixture_stl(20)
        rows = [
            ({"instance_id": f"elegoo-four-colour-{i}", "x_mm": x, "y_mm": 0,
              "z_mm": 0, "rotation_deg": 0, "scale_percent": 100,
              "rotation_xyz_deg": [0, 0],
              "scale_xyz_percent": [100, 100, 100]}, cubes)
            for i, x in enumerate((-60, -20, 20, 60))
        ]
        input_blob = build_plate_3mf(
            rows, bed_width=220, bed_depth=220, native_tool_indices=tool_indices)
        validate_worker_3mf(input_blob, native_tool_count=len(set(tool_indices)))
        model_format = "3mf"
    if args.variable_layers:
        from core.slicer_plate_3mf import build_plate_3mf
        from slicer_worker.three_mf_validation import validate_worker_3mf
        from scripts.build_slicer_multimodel_fixture import cube_fixture_stl
        input_blob = build_plate_3mf(
            [({"instance_id": "elegoo-variable-1", "x_mm": 0, "y_mm": 0,
               "z_mm": 0, "rotation_deg": 0, "scale_percent": 100,
               "rotation_xyz_deg": [0, 0], "scale_xyz_percent": [100, 100, 100],
               "variable_layer_profile": {"version": 1, "bands": [
                   {"from_mm": 2, "to_mm": 8, "layer_mm": 0.12},
                   {"from_mm": 11, "to_mm": 17, "layer_mm": 0.24},
               ]}}, cube_fixture_stl(20))],
            bed_width=220, bed_depth=220)
        validate_worker_3mf(input_blob)
        model_format = "3mf"
    profiles = native_profiles(args.profiles, args.printer, args.vendor)
    if canvas_plate and (
        args.vendor != "Elegoo" or args.printer != "cc2"
        or str(profiles["printer"].get("support_mms")) != "1"
        or "M6211" not in str(profiles["printer"].get("change_filament_gcode", ""))
    ):
        raise ValueError("CANVAS multi-tool acceptance requires original native CC2 MMS machine capability")
    canvas_tools = len(set(tool_indices))
    selected_canvas_filaments = [profiles["filament"] for _ in range(canvas_tools)]
    if args.distinct_canvas_filaments:
        manifest = json.loads((args.profiles / "Elegoo.json").read_text(encoding="utf-8-sig"))
        selected_canvas_filaments[1] = resolve_profile(
            args.profiles, manifest, "filament", "Elegoo PLA PRO @ECC2")
    if args.seed_native_vectors:
        from core.slicer_elegoo_adapter import prepare_canvas_process
        encoded = {key: json.dumps(value).encode("utf-8")
                   for key, value in profiles.items()}
        profiles["process"] = json.loads(prepare_canvas_process(
            encoded["printer"], encoded["process"],
            [json.dumps(item).encode("utf-8") for item in selected_canvas_filaments],
            ["#7C7D7E", "#FADD4D", "#2B83C5", "#DF4E66"][:canvas_tools]))
    if args.probe_canvas_tower:
        profiles["process"].update({
            "enable_prime_tower": "1",
            "wipe_tower_x": ["105"],
            "wipe_tower_y": ["160"],
        })
    if args.probe_canvas_flush_multiplier:
        profiles["process"]["flush_multiplier"] = ["2.0"]
    if args.probe_canvas_flush:
        from core.slicer_flush_settings import apply_orca_flush_settings
        from types import SimpleNamespace
        transition = {"multiplier": 1.0, "prime_tower": "enabled",
                      "transitions": [
                          {"from_slot_id": "slot-0", "to_slot_id": "slot-1",
                           "volume_mm3": 120.0},
                          {"from_slot_id": "slot-1", "to_slot_id": "slot-0",
                           "volume_mm3": 180.0},
                      ]}
        profiles["process"] = json.loads(apply_orca_flush_settings(
            json.dumps(profiles["process"]).encode("utf-8"),
            transition, routes=[SimpleNamespace(slot_id=f"slot-{i}", tool_index=i)
                                for i in range(2)], tool_count=2,
            topology="single_nozzle_changer"))
    if args.validate_worker_envelope:
        # Exercise the production worker's request validation, not a
        # duplicate imitation of the transport contract.
        from slicer_worker.service import _decode_payload
        def packed(raw):
            return base64.b64encode(raw).decode("ascii")
        payload = {
            "job_id": str(uuid.uuid4()),
            "engine": "elegooslicer",
            "engine_version": VERSION,
            "model_format": model_format,
            "model": packed(input_blob),
            "printer_profile": packed(json.dumps(profiles["printer"]).encode()),
            "filament_profile": packed(json.dumps(profiles["filament"]).encode()),
            "process_profile": packed(json.dumps(profiles["process"]).encode()),
            **({"filament_profiles": [
                packed(json.dumps(material).encode()) for material in selected_canvas_filaments
            ]} if canvas_plate else {}),
        }
        decoded = _decode_payload(payload)
        if decoded["model"] != input_blob or any(
            json.loads(decoded[field + "_profile"]) != profiles[field]
            for field in ("printer", "filament", "process")
        ):
            raise ValueError("Elegoo worker job changed during native decoding")
    with tempfile.TemporaryDirectory(prefix="elegoo-native-") as tmp:
        workdir = Path(tmp)
        (workdir / ("input." + model_format)).write_bytes(input_blob)
        for kind, profile in profiles.items():
            (workdir / (kind + ".json")).write_text(json.dumps(profile), encoding="utf-8")
        if canvas_plate:
            # The official machine is unchanged. Reusing a single native
            # filament preset isolates native logical tool behavior without
            # claiming that two different physical materials were validated.
            for i, material in enumerate(selected_canvas_filaments):
                (workdir / f"filament-{i}.json").write_text(json.dumps(material), encoding="utf-8")
        result = run_orca(runtime, workdir, timeout_seconds=180)
        proof = verify_gcode(Path(result["gcode_path"]).parent)
        if canvas_plate:
            from slicer_worker.material_gcode_audit import (
                expected_native_tools, verify_multi_material_output,
                verify_two_object_tool_regions)
            raw = Path(result["gcode_path"]).read_bytes()
            expected = set(range(canvas_tools))
            if expected_native_tools(input_blob) != expected:
                raise ValueError("Elegoo CANVAS 3MF lost an independent material mapping")
            verify_multi_material_output(raw, expected)
            if args.two_tool_plate:
                proof["native_cc2_material_regions"] = verify_two_object_tool_regions(
                    raw, left_tool=0, right_tool=1)
            else:
                from core.slicer_elegoo_material_audit import audit_elegoo_canvas_plate
                label = "three" if args.three_tool_four_part_plate else "four"
                proof[f"native_cc2_{label}_material_regions"] = audit_elegoo_canvas_plate(
                    raw, rows, tool_indices, bed_width=220, bed_depth=220)
                proof[f"{label}_colour_native_model_deposition_verified"] = True
            proof["native_cc2_m6211_present"] = b"M6211 T" in raw
            proof["distinct_native_filaments"] = args.distinct_canvas_filaments
            if not proof["native_cc2_m6211_present"]:
                raise ValueError("Official native CC2 MMS change macro was lost")
            if args.probe_canvas_flush:
                from core.slicer_elegoo_flush_audit import audit_elegoo_native_flush_commands
                proof["native_requested_m6211_purge_lengths"] = (
                    audit_elegoo_native_flush_commands(
                        raw, json.dumps(profiles["process"]).encode("utf-8"),
                        transition, tool_bindings={"slot-0": 0, "slot-1": 1}))
                if not proof["native_requested_m6211_purge_lengths"]["native_flush_request_verified"]:
                    raise ValueError("Native CANVAS directional purge volumes were not preserved.")
            if args.probe_canvas_tower or args.probe_canvas_flush or args.probe_canvas_flush_multiplier:
                from slicer_worker.material_gcode_audit import summarize_bambu_flush_signal
                proof["canvas_native_purge_diagnostics"] = summarize_bambu_flush_signal(raw)
                proof["requested_tower_xy"] = [105, 160] if args.probe_canvas_tower else None
                if args.probe_canvas_tower:
                    from slicer_worker.elegoo_native_tower_probe import verify_native_tower_translation
                    # Compare the same model, materials and native process
                    # with ONLY the tower X position changed. The source
                    # fixture is identical and has physically separated cubes.
                    with tempfile.TemporaryDirectory(prefix="elegoo-tower-control-") as control_tmp:
                        control_dir = Path(control_tmp)
                        for name in ("input.3mf", "printer.json", "filament.json",
                                     "process.json", "filament-0.json", "filament-1.json"):
                            shutil.copyfile(workdir / name, control_dir / name)
                        control = json.loads((control_dir / "process.json").read_text())
                        control["wipe_tower_x"] = ["45"]
                        (control_dir / "process.json").write_text(
                            json.dumps(control, separators=(",", ":")), encoding="utf-8")
                        native_control = run_orca(runtime, control_dir, timeout_seconds=180)
                        control_gcode = Path(native_control["gcode_path"]).read_bytes()
                    proof["native_tower_translation"] = verify_native_tower_translation(
                        control_gcode, raw, delta_x=60, delta_y=0)
                if args.probe_canvas_flush_multiplier:
                    from slicer_worker.elegoo_native_flush_probe import verify_native_flush_effect
                    with tempfile.TemporaryDirectory(prefix="elegoo-flush-multiplier-control-") as control_tmp:
                        control_dir = Path(control_tmp)
                        for name in ("input.3mf", "printer.json", "filament.json",
                                     "process.json", "filament-0.json", "filament-1.json"):
                            shutil.copyfile(workdir / name, control_dir / name)
                        control = json.loads((control_dir / "process.json").read_text())
                        control["flush_multiplier"] = ["0.5"]
                        (control_dir / "process.json").write_text(
                            json.dumps(control, separators=(",", ":")), encoding="utf-8")
                        native_control = run_orca(runtime, control_dir, timeout_seconds=180)
                        control_gcode = Path(native_control["gcode_path"]).read_bytes()
                    proof["native_flush_multiplier_effect"] = verify_native_flush_effect(
                        control_gcode, raw, research_diagnostics=True)
                    print(json.dumps({"engine": "elegooslicer",
                                      "native_flush_multiplier_effect": proof["native_flush_multiplier_effect"]},
                                     sort_keys=True), flush=True)
                    if not proof["native_flush_multiplier_effect"]["native_purge_control_verified"]:
                        raise ValueError(
                            "Native Elegoo flushing had no measurable G-code purge E delta; "
                            "inspect vendor command evidence and firmware topology above.")
                    proof["native_flush_multiplier_values"] = [0.5, 2.0]
                proof["flush_requested_mm3"] = [120, 180] if args.probe_canvas_flush else None
                if args.probe_canvas_flush:
                    from slicer_worker.elegoo_native_flush_probe import verify_native_flush_effect
                    with tempfile.TemporaryDirectory(prefix="elegoo-flush-control-") as control_tmp:
                        control_dir = Path(control_tmp)
                        for name in ("input.3mf", "printer.json", "filament.json",
                                     "process.json", "filament-0.json", "filament-1.json"):
                            shutil.copyfile(workdir / name, control_dir / name)
                        control = json.loads((control_dir / "process.json").read_text())
                        # Keep the same upstream machine, sliced objects,
                        # tool bindings and palette. Change only directional
                        # matrix amounts, never the printer's native macros.
                        control["flush_volumes_matrix"] = ["0", "20", "30", "0"]
                        (control_dir / "process.json").write_text(
                            json.dumps(control, separators=(",", ":")), encoding="utf-8")
                        native_control = run_orca(runtime, control_dir, timeout_seconds=180)
                        control_gcode = Path(native_control["gcode_path"]).read_bytes()
                    proof["native_flush_effect"] = verify_native_flush_effect(
                        control_gcode, raw, research_diagnostics=True)
                    print(json.dumps({"engine": "elegooslicer",
                                      "native_flush_effect": proof["native_flush_effect"]},
                                     sort_keys=True), flush=True)
                    if not proof["native_flush_effect"]["native_purge_control_verified"]:
                        raise ValueError(
                            "Native Elegoo flushing had no measurable G-code purge E delta; "
                            "inspect vendor command evidence and firmware topology above.")
            if args.seed_native_vectors:
                from core.slicer_elegoo_material_audit import audit_elegoo_canvas_plate
                proof["production_canvas_model_regions"] = audit_elegoo_canvas_plate(
                    raw, rows, tool_indices, bed_width=220, bed_depth=220)
        if args.variable_layers:
            from core.slicer_variable_layers import audit_native_positive_e_variable_layers
            bands = [{"from_mm": 2, "to_mm": 8, "layer_mm": 0.12},
                     {"from_mm": 11, "to_mm": 17, "layer_mm": 0.24}]
            raw_output = Path(result["gcode_path"]).read_bytes()
            proof["variable_layer_proof"] = verify_native_layer_bands(raw_output)
            proof["production_variable_layer_audit"] = (
                audit_native_positive_e_variable_layers(raw_output, bands))
        if args.multi_object:
            proof.update(verify_independent_object_extrusion(
                Path(result["gcode_path"]).read_bytes()))
        if args.evidence_file:
            if args.evidence_file.exists() or args.evidence_file.is_symlink():
                raise ValueError("Elegoo offline evidence destination already exists")
            args.evidence_file.write_text(json.dumps(proof, sort_keys=True), encoding="utf-8")
        print(json.dumps(proof, sort_keys=True))


if __name__ == "__main__":
    main()
