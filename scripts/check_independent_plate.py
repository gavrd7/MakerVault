"""Require seven native exclusions and unchanged asymmetric outer-wall placement."""

import argparse
import hashlib
import math
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from core.slicer_independent_plate import audit_independent_objects, enable_object_labels
from core.slicer_prusa_3mf import build_prusa_native_3mf
from core.slicer_prusa_plate import prusa_native_bed_dimensions
from scripts.check_creality_plain_plate import LAYOUT, box, require
from slicer_worker.prusa_vendor_profiles import flatten_prusa_vendor_preset
from slicer_worker.runner import run_prusa

MOTION = re.compile(r"\s([XYE])([-+]?[0-9.]+)(?=\s|$)")


def verify_placement(data, *, centre, nozzle_offset=(0, 0)):
    audit_independent_objects(data, len(LAYOUT))
    geometry = []
    for x, y, angle, w, d in LAYOUT:
        a = math.radians(angle)
        geometry.append((centre[0] + x, centre[1] + y, math.cos(a), math.sin(a), w / 2, d / 2))
    paths = [[] for _ in geometry]
    role = ""
    x = y = None
    e = 0.0
    relative_e = relative_xy = False
    for line in data.decode("utf-8").splitlines():
        if re.match(r"^;\s*(?:TYPE|FEATURE):", line):
            role = line.split(":", 1)[1].strip().lower()
        code = line.partition(";")[0].strip()
        if not code:
            continue
        command = code.split()[0]
        if command in ("M82", "M83"):
            relative_e = command == "M83"
        elif command in ("G90", "G91"):
            relative_xy = command == "G91"
        elif command in ("G0", "G1", "G2", "G3", "G92"):
            args = {k: float(v) for k, v in MOTION.findall(code)}
            if command == "G92":
                x, y, e = (args.get(k, v) for k, v in zip("XYE", (x, y, e), strict=True))
                continue
            nx = (x or 0) + args.get("X", 0) if relative_xy else args.get("X", x)
            ny = (y or 0) + args.get("Y", 0) if relative_xy else args.get("Y", y)
            if "E" in args:
                positive = args["E"] > (0 if relative_e else e)
                if not relative_e:
                    e = args["E"]
                if (positive and role in ("outer wall", "external perimeter")
                        and None not in (x, y, nx, ny) and (x, y) != (nx, ny)):
                    for px, py in ((x, y), (nx, ny)):
                        for index, (cx, cy, c, s, w, d) in enumerate(geometry):
                            ax, ay = px + nozzle_offset[0] - cx, py + nozzle_offset[1] - cy
                            u, v = ax * c + ay * s, -ax * s + ay * c
                            if abs(u) <= w + 0.6 and abs(v) <= d + 0.6:
                                paths[index].append((u, v))
                                break
                        else:
                            raise RuntimeError("Outer-wall motion escaped all seven requested model footprints.")
            x, y = nx, ny
    for i, (points, (_, _, _, _, w, d)) in enumerate(zip(paths, geometry, strict=True), 1):
        require(points, f"No exterior extrusion found for model {i}.")
        result = [min(x for x, _ in points), max(x for x, _ in points),
                  min(y for _, y in points), max(y for _, y in points)]
        require(all(abs(found - wanted) < 0.6 for found, wanted in
                    zip(result, (-w, w, -d, d), strict=True)),
                f"Native model {i} changed size, orientation or position.")


def check_prusa(binary, vendor_file):
    vendor = vendor_file.read_bytes()
    digest = hashlib.sha256(vendor).hexdigest()

    def preset(kind, name):
        return flatten_prusa_vendor_preset(vendor, kind=kind, name=name, expected_sha256=digest)

    printer = preset("printer", "Original Prusa i3 MK2S")
    process, filament = enable_object_labels(
        preset("print", "0.20mm NORMAL"), "prusaslicer", filament=preset("filament", "Generic PLA"))
    w, d = prusa_native_bed_dimensions(printer)
    models = [({"asset_id": str(i), "x_mm": x, "y_mm": y, "rotation_deg": angle,
                "scale_percent": 100}, box(dx, dy))
              for i, (x, y, angle, dx, dy) in enumerate(LAYOUT, 1)]
    project = build_prusa_native_3mf(models, bed_width=w, bed_depth=d)
    with TemporaryDirectory(prefix="prusa-independent-") as tmp:
        root = Path(tmp)
        for name, blob in (("input.3mf", project), ("printer.ini", printer),
                           ("process.ini", process), ("filament.ini", filament)):
            (root / name).write_bytes(blob)
        result = run_prusa(binary, root, timeout_seconds=180)
        verify_placement(Path(result["gcode_path"]).read_bytes(), centre=(w / 2, d / 2))
        print("Prusa: seven independent firmware exclusions and unchanged outer-wall paths")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    choices = parser.add_subparsers(dest="mode", required=True)
    prusa = choices.add_parser("prusa")
    prusa.add_argument("binary", type=Path)
    prusa.add_argument("vendor", type=Path)
    check = choices.add_parser("gcode")
    check.add_argument("file", type=Path)
    check.add_argument("centre_x", type=float)
    check.add_argument("centre_y", type=float)
    check.add_argument("--nozzle-offset", nargs=2, type=float, default=(0, 0))
    args = parser.parse_args()
    if args.mode == "prusa":
        check_prusa(args.binary, args.vendor)
    else:
        verify_placement(args.file.read_bytes(), centre=(args.centre_x, args.centre_y),
                         nozzle_offset=args.nozzle_offset)
        print("Seven native labels and all intended wall locations verified")
