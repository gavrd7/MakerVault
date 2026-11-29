"""Six heterogeneous native U1 plate objects through MakerVault's 3MF builder.

This tests real multi-object geometry, distinct source meshes and preserved
per-object coordinates without adding a separate Snapmaker slicer.
"""
import argparse
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"backend"))
sys.path.insert(0,str(ROOT))

from core.slicer_plate_3mf import build_plate_3mf
from scripts.build_slicer_multimodel_fixture import cube_fixture_stl
from slicer_worker.probe import fixture_stl
from slicer_worker.three_mf_validation import validate_worker_3mf

# Physical bed-space centres; unique 10/14/20 mm meshes, independently placed.
POSITIONS=((-60,-30),(0,-30),(60,-30),(-60,40),(0,40),(60,40))


def build_fixture():
    source=(cube_fixture_stl(20),cube_fixture_stl(14),fixture_stl(),
            cube_fixture_stl(14),fixture_stl(),cube_fixture_stl(20))
    rows=[]
    for i,((x,y),mesh) in enumerate(zip(POSITIONS,source)):
        rows.append(({
            "instance_id":f"snapmaker-mixed-bed-{i}",
            "x_mm":x,"y_mm":y,"z_mm":0,
            "rotation_deg":0,"rotation_xyz_deg":[0,0],
            "scale_percent":100,"scale_xyz_percent":[100,100,100],
            # The existing object settings path forces the CLI to preserve
            # source 3MF placement; all objects share one harmless native
            # wall setting rather than asserting effects from new controls.
            "process_overrides":{"wall_loops":3},
        },mesh))
    project=build_plate_3mf(rows,bed_width=220,bed_depth=220)
    validate_worker_3mf(project)
    return project


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",required=True,type=Path)
    args=parser.parse_args()
    if args.output.exists() or args.output.is_symlink():
        parser.error("Output must not exist.")
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_bytes(build_fixture())


if __name__=="__main__":
    main()
