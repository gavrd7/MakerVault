"""Isolated exact 2.9.8 candidate tests, never production feature admission."""
import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from core.gcode_analysis import analyse_text
from core.slicer_preview import generated_preview
from core.slicer_prusa_filament_palette import compile_prusa_filament_palette
from core.slicer_prusa_multitool_project import build_prusa_multitool_candidate
from core.slicer_prusa_plate import prusa_native_bed_dimensions
from scripts.check_creality_plain_plate import box
from scripts.check_prusa_multifilament_placement import check as check_mmu
from slicer_worker.prusa_flatpak_launcher import official_prusa_exec_prefix
from slicer_worker.prusa_gcode_audit import audit_prusa_positive_e
from slicer_worker.prusa_material_gcode_audit import audit_prusa_material_model_gcode
from slicer_worker.prusa_vendor_profiles import (
    flatten_prusa_vendor_preset, validate_flat_prusa_preset,
)
from slicer_worker.runner import run_prusa

SOURCE_COMMIT = "9d6d12461f0ac466fa3f923a266a6ba818ef464a"
SOURCE_BUNDLE_SHA256 = "a6155d92471d3b0ae11bed051bb04a4c1157fd6b05fef22416eafd12bce9c839"
APP_COMMIT = "1e56c9157b538e72cbe2ba68ef8207deb7a37faef3c27a1d7bb760d4ff592bfa"


def native(vendor, kind, name):
    result = flatten_prusa_vendor_preset(vendor, kind=kind, name=name)
    # Match the application importer: convert an official binary G-code
    # preference to text; the worker refuses arbitrary binary G-code.
    lines = []
    for line in result.splitlines():
        key, _, value = line.partition(b"=")
        if key.strip() == b"binary_gcode" and value.strip().lower() in {b"1", b"true", b"yes"}:
            line = b"binary_gcode = 0"
        lines.append(line)
    result = b"\n".join(lines) + b"\n"
    validate_flat_prusa_preset(result, kind=kind)
    return result


def profile_set(vendor, nozzle):
    suffix = "" if nozzle == "0.4" else " " + nozzle
    printer = native(vendor, "printer", "Original Prusa MK4S " + nozzle + " nozzle")
    filament = native(vendor, "filament", "Generic PLA @MK4S" + suffix)
    process = native(vendor, "print", "0.20mm SPEED @MK4S " + nozzle)
    machine = validate_flat_prusa_preset(printer, kind="printer")
    assert machine["nozzle_diameter"] == nozzle
    assert validate_flat_prusa_preset(filament, kind="filament")["filament_diameter"] == "1.75"
    assert float(validate_flat_prusa_preset(process, kind="print")["layer_height"]) == 0.2
    return printer, filament, process


def stats(raw, nozzle=None):
    text = raw.decode("utf-8")
    counts = audit_prusa_positive_e(raw)
    preview = generated_preview(text)
    assert counts["positive_e_moves"] >= 20, counts
    for key in ("estimated_time_seconds", "filament_mm", "filament_g", "filament_cm3"):
        assert preview[key] is not None and preview[key] > 0, (key, preview[key])
    if nozzle is not None:
        assert analyse_text(text)["print_setup"]["nozzle_diameters_mm"] == [float(nozzle)]
    return {key: preview[key] for key in (
        "estimated_time_seconds", "filament_mm", "filament_g", "filament_cm3",
        "layer_count", "observed_tools",
    )}


def slice_nozzle(binary, vendor, nozzle, output):
    printer, filament, process = profile_set(vendor, nozzle)
    with TemporaryDirectory(prefix="prusa-nozzle-") as tmp:
        work = Path(tmp)
        for name, content in (
            ("input.stl", box(20, 20, 5)), ("printer.ini", printer),
            ("filament.ini", filament), ("process.ini", process),
        ):
            (work / name).write_bytes(content)
        result = run_prusa(binary, work)
        raw = Path(result["gcode_path"]).read_bytes()
        report = stats(raw, nozzle)
        (output / f"mk4s-{nozzle}.gcode").write_bytes(raw)
        print("PASS MK4S", nozzle, report, flush=True)


def check_xl(binary, vendor, output):
    printer = native(vendor, "printer", "Original Prusa XL - 2T 0.4 nozzle")
    filament = native(vendor, "filament", "Generic PLA @XL")
    process = validate_flat_prusa_preset(
        native(vendor, "print", "0.20mm QUALITY @XL 0.4"), kind="print")
    for key in ("wipe_tower", "wipe_into_infill", "wipe_into_objects"):
        process[key] = "0"
    process_ini = "".join(f"{key} = {value}\n" for key, value in sorted(process.items())).encode()
    palette = compile_prusa_filament_palette(printer, [filament, filament])
    width, depth = prusa_native_bed_dimensions(printer)
    models = [({"asset_id": "left", "x_mm": -64, "y_mm": -39,
                "rotation_deg": 17, "scale_percent": 100}, box(35, 14)),
              ({"asset_id": "right", "x_mm": 42, "y_mm": 31,
                "rotation_deg": -29, "scale_percent": 100}, box(20, 30))]
    tools = [1, 2]
    project, _ = build_prusa_multitool_candidate(models, printer_ini=printer, tools=tools,
                                                 bed_width=width, bed_depth=depth)
    # Reuse the previously tested 2.9.7 project dialect as an offline fixture,
    # not a 2.9.7 receipt or a change to the 2.9.8 production feature gate.
    with TemporaryDirectory(prefix="prusa-xl-298-") as tmp:
        work = Path(tmp)
        for name, content in (
            ("input.3mf", project), ("printer.ini", printer), ("filament.ini", palette),
            ("process.ini", process_ini), ("prusa-offline-xl.marker", b"v1"),
        ):
            (work / name).write_bytes(content)
        result = run_prusa(binary, work)
        raw = Path(result["gcode_path"]).read_bytes()
        audit = audit_prusa_material_model_gcode(raw, project, printer_ini=printer, tools=tools)
        assert audit["incorrect_extrusion_moves"] == [0, 0], audit
        assert min(audit["correct_extrusion_moves"]) > 100, audit
        print("PASS XL independent tool deposition", audit, stats(raw), flush=True)
        (output / "xl-two-tool.gcode").write_bytes(raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("vendor", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    binary = args.binary
    meta = json.loads((binary.parent.parent.parent / "official-flatpak.json").read_text())
    assert meta["version"] == "2.9.8" and meta["app_commit"] == APP_COMMIT, meta
    official_prusa_exec_prefix(binary)  # Verify app and loader bytes.
    vendor = args.vendor.read_bytes()
    assert hashlib.sha256(vendor).hexdigest() == SOURCE_BUNDLE_SHA256
    assert args.output.is_dir()
    for nozzle in ("0.4", "0.6"):
        slice_nozzle(binary, vendor, nozzle, args.output)
    check_mmu(binary, args.vendor)
    check_xl(binary, vendor, args.output)
    print("PASS exact 2.9.8 isolated candidate; no printer submission or advanced-feature admission.")


if __name__ == "__main__":
    main()
