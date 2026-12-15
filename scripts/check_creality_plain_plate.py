"""Offline seven-model placement and exclusion acceptance for both pinned binaries."""
import argparse
import json
import math
import re
import struct
from pathlib import Path
from tempfile import TemporaryDirectory

from core.slicer_creality_qualification import is_expanded_creality_version
from core.slicer_creality_plate import (
    audit_creality_plain_object_labels, build_creality_plain_native_project)
from slicer_worker.creality_runner import run_creality
from slicer_worker.orca_runner import FORBIDDEN_KEYS

# Distinct spans and rotations make a 90/180 degree rearrangement observable.
LAYOUT = (
    (-76, -51, 0, 40, 16), (42, 27, 90, 30, 10), (18, -56, 35, 14, 12),
    (-80, 50, 0, 15, 12), (-36, 30, -25, 19, 12), (69, -42, 0, 12, 14),
    (10, 72, 30, 25, 9),
)


def box(w, d, h=2):
    points = [(x, y, z) for z in (0, h) for x, y in ((0, 0), (w, 0), (w, d), (0, d))]
    faces = ((0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
             (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7))
    return bytes(80) + struct.pack("<I", len(faces)) + b"".join(
        struct.pack("<12fH", 0, 0, 0, *points[a], *points[b], *points[c], 0)
        for a, b, c in faces)


def load_profiles(directory, printer_name):
    def preset(kind, name, seen=()):
        if (name in seen or len(seen) > 10 or "/" in name or "\\" in name):
            raise ValueError("Invalid publisher fixture inheritance.")
        p = json.loads((directory / kind / (name + ".json")).read_text(encoding="utf-8-sig"))
        parent = p.pop("inherits", None)
        result = preset(kind, parent, seen + (name,)) if parent else {}
        result.update({k: v for k, v in p.items() if k.lower() not in FORBIDDEN_KEYS})
        return result

    machine = f"Creality {printer_name} 0.4 nozzle"
    return (preset("machine", machine), preset("process", f"0.20mm Standard @{machine}"),
            preset("filament", f"Generic PLA @{machine}"))


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def verify_gcode(raw, size):
    audit_creality_plain_object_labels(raw, expected=len(LAYOUT))
    expected = {}
    moves = {i: [] for i in range(1, len(LAYOUT) + 1)}
    for idx, (x, y, angle, w, d) in enumerate(LAYOUT, 1):
        radians = math.radians(angle)
        c, s = math.cos(radians), math.sin(radians)
        expected[idx] = (x + size / 2, y + size / 2,
                         abs(c) * w / 2 + abs(s) * d / 2,
                         abs(s) * w / 2 + abs(c) * d / 2)
    active = None
    role = ""
    x = y = None
    last_e = 0.0
    relative = False
    labels = set()
    for line in raw.decode("utf-8").splitlines():
        if line.startswith("EXCLUDE_OBJECT_DEFINE "):
            match = re.match(r"^EXCLUDE_OBJECT_DEFINE NAME=Model_(\d+)_\S+ CENTER=([^ ]+)", line)
            require(match, "Missing centre on a Creality exclusion object.")
            idx = int(match[1])
            centre = tuple(map(float, match[2].split(",")))
            require(centre == expected[idx][:2], f"Creality moved model {idx}.")
            labels.add(idx)
        elif line.startswith("EXCLUDE_OBJECT_START "):
            active = int(re.match(r"^EXCLUDE_OBJECT_START NAME=Model_(\d+)_", line)[1])
        elif line.startswith("EXCLUDE_OBJECT_END "):
            active = None
        elif line.startswith((";TYPE:", ";FEATURE:")):
            role = line.split(":", 1)[1].strip().lower()
        elif line == "M83":
            relative = True
        elif line == "M82":
            relative = False
        elif line.startswith("G92 E"):
            last_e = float(line.split()[1][1:])
        elif line.startswith(("G0 ", "G1 ", "G2 ", "G3 ")):
            words = re.findall(r"\s([XYE])([-+]?[0-9.]+)(?=\s|$)", line.split(";", 1)[0].rstrip())
            axes = {k: float(v) for k, v in words}
            u, v = axes.get("X", x), axes.get("Y", y)
            if "E" in axes:
                positive = axes["E"] > (0 if relative else last_e)
                if not relative:
                    last_e = axes["E"]
                if active and positive and role == "outer wall" and None not in (x, y, u, v) and (u, v) != (x, y):
                    moves[active].extend(((x, y), (u, v)))
            x, y = u, v
        require(not re.match(r"^T[1-9]\d*(?:\s|$)", line), "Unexpected second tool on a single-material plate.")
    require(labels == set(expected), "Creality lost a labelled model.")
    for idx, (x, y, half_w, half_d) in expected.items():
        points = moves[idx]
        require(points, f"No extrusion found for model {idx}.")
        actual = [min(p[0] for p in points), max(p[0] for p in points),
                  min(p[1] for p in points), max(p[1] for p in points)]
        require(all(abs(a - b) < 0.4 for a, b in
                    zip(actual, (x - half_w, x + half_w, y - half_d, y + half_d), strict=True)),
                f"Creality changed the toolpath position or rotation of model {idx}.")
    for entry in (b"; wall_loops = 5\n", b"; layer_height = 0.24\n",
                  b"; nozzle_temperature = 214\n", b"; nozzle_temperature_initial_layer = 213\n",
                  b"; filament_colour = #123456\n"):
        require(entry in raw, "Native 3MF reloaded a default instead of the job's custom preset.")


def check(binary, version, model, size):
    profiles = binary.parent / "resources" / "profiles" / "Creality"
    machine, process, filament = load_profiles(profiles, model)
    process.update(wall_loops="5", layer_height="0.24", exclude_object="0", gcode_label_objects="0")
    filament.update(name="MakerVault acceptance PLA - Custom", nozzle_temperature=["214"],
                    nozzle_temperature_initial_layer=["213"], filament_colour=["#123456"])
    for profileset in (process, filament, machine):
        profileset.pop("different_settings_to_system", None)
    def dump(value):
        return json.dumps(value).encode()
    printer_blob, process_blob, filament_blob = map(dump, (machine, process, filament))
    rows = [({"asset_id": str(i), "x_mm": x, "y_mm": y, "rotation_deg": a,
              "scale_percent": 100}, box(w, d))
            for i, (x, y, a, w, d) in enumerate(LAYOUT, 1)]
    project = build_creality_plain_native_project(
        rows, printer=printer_blob, filament=filament_blob, process=process_blob,
        version=version, bed_width=size, bed_depth=size)
    with TemporaryDirectory(prefix="creality-plain-") as tmp:
        root = Path(tmp)
        for filename, data in (("input.3mf", project), ("printer.json", printer_blob),
                               ("process.json", process_blob), ("filament.json", filament_blob),
                               ("creality-native-project.marker", b"plain-v1")):
            (root / filename).write_bytes(data)
        result = run_creality(binary, root)
        verify_gcode(Path(result["gcode_path"]).read_bytes(), size)
        print(f"Creality Print {version} {model}: seven positioned toolpaths and exclusion controls verified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--version", required=True)
    options = parser.parse_args()
    if not is_expanded_creality_version(options.version):
        parser.error("supply a version in the reviewed Creality release matrix")
    for model, size in (("K1", 220), ("K2", 260)):
        check(options.binary.resolve(strict=True), options.version, model, size)
