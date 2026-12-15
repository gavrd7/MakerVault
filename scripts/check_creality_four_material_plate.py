"""Offline 4-, 8- and 16-material build-plate evidence for the exact Creality 7.3.1 Linux binary."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from subprocess import run
from tempfile import TemporaryDirectory
from unittest.mock import patch

from check_creality_plain_plate import box, load_profiles, require
from core.slicer_creality_plate import audit_creality_plain_object_labels
from core.slicer_creality_project import build_creality_project_candidate
from core.slicer_plate_3mf import build_plate_3mf
from core.slicer_profiles import SlicerProfileError
from core.slicer_gcode_bounds import audit_extrusion_xy_bounds, GcodeExtrusionBoundsError
from core.slicer_creality_release_gate import audit_creality_multicolor_gcode
from core.slicer_creality_bounds import (
    inspect_creality_extrusion_bounds, matches_reviewed_creality_startup)

SIZE = 350
COLOURS = ("#111111", "#DD2222", "#22AA22", "#2222DD")
CENTRES = ((109, 109), (241, 109), (109, 241), (241, 241))


def verify(raw, centres=CENTRES, colours=COLOURS):
    count = len(centres)
    audit_creality_plain_object_labels(raw, expected=count)
    require(("; filament_colour = " + ";".join(colours) + "\n").encode() in raw,
            "Creality changed the native colour bindings.")
    seen = set()
    active = tool = None
    position = [None, None]
    role = ""
    relative = False
    e = 0.0
    for line in raw.decode().splitlines():
        if match := re.fullmatch(r"T([0-9]+)", line):
            tool = int(match[1])
            require(tool in range(count), "Unexpected tool.")
        elif match := re.match(r"EXCLUDE_OBJECT_START NAME=Model_([1-9][0-9]*)_", line):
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
                    cx, cy = centres[active]
                    require(tool == active and all(abs(x - cx) <= 8.1 and abs(y - cy) <= 8.1
                        for x, y in (position, end)), "Outer wall used the wrong tool or position.")
                    seen.add(active)
            position = end
    require(seen == set(range(count)), "Missing positive outer-wall extrusion for a tool/model.")


def candidate(binary, model, size, centres, colours=COLOURS, *, tower=None):
    machine, process, filament = load_profiles(
        binary.parent / "resources" / "profiles" / "Creality", model)
    for profile in (machine, process, filament):
        profile.pop("different_settings_to_system", None)
    process["enable_prime_tower"] = "1"
    rows = [({"asset_id": str(i), "x_mm": x - size / 2, "y_mm": y - size / 2,
              "scale_percent": 100, "rotation_deg": 0}, box(16, 16))
            for i, (x, y) in enumerate(centres)]
    plate = build_plate_3mf(rows, bed_width=size, bed_depth=size, native_tool_indices=list(range(len(colours))))
    return build_creality_project_candidate(
        plate, printer=json.dumps(machine).encode(), process=json.dumps(process).encode(),
        filaments=[json.dumps(dict(filament, filament_colour=[colour])).encode() for colour in colours],
        tool_colours=colours, bed_width=size, bed_depth=size, independent_labels=True,
        prime_tower=tower,
        require_verified_multicolor_purge=True, offline_material_fixture_count=len(colours))


def verify_legacy_k2_purge(raw):
    """Verify legacy native transitions, separately from the M8200 route."""
    text = raw.decode("utf-8")
    begin, end = "; EXECUTABLE_BLOCK_START", "; EXECUTABLE_BLOCK_END"
    require(text.count(begin) == text.count(end) == 1, "Missing native executable boundaries.")
    executable = text.split(begin, 1)[1].split(end, 1)[0]
    require(not re.search(r"(?m)^\s*M8200(?=[A-Z\s;]|$)", executable, re.I),
            "Unexpected modern purge command in the stock K2 fixture.")
    active = stage = None
    sections, targets = 0, set()
    relative = False
    deposited = False
    ending = False
    final_marker = False
    for line in executable.splitlines():
        line = line.strip()
        command = " ".join(line.partition(";")[0].split())
        if command in ("M82", "M83"):
            relative = command == "M83"
        if line == "; CP TOOLCHANGE START":
            require(stage is None and not final_marker, "Nested or additional native toolchange.")
            stage, deposited = "park", False
        elif line == "; CP TOOLCHANGE WIPE":
            require(stage == "chosen" and relative, "Native wipe did not follow a tool selection.")
            stage = "wipe"
        elif line == "; WIPE_TOWER_END" and stage == "wipe":
            require(deposited, "Native wipe has no positive coordinated extrusion.")
            stage = "wiped"
        elif line == "; CP TOOLCHANGE END":
            if stage == "park":
                # The engine emits one final, tool-free tower motion before END_PRINT.
                final_marker = True
            else:
                require(stage == "wiped", "Incomplete legacy toolchange.")
                sections += 1
                targets.add(active)
            stage = None
        elif command == "END_PRINT":
            require(final_marker and stage is None, "Missing terminal legacy tower move.")
            ending = True
        elif command == "G1 X0 Y140 F30000" and stage == "park":
            stage = "parked"
        elif match := re.fullmatch(r"T([0-9]+)", command):
            tool = int(match[1])
            require(tool in range(4) and not final_marker, "Unexpected stock K2 fixture tool.")
            if stage is None:
                require(active is None, "Tool changed outside a legacy transition.")
            else:
                require(stage == "parked" and active is not None and tool != active,
                        "Native tool selection did not follow the stock park move.")
                stage = "chosen"
            active = tool
        elif stage == "wipe" and command.startswith("G1 ") and relative:
            axes = {key: float(value) for key, value in
                    re.findall(r"(?:^| )([XYE])([+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+))(?= |$)",
                               command)}
            deposited |= axes.get("E", 0) > 0 and bool({"X", "Y"} & axes.keys())
    require(ending and stage is None and targets == set(range(4)),
            "Stock K2 legacy purge did not reach all four loaded slots.")
    return sections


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


def check_layout(binary, model, size, centres, colours, *, expects_bounds_rejection,
                 tower=None, expects_tower_overflow=False, legacy_fixture=False):
    if legacy_fixture:
        machine, _, _ = load_profiles(binary.parent / "resources/profiles/Creality", model)
        script = machine["change_filament_gcode"]
        require(model == "K2" and size == 260 and colours == COLOURS and tower is None
                and "multicolor_method" not in machine
                and sha256(script.encode("utf-8")).hexdigest() ==
                    "8968463ed2d54b486c7e0d5a449839b2ed689bd5e5fa038a369a994cac64b2da",
                "Stock legacy K2 fixture identity changed.")
        # Isolate the modern-profile requirement in this standalone offline
        # harness only. Never set a machine capability or modify its macros.
        with patch("core.slicer_creality_project._preserve_creality_machine_multicolor_capability",
                   return_value=False):
            project = candidate(binary, model, size, centres, colours)
    else:
        project = candidate(binary, model, size, centres, colours, tower=tower)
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
        verify(raw, centres, colours)
        if legacy_fixture:
            sections = verify_legacy_k2_purge(raw)
            for changed in (
                raw.replace(b"G1 X0 Y140 F30000", b"G1 X1 Y140 F30000"),
                raw.replace(b"; CP TOOLCHANGE WIPE", b"; absent native wipe"),
                raw.replace(b"; CP TOOLCHANGE END", b"; absent native end"),
            ):
                require(changed != raw, "Legacy fixture negative control did not modify output.")
                try:
                    verify_legacy_k2_purge(changed)
                except RuntimeError:
                    pass
                else:
                    raise RuntimeError("Corrupted legacy transition passed verification.")
            print(f"Stock K2: {sections} balanced legacy transitions with native tower extrusion.")
        else:
            purge = audit_creality_multicolor_gcode(raw)
            require(purge["offline_native_purge_observed"], "Expected native purge was not observed.")
        strict = inspect_creality_extrusion_bounds(raw.decode("utf-8"), width=size, depth=size)
        require((strict["toolpath_outside"] > 0) == expects_tower_overflow,
                f"{model}: unexpected strict toolpath bounds result.")
        if expects_bounds_rejection:
            machine, _, _ = load_profiles(binary.parent / "resources/profiles/Creality", model)
            require(matches_reviewed_creality_startup(
                raw.decode("utf-8"), strict, machine, version="7.3.1", width=size, depth=size),
                f"{model}: strict parser did not match the six exact native startup strokes.")
        else:
            require(strict["startup_outside"] == 0, f"{model}: unexpected startup extrusion outside the bed.")
        if legacy_fixture:
            # The older scanner misses genuine adjacent-axis startup moves
            # in this fixture. The strict report above remains authoritative
            # for this offline test, not an exception to admission.
            print("Strict bounds: six stock startup strokes and no outside toolpath extrusion.")
        else:
            verify_original_bounds(raw, size, model, expects_bounds_rejection)
    print(f"Creality Print 7.3.1 {model}: {len(colours)} separately routed and deposited parts.")


def verify_original_bounds(raw, size, model, expects_bounds_rejection):
    try:
        audit_extrusion_xy_bounds(raw.decode("utf-8"), width=size, depth=size)
    except GcodeExtrusionBoundsError as exc:
        require(str(exc) == "Generated G-code extrudes outside the native printable rectangle.",
                "Unexpected bounds audit result.")
        require(expects_bounds_rejection, "Unexpected bounds rejection on stock " + model)
        print("Bounds rejection retained; no production admission.")
    else:
        require(not expects_bounds_rejection, "Bounds rejection changed; review before promotion.")


def check(binary):
    check_stock_k2(binary)
    check_layout(binary, "K2", 260, ((70, 70), (180, 70), (70, 165), (145, 165)), COLOURS,
                 expects_bounds_rejection=True, legacy_fixture=True)
    check_layout(binary, "K2 Plus", SIZE, CENTRES, COLOURS, expects_bounds_rejection=True)
    check_layout(binary, "Ender-3 V3 Mega", 420,
                 ((117, 117), (302, 117), (117, 302), (302, 302)),
                 COLOURS, expects_bounds_rejection=False)
    for count in (8, 16):
        centres = tuple((85 + 60 * (i % 4), 60 + 57 * (i // 4)) for i in range(count))
        colours = tuple("#%02X%02X%02X" % (i * 11 + 13, (i * 41 + 14) % 255,
                                            (i * 75 + 29) % 255) for i in range(count))
        if count == 16:
            # Negative control: the old square estimate misses a wider
            # emitted tower. Do not hide this genuine extrusion violation
            # by treating all out-of-bed moves as manufacturer priming.
            check_layout(binary, "K2 Plus", SIZE, centres, colours,
                         expects_bounds_rejection=True, tower={"x": 293, "y": 293},
                         expects_tower_overflow=True)
        check_layout(binary, "K2 Plus", SIZE, centres, colours, expects_bounds_rejection=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    check(parser.parse_args().binary.resolve(strict=True))
