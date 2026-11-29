"""Generate native Snapmaker 2.4.1 support/seam/fuzzy 3MF acceptance fixtures.

All masks pass MakerVault's existing fingerprinted polygon-surface clipping
and worker 3MF validation; the upstream executable is never modified. These
fixtures are offline research, not proof of the native G-code effects.
"""
import argparse
from pathlib import Path
import sys
import zipfile
import io
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from core.slicer_native_support_paint import _fingerprint
from core.slicer_plate_3mf import NS, _triangles, build_plate_3mf
from scripts.build_slicer_multimodel_fixture import cube_fixture_stl
from slicer_worker.three_mf_validation import validate_worker_3mf

KINDS = {"baseline": None, "support": "support_paint",
         "seam": "seam_paint", "fuzzy": "fuzzy_skin_paint"}
ATTRIBUTES = {"support": "paint_supports", "seam": "paint_seam",
              "fuzzy": "paint_fuzzy_skin"}


def make(kind):
    if kind not in KINDS:
        raise ValueError("Unknown native semantic paint fixture.")
    source = cube_fixture_stl()
    triangles = list(_triangles(source))
    lower = [min(v[a] for tri in triangles for v in tri) for a in range(3)]
    upper = [max(v[a] for tri in triangles for v in tri) for a in range(3)]
    origin = ((lower[0] + upper[0]) / 2, (lower[1] + upper[1]) / 2, lower[2])
    local = [[tuple(v[a] - origin[a] for a in range(3))
              for v in tri] for tri in triangles]
    item = {
        "instance_id": "snapmaker-semantic-single",
        "x_mm": 0, "y_mm": 0, "z_mm": 0, "rotation_deg": 0,
        "rotation_xyz_deg": [0, 0],
        "scale_percent": 100, "scale_xyz_percent": [100, 100, 100],
    }
    if KINDS[kind] is not None:
        patches = []
        for index in (4, 5):
            vertices = local[index]
            center = [sum(p[a] for p in vertices) / 3 for a in range(3)]
            polygon = [
                [center[a] + 0.94 * (point[a] - center[a]) for a in range(3)]
                for point in vertices]
            patches.append({"face": index, "polygon": polygon})
        item[KINDS[kind]] = {
            "version": 2, "signature": _fingerprint(local),
            "regions": [{"slot": 0, "patches": patches}],
        }
    archive = build_plate_3mf([(item, source)], bed_width=220, bed_depth=220)
    validate_worker_3mf(archive)
    with zipfile.ZipFile(io.BytesIO(archive)) as package:
        root = ET.fromstring(package.read("3D/3dmodel.model"))
    facets = root.findall(".//{" + NS + "}triangle")
    if kind != "baseline" and not any(
            ATTRIBUTES[kind] in facet.attrib for facet in facets):
        raise ValueError("MakerVault dropped a semantic paint attribute.")
    return archive


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kind", choices=tuple(KINDS), required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists() or args.output.is_symlink():
        parser.error("Native fixture path must not exist.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(make(args.kind))
    print(f"Generated Snapmaker source-fingerprinted {args.kind} facet fixture.")


if __name__ == "__main__":
    main()
