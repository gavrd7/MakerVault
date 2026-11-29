"""Four independent U1 native tool fixture using the existing MakerVault 3MF builder.

Fixture only. Four identical cubes are separated into the four X/Y quadrants,
each mapped to its own 0-based logical tool. This does not certify U1 hardware.
"""
from pathlib import Path
import argparse
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from core.slicer_plate_3mf import build_plate_3mf
from slicer_worker.three_mf_validation import validate_worker_3mf
from scripts.build_slicer_multimodel_fixture import cube_fixture_stl


def build_fixture():
    source = cube_fixture_stl()
    coords = [(-35, -35), (35, -35), (-35, 35), (35, 35)]
    objects = [({
        "instance_id": f"u1-tool-{i}", "x_mm": x, "y_mm": y,
        "rotation_deg": 0, "scale_percent": 100,
        "scale_xyz_percent": [100, 100, 100],
        "rotation_xyz_deg": [0, 0], "z_mm": 0,
    }, source) for i, (x, y) in enumerate(coords)]
    result = build_plate_3mf(
        objects, bed_width=220, bed_depth=220,
        native_tool_indices=[0, 1, 2, 3])
    validate_worker_3mf(result, native_tool_count=4)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists() or args.output.is_symlink():
        parser.error("Fixture path already exists.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(build_fixture())
    print(f"Prepared four-tool native U1 3MF: {args.output}")


if __name__ == "__main__":
    main()
