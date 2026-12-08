"""Native Bambu mixed-filament regression with a rotated, offset plate.

Tests an ordinary owned-preset equivalent through the real worker launcher.
Only the fixture explicitly selects no prime tower; production never disables
a requested tower. The separate guard refuses wrong-tool walls in any output.
"""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from core.slicer_bambu_material_audit import audit_bambu_assigned_walls
from core.slicer_bambu_project import add_bambu_project_settings
from core.slicer_independent_plate import audit_independent_objects
from core.slicer_plate_3mf import build_plate_3mf
from scripts.check_creality_plain_plate import box
from slicer_worker.bambu_runner import run_bambu


def check(binary, profiles, version):
    printer, process, filament = (json.loads((profiles / (kind + ".json")).read_bytes())
                                  for kind in ("printer", "process", "filament"))
    # The right-hand model is printed first. Its logical tool 1 used to index
    # past the single built-in filament_start_gcode entry in the native CLI.
    rows = [({"asset_id": "left", "x_mm": -64, "y_mm": -39,
              "rotation_deg": 17, "scale_percent": 100}, box(35, 14)),
            ({"asset_id": "right", "x_mm": 42, "y_mm": 31,
              "rotation_deg": -29, "scale_percent": 100}, box(20, 30))]
    tools = [0, 1]
    colours = ["#37474F", "#E8A20C"]
    flavours = []
    for index, colour in enumerate(colours, 1):
        name = "MakerVault native placement PLA " + str(index)
        flavours.append(dict(filament, name=name, filament_settings_id=[name], filament_colour=[colour]))
    process.update(enable_support="0", brim_type="no_brim", skirt_loops="0",
                   gcode_label_objects="1", exclude_object="1", enable_prime_tower="0")
    p, q = (json.dumps(doc).encode() for doc in (printer, process))
    palette = [json.dumps(doc).encode() for doc in flavours]
    geometry = build_plate_3mf(rows, bed_width=256, bed_depth=256, native_tool_indices=tools)
    model = add_bambu_project_settings(
        geometry, printer=p, process=q, filaments=palette, tool_colours=colours, version=version)
    with TemporaryDirectory(prefix="bambu-rotated-") as folder:
        wd = Path(folder)
        for filename, content in (("input.3mf", model), ("printer.json", p), ("process.json", q),
                                  ("filament.json", palette[0]), ("filament-0.json", palette[0]),
                                  ("filament-1.json", palette[1])):
            (wd / filename).write_bytes(content)
        result = run_bambu(binary, wd, version=version)
        raw = Path(result["gcode_path"]).read_bytes()
        audit_independent_objects(raw, 2)
        proof = audit_bambu_assigned_walls(raw, rows, tools, printer=p, bed_width=256, bed_depth=256)
        print(f"Bambu {version}: rotated models retained two firmware IDs and wall deposition {proof}.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--binary", type=Path, required=True)
    cli.add_argument("--profiles", type=Path, required=True)
    cli.add_argument("--version", default="02.09.01.70")
    args = cli.parse_args()
    check(args.binary, args.profiles, args.version)
