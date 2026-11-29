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



def build_mixed_object_settings_fixture(*, reverse=False):
    """Qualify native two-tool assignment AND independent object controls together.

    The previous official tests prove these features separately. This project
    exercises both on the same original two-cube plate. No native slicer fork,
    source model rewriting or independent geometry pipeline is involved.
    """
    source = cube_fixture_stl()
    overrides = [
        {"wall_loops": 2, "sparse_infill_density": 15},
        {"wall_loops": 5, "sparse_infill_density": 37},
    ]
    if reverse:
        overrides.reverse()
    objects = [({
        "instance_id": f"u1-mixed-{i}",
        "x_mm": x, "y_mm": 0, "z_mm": 0,
        "rotation_deg": 0, "scale_percent": 100,
        "rotation_xyz_deg": [0, 0],
        "scale_xyz_percent": [100, 100, 100],
        "process_overrides": overrides[i],
    }, source) for i, x in enumerate((-35, 35))]
    project = build_plate_3mf(
        objects, bed_width=220, bed_depth=220, native_tool_indices=[0, 1])
    validate_worker_3mf(project, native_tool_count=2)
    return project



VARIABLE_LAYER_BANDS = [
    {"from_mm": 2, "to_mm": 8, "layer_mm": 0.12},
    {"from_mm": 11, "to_mm": 17, "layer_mm": 0.24},
]


def build_variable_layer_fixture():
    """Exercise the ordinary MakerVault layer-band 3MF exporter on native U1."""
    item = {
        "instance_id": "u1-native-variable-layer",
        "x_mm": 0, "y_mm": 0, "z_mm": 0,
        "rotation_deg": 0, "scale_percent": 100,
        "rotation_xyz_deg": [0, 0],
        "scale_xyz_percent": [100, 100, 100],
        "variable_layer_profile": {
            "version": 1, "bands": VARIABLE_LAYER_BANDS,
        },
    }
    project = build_plate_3mf(
        [(item, cube_fixture_stl())], bed_width=220, bed_depth=220)
    validate_worker_3mf(project, allow_orca_layer_ranges=True)
    return project


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--mixed-object-settings", action="store_true")
    parser.add_argument("--variable-layers", action="store_true")
    parser.add_argument("--reverse-object-settings", action="store_true")
    args = parser.parse_args()
    if args.variable_layers and (args.mixed_object_settings or args.reverse_object_settings):
        parser.error("Variable layer fixture is a separate single-model native test.")
    if args.reverse_object_settings and not args.mixed_object_settings:
        parser.error("Reversed settings require the mixed-object fixture.")
    if args.output.exists() or args.output.is_symlink():
        parser.error("Fixture path already exists.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    result = (build_variable_layer_fixture() if args.variable_layers else
              build_mixed_object_settings_fixture(reverse=args.reverse_object_settings)
              if args.mixed_object_settings else build_fixture())
    args.output.write_bytes(result)
    print(f"Prepared native U1 tool and object settings 3MF: {args.output}")


if __name__ == "__main__":
    main()
