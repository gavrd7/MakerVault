"""Check two labelled, rotated Prusa MMU models against the native runner."""
import argparse
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory

from core.slicer_independent_plate import audit_independent_objects, enable_object_labels
from core.slicer_prusa_filament_palette import compile_prusa_filament_palette
from core.slicer_prusa_multitool_project import build_prusa_multitool_candidate
from core.slicer_prusa_plate import prusa_native_bed_dimensions
from core.slicer_prusa_purge import compile_prusa_purge_matrix
from core.slicer_prusa_wipe_tower import add_prusa_native_wipe_tower
from scripts.check_creality_plain_plate import box
from slicer_worker.prusa_material_gcode_audit import audit_prusa_material_model_gcode
from slicer_worker.prusa_vendor_profiles import flatten_prusa_vendor_preset
from slicer_worker.runner import run_prusa


def check(binary, vendor):
    source = vendor.read_bytes()
    digest = hashlib.sha256(source).hexdigest()

    def native(kind, name):
        return flatten_prusa_vendor_preset(source, kind=kind, name=name, expected_sha256=digest)

    printer = native("printer", "Original Prusa i3 MK3S & MK3S+ MMU3")
    process, filament = enable_object_labels(
        native("print", "0.20mm NORMAL"), "prusaslicer", filament=native("filament", "Generic PLA"))
    w, d = prusa_native_bed_dimensions(printer)
    rows = [({"asset_id": "left", "x_mm": -64, "y_mm": -39,
              "rotation_deg": 17, "scale_percent": 100}, box(35, 14)),
            ({"asset_id": "right", "x_mm": 42, "y_mm": 31,
              "rotation_deg": -29, "scale_percent": 100}, box(20, 30))]
    tools = [1, 2]
    project, _ = build_prusa_multitool_candidate(rows, printer_ini=printer, tools=tools,
                                                  bed_width=w, bed_depth=d)
    tower = (110, 36, 0, w, d)
    project = add_prusa_native_wipe_tower(
        project, x_mm=tower[0], y_mm=tower[1], rotation_deg=0, bed_width=w, bed_depth=d)
    palette = compile_prusa_filament_palette(printer, [filament] * 5)
    purge = compile_prusa_purge_matrix(
        printer, process, [[0 if i == j else 120 for j in range(5)] for i in range(5)])
    with TemporaryDirectory(prefix="prusa-dual-exclusion-") as folder:
        path = Path(folder)
        for name, data in (("input.3mf", project), ("printer.ini", printer),
                           ("filament.ini", palette), ("process.ini", purge),
                           ("prusa-offline-mmu.marker", b"v1")):
            (path / name).write_bytes(data)
        result = run_prusa(binary, path)
        gcode = Path(result["gcode_path"]).read_bytes()
        audit_independent_objects(gcode, 2)
        audit_prusa_material_model_gcode(
            gcode, project, printer_ini=printer, tools=tools, tower=tower, process_ini=purge)
        print("Prusa MMU: two independent firmware exclusions and assigned model deposition verified.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("vendor", type=Path)
    args = parser.parse_args()
    check(args.binary, args.vendor)
