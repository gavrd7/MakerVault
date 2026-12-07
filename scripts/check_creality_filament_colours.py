"""Offline K2 colour regression with the extracted official Creality Print 7.3.1."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from core.gcode_analysis import analyse_text
from core.slicer_creality_project import (
    build_creality_positioned_plate, build_creality_project_candidate,
)
from core.slicer_display_colours import (
    apply_native_display_colour, preserve_generated_filament_colours, resolve_job_colours,
)
from scripts.build_slicer_multimodel_fixture import cube_fixture_stl
from slicer_worker.creality_runner import run_creality
from slicer_worker.orca_runner import FORBIDDEN_KEYS

PRESETS = {
    "printer": ("machine", "Creality K2 0.4 nozzle"),
    "process": ("process", "0.20mm Standard @Creality K2 0.4 nozzle"),
    "filament": ("filament", "CR-ABS @Creality K2 0.4 nozzle"),
}
ORANGE, BLACK, GOLD = "#F2754E", "#000000", "#FADD4D"


def resolve(root, kind, name, seen=()):
    if name in seen or len(seen) >= 12 or Path(name).name != name:
        raise ValueError("Invalid bundled preset inheritance.")
    child = json.loads((root / kind / (name + ".json")).read_text(encoding="utf-8-sig"))
    parent = child.pop("inherits", None)
    merged = resolve(root, kind, parent, (*seen, name)) if parent else {}
    merged.update(child)
    return {key: value for key, value in merged.items() if key.lower() not in FORBIDDEN_KEYS}


def used(raw):
    report = analyse_text(raw.decode("utf-8"))["filaments"]
    if not report["usage_confident"]:
        raise RuntimeError("Native used tools could not be verified.")
    return [(r["tool_index"], r["material"], r["color_hex"].upper())
            for r in report["used_requirements"]]


def commands(raw):
    return [line for line in raw.splitlines() if line.strip() and not line.lstrip().startswith(b";")]


def check(extracted):
    binary = (extracted / "AppRun").resolve(strict=True)
    root = extracted / "resources/profiles/Creality"
    profiles = {key: resolve(root, *preset) for key, preset in PRESETS.items()}
    # Force the reported stale colour so the same K2 fixture can exercise both
    # the native-preset path and the parser's generated-metadata correction.
    profiles["filament"]["default_filament_colour"] = [ORANGE]
    if "filament_colour" in profiles["filament"]:
        profiles["filament"]["filament_colour"] = [ORANGE]
    original = {key: json.dumps(value).encode() for key, value in profiles.items()}
    rows = [{"x_mm": x, "y_mm": 0, "rotation_deg": 0, "scale_percent": 100,
             "material_slot": {"slot_id": bay}, "color": ORANGE}
            for x, bay in ((-25, "1C"), (25, "2D"))]
    rows[0]["display_color_override"] = "#FF0000"
    live = {"1C": BLACK, "2D": GOLD}
    display = resolve_job_colours(rows[:1], slot_colours=live)
    physical = resolve_job_colours(rows[:1], slot_colours=live, physical=True)
    if display != ("#FF0000",) or physical != (BLACK,):
        raise RuntimeError("Thumbnail override leaked into the selected ABS material.")
    cube = cube_fixture_stl(15)
    with TemporaryDirectory(prefix="mv-k2-colours-") as scratch:
        target = Path(scratch)

        def slice_case(name, native_colours=(), project=False):
            work = target / name
            work.mkdir()
            for key, data in original.items():
                if key == "filament" and native_colours:
                    data = apply_native_display_colour(data, native_colours[0])
                (work / (key + ".json")).write_bytes(data)
            if project:
                bed = {"bed_width": 260, "bed_depth": 260}
                geometry = build_creality_positioned_plate(
                    [(row, cube) for row in rows], tool_ids=[0, 1], **bed)
                bundled = build_creality_project_candidate(
                    geometry, printer=original["printer"], process=original["process"],
                    filaments=[apply_native_display_colour(original["filament"], colour)
                               for colour in native_colours],
                    tool_colours=native_colours, version="7.3.1", **bed)
                (work / "input.3mf").write_bytes(bundled)
                (work / "creality-native-project.marker").write_text("v1")
            else:
                (work / "input.stl").write_bytes(cube)
            result = run_creality(binary, work, timeout_seconds=90)
            return Path(result["gcode_path"]).read_bytes()

        stale, selected = slice_case("stale"), slice_case("selected", physical)
        if used(stale) != [(0, "ABS", ORANGE)]:
            raise RuntimeError("Fixture no longer reproduces the orange ABS metadata.")
        corrected = preserve_generated_filament_colours(selected, physical)
        if (used(corrected) != [(0, "ABS", BLACK)]
                or commands(stale) != commands(selected)
                or commands(selected) != commands(corrected)):
            raise RuntimeError("Black ABS was not preserved without changing the toolpath.")
        print(f"K2 single tool: native {used(selected)[0][2]}, submission {used(corrected)[0][2]}")
        ordered = resolve_job_colours(rows, {"1C": 0, "2D": 1}, 2, live, physical=True)
        multi = slice_case("two-tools", ordered, project=True)
        if used(multi) != [(0, "ABS", BLACK), (1, "ABS", GOLD)]:
            raise RuntimeError("K2 native project did not preserve logical tool colours.")
        print("K2 native project: T0 black, T1 gold; unused declared tools ignored.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("extracted_appimage", type=Path, help="squashfs-root from the verified official release")
    check(parser.parse_args().extracted_appimage.resolve(strict=True))
