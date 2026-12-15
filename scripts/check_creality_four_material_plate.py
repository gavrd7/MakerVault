"""Offline four-material build-plate evidence for the exact Creality 7.3.1 Linux binary."""
import argparse
import json
import os
from pathlib import Path
import re
from subprocess import run
from tempfile import TemporaryDirectory

from check_creality_plain_plate import box, load_profiles, require
from core.slicer_creality_plate import audit_creality_plain_object_labels
from core.slicer_creality_project import build_creality_project_candidate
from core.slicer_plate_3mf import build_plate_3mf
from core.slicer_profiles import SlicerProfileError
from core.slicer_gcode_bounds import audit_extrusion_xy_bounds, GcodeExtrusionBoundsError

SIZE = 350
COLOURS = ("#111111", "#DD2222", "#22AA22", "#2222DD")
CENTRES = ((109, 109), (241, 109), (109, 241), (241, 241))


def verify(raw):
    audit_creality_plain_object_labels(raw, expected=4)
    require(("; filament_colour = " + ";".join(COLOURS) + "\n").encode() in raw,
            "Creality changed the four native colour bindings.")
    seen = set()
    active = tool = None
    position = [None, None]
    role = ""
    relative = False
    e = 0.0
    for line in raw.decode().splitlines():
        if match := re.fullmatch(r"T([0-9]+)", line):
            tool = int(match[1])
            require(tool in range(4), "Unexpected tool.")
        elif match := re.match(r"EXCLUDE_OBJECT_START NAME=Model_([1-4])_", line):
            active = int(match[1]) - 1
        elif line.startswith("EXCLUDE_OBJECT_END "):
            active = None
        elif line.startswith((";TYPE:", ";FEATURE:")):
            role = line.split(":", 1)[1].strip().lower()
        elif line.strip() in ("M82", "M83"):
            relative = line.strip() == "M83"
        elif match := re.match(r"G92 E([+-]?[\d.]+)", line):
            e = float(match[1])
        elif line.startswith(("G0 ", "G1 ", "G2 ", "G3 ")):
            axes = {key: float(value) for key, value in
                    re.findall(r"\s([XYE])([+-]?[\d.]+)(?=\s|$)", line.partition(";")[0])}
            end = [axes.get(key, old) for key, old in zip("XY", position)]
            if "E" in axes:
                positive = axes["E"] > (0 if relative else e)
                if not relative:
                    e = axes["E"]
                if (active is not None and positive and role == "outer wall"
                        and None not in [*position, *end] and end != position):
                    cx, cy = CENTRES[active]
                    require(tool == active and all(abs(x - cx) <= 8.1 and abs(y - cy) <= 8.1
                        for x, y in (position, end)), "Outer wall used the wrong tool or position.")
                    seen.add(active)
            position = end
    require(seen == set(range(4)), "Missing positive outer-wall extrusion for a tool/model.")


def candidate(binary, model, size, centres):
    machine, process, filament = load_profiles(
        binary.parent / "resources" / "profiles" / "Creality", model)
    for profile in (machine, process, filament):
        profile.pop("different_settings_to_system", None)
    process["enable_prime_tower"] = "1"
    rows = [({"asset_id": str(i), "x_mm": x - size / 2, "y_mm": y - size / 2,
              "scale_percent": 100, "rotation_deg": 0}, box(16, 16))
            for i, (x, y) in enumerate(centres)]
    plate = build_plate_3mf(rows, bed_width=size, bed_depth=size, native_tool_indices=list(range(4)))
    return build_creality_project_candidate(
        plate, printer=json.dumps(machine).encode(), process=json.dumps(process).encode(),
        filaments=[json.dumps(dict(filament, filament_colour=[colour])).encode() for colour in COLOURS],
        tool_colours=COLOURS, bed_width=size, bed_depth=size, independent_labels=True,
        require_verified_multicolor_purge=True, four_material_fixture=True)


def check_stock_k2(binary):
    # The stock non-Plus preset must not inherit the K2 Plus qualification.
    # Verify this on the actual bundled profile, before any CLI is started.
    try:
        candidate(binary, "K2", 260, ((66, 66), (194, 66), (66, 194), (194, 194)))
    except SlicerProfileError as exc:
        require("explicitly enabled multicolor_method" in str(exc),
                f"Unexpected stock K2 profile rejection: {exc}")
    else:
        raise RuntimeError("Stock K2 admission changed; qualify it separately before proceeding.")
    print("Stock K2 four-material case correctly rejected: native CFS mode is not explicit.")


def check(binary):
    check_stock_k2(binary)
    project = candidate(binary, "K2 Plus", SIZE, CENTRES)
    with TemporaryDirectory(prefix="creality-four-") as directory:
        root = Path(directory)
        (root / "input.3mf").write_bytes(project)
        (root / "output").mkdir()
        result = run([str(binary), "--cli", "--slice", "0", "--outputdir", str(root / "output"),
                      "--need-gcode-file", str(root / "input.3mf")],
                     cwd=root, env={**os.environ, "HOME": directory, "XDG_CONFIG_HOME": directory},
                     capture_output=True, timeout=120)
        require(result.returncode == 0, result.stdout[-4000:].decode(errors="replace"))
        raw = (root / "output" / "plate_1.gcode").read_bytes()
        verify(raw)
        try:
            audit_extrusion_xy_bounds(raw.decode("utf-8"), width=SIZE, depth=SIZE)
        except GcodeExtrusionBoundsError as exc:
            require(str(exc) == "Generated G-code extrudes outside the native printable rectangle.",
                    "Unexpected bounds audit result.")
            print("Stock native startup priming is outside the printable rectangle; no production admission.")
        else:
            raise RuntimeError("Bounds rejection changed; review with the production audit before promotion.")
    print("Creality Print 7.3.1 K2 Plus: exact positions, routing and deposited walls for all four tools.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    check(parser.parse_args().binary.resolve(strict=True))
