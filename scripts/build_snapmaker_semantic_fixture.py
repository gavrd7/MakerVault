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
import struct
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from core.slicer_native_support_paint import _fingerprint
from core.slicer_plate_3mf import NS, _triangles, build_plate_3mf
from scripts.build_slicer_multimodel_fixture import cube_fixture_stl
from slicer_worker.three_mf_validation import validate_worker_3mf

KINDS = {"baseline": None, "support": "support_paint",
         "seam": "seam_paint", "fuzzy": "fuzzy_skin_paint",
         "support-fuzzy": "combined"}
ATTRIBUTES = {"support": "paint_supports", "seam": "paint_seam",
              "fuzzy": "paint_fuzzy_skin"}


def overhang_fixture_stl():
    """Watertight T-bracket with two downward-facing overhang ledges.

    Unlike the original cube, a manual support enforcer beneath the right
    ledge has a meaningful unsupported region in actual native G-code.
    The left identical ledge is an unpainted spatial control.
    """
    faces = []
    def quad(a, b, c, d):
        faces.extend(((a, b, c), (a, c, d)))
    y0, y1 = -8.0, 8.0
    # Central pillar: 20 x 16 x 15 mm
    a, b, z0, z1 = -10.0, 10.0, 0.0, 15.0
    quad((a,y0,z0),(a,y1,z0),(b,y1,z0),(b,y0,z0))
    quad((a,y0,z0),(a,y0,z1),(a,y1,z1),(a,y1,z0))
    quad((b,y0,z0),(b,y1,z0),(b,y1,z1),(b,y0,z1))
    quad((a,y0,z0),(b,y0,z0),(b,y0,z1),(a,y0,z1))
    quad((a,y1,z0),(a,y1,z1),(b,y1,z1),(b,y1,z0))
    # Upper cap: 40 x 16 x 5 mm; shared central underside omitted.
    a, b, z0, z1 = -20.0, 20.0, 15.0, 20.0
    quad((a,y0,z1),(b,y0,z1),(b,y1,z1),(a,y1,z1))
    quad((a,y0,z0),(a,y0,z1),(a,y1,z1),(a,y1,z0))
    quad((b,y0,z0),(b,y1,z0),(b,y1,z1),(b,y0,z1))
    quad((a,y0,z0),(b,y0,z0),(b,y0,z1),(a,y0,z1))
    quad((a,y1,z0),(a,y1,z1),(b,y1,z1),(b,y1,z0))
    # Only outside edges beneath the cap are external.
    quad((-20,y0,15),(-20,y1,15),(-10,y1,15),(-10,y0,15))
    right_underside_start = len(faces)
    quad((10,y0,15),(10,y1,15),(20,y1,15),(20,y0,15))
    data = b"".join(
        struct.pack("<12fH",0,0,1,*p,*q,*r,0) for p,q,r in faces)
    return (b"MakerVault native U1 asymmetric support ledge".ljust(80,b" ") +
            struct.pack("<I",len(faces))+data), (right_underside_start,
                                                 right_underside_start+1)


def make(kind, *, preserve_native_placement=False, full_facet=False,
         return_source=False, seam_face="front", support_blocker=False, seam_blocker=False):
    if kind not in KINDS:
        raise ValueError("Unknown native semantic paint fixture.")
    if seam_face not in ("front","back","left","right") or (kind != "seam" and seam_face != "front"):
        raise ValueError("Snapmaker seam surface fixture requires an explicit native face.")
    if seam_blocker and kind != "seam":
        raise ValueError("Seam blockers require a seam mask.")
    if support_blocker and kind != "support":
        raise ValueError("Native support blocker fixture applies only to original support paint.")
    seam_indices = {"front":(4,5),"right":(6,7),"back":(8,9),"left":(10,11)}
    source, support_face_ids = (overhang_fixture_stl() if kind in ("support", "support-fuzzy")
                                else (cube_fixture_stl(), seam_indices[seam_face] if kind=="seam" else (4,5)))
    if support_blocker:
        support_face_ids=(20,21)  # The unpainted left overhang controls real automatic support.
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
        # Keep native placement identical for the painted and unpainted
        # fixtures. An ordinary verified object wall setting creates the
        # native 3MF object manifest; Orca then uses --arrange 0 instead
        # of silently relocating this single model before the spatial audit.
        "process_overrides": {"wall_loops": 3},
    }
    if preserve_native_placement:
        # Match the released editor: no synthetic per-object wall overrides.
        # The optional existing plate exporter flag emits an empty native
        # object identity manifest, preserving real world-space placement.
        item.pop("process_overrides")
    if KINDS[kind] is not None:
        # An experimental combination uses two non-overlapping facet groups:
        # the right-hand overhang underside and the upper-cap front wall.
        cases = (
            (("support_paint", support_face_ids),
             ("fuzzy_skin_paint", (16, 17)))
            if kind == "support-fuzzy" else
            ((KINDS[kind], support_face_ids),)
        )
        for semantic_key, face_ids in cases:
            patches = []
            for index in face_ids:
                vertices = local[index]
                center = [sum(p[a] for p in vertices) / 3 for a in range(3)]
                polygon = [
                    [center[a] + (1.0 if full_facet else 0.94) *
                     (point[a] - center[a]) for a in range(3)]
                    for point in vertices]
                patches.append({"face": index, "polygon": polygon})
            item[semantic_key] = {
                "version": 2, "signature": _fingerprint(local),
                "regions": [{"slot": (1 if support_blocker or seam_blocker else 0), "patches": patches}],
            }
    archive = build_plate_3mf([(item, source)], bed_width=220, bed_depth=220,
                               preserve_native_object_placement=preserve_native_placement)
    validate_worker_3mf(archive)
    with zipfile.ZipFile(io.BytesIO(archive)) as package:
        root = ET.fromstring(package.read("3D/3dmodel.model"))
    facets = root.findall(".//{" + NS + "}triangle")
    required = (("paint_supports", "paint_fuzzy_skin") if
                kind == "support-fuzzy" else
                (ATTRIBUTES[kind],) if kind != "baseline" else ())
    if any(not any(attribute in facet.attrib for facet in facets)
           for attribute in required):
        raise ValueError("MakerVault dropped a semantic paint attribute.")
    return (archive, (item, source)) if return_source else archive


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kind", choices=tuple(KINDS), required=True)
    parser.add_argument("--support-blocker", action="store_true",
                        help="Research native automatic support suppression beneath the left ledge")
    parser.add_argument("--seam-face", choices=("front","back","left","right"), default="front",
                        help="Research native per-face seam enforcer on source-identical cube")
    parser.add_argument("--full-facet", action="store_true",
                        help="Research native seam selection from fully painted wall triangles")
    parser.add_argument("--production-placement", action="store_true",
                        help="Require exact identity object manifest with no per-object process edits")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists() or args.output.is_symlink():
        parser.error("Native fixture path must not exist.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(make(args.kind, preserve_native_placement=args.production_placement,
                                 full_facet=args.full_facet, seam_face=args.seam_face,
                                 support_blocker=args.support_blocker))
    print(f"Generated Snapmaker source-fingerprinted {args.kind} facet fixture.")


if __name__ == "__main__":
    main()
