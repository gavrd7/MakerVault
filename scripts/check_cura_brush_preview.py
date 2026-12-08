"""Verify signed native Cura seam and support brushes through the preview worker."""
import argparse
import base64
from collections import Counter
import json
import os
from pathlib import Path
import struct
from unittest.mock import patch

from backend.core.slicer_cura_brush_regions import prepare_cura_brush_model
from backend.core.slicer_native_support_paint import _fingerprint
from backend.core.slicer_placed_stl import build_placed_stl
from backend.core.slicer_preview import generated_preview
from slicer_worker import combined_service, cura_preview_service as worker
from slicer_worker.cura_placed_plate import signed_cura_plate
from slicer_worker.cura_version_store import read_qualified_cura_version

VERSION = "5.14.0"
MACHINES = ("creality_ender3", "creality_ender3v2neo")
QUALITY = "quality/creality/base/base_global_super.inst.cfg"
MATERIAL = "materials/eryone_pla.xml.fdm_material"
POSITION = {"x_mm": -17, "y_mm": 17, "rotation_deg": 0, "scale_percent": 100}


def _cube():
    vertices = ((0, 0, 0), (20, 0, 0), (20, 20, 0), (0, 20, 0),
                (0, 0, 10), (20, 0, 10), (20, 20, 10), (0, 20, 10))
    faces = ((0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
             (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7))
    return [[vertices[i] for i in face] for face in faces]


def _cantilever():
    xz = ((0, 0), (6, 0), (6, 8), (20, 8), (20, 12), (0, 12))
    vertices = tuple((x, y, z) for y in (0, 20) for x, z in xz)
    front = ((0, 1, 2), (0, 2, 5), (2, 3, 4), (2, 4, 5))
    faces = list(front) + [(c + 6, b + 6, a + 6) for a, b, c in front]
    # Side faces 12 and 13 exactly cover the downward-facing overhang.
    for i in range(6):
        j = (i + 1) % 6
        faces.extend(((j, i, i + 6), (j, i + 6, j + 6)))
    return [[vertices[i] for i in face] for face in faces]


def _stl(triangles):
    return (b"MakerVault Cura brush fixture".ljust(80, b"\0") + struct.pack("<I", len(triangles))
            + b"".join(struct.pack("<12fH", 0, 0, 0, *(n for p in tri for n in p), 0)
                       for tri in triangles))


def _brush(triangles, by_slot):
    # Both fixtures have 0..20 mm XY extents and touch the bed. The
    # Workbench stores polygons around the XY midpoint, not the STL origin.
    local = [[(x - 10, y - 10, z) for x, y, z in tri] for tri in triangles]
    return {"version": 2, "signature": _fingerprint(local), "regions": [
        {"slot": slot, "patches": [{"face": face, "polygon": [list(p) for p in local[face]]}
                                  for face in faces]}
        for slot, faces in by_slot.items()
    ]}


def _encode(raw):
    return base64.b64encode(raw).decode("ascii")


def _preview(machine, receipt, plate, triangles, *, mode=None, by_slot=None, auto_supports=False):
    source = _stl(triangles)
    wire = {"scope": worker.PLACED_SCOPE, "version": VERSION, "machine": machine,
            "quality": QUALITY, "material": MATERIAL, "receipt": receipt}
    if mode is None:
        model = build_placed_stl([(POSITION, source)], bed_width=plate.width, bed_depth=plate.depth)
    else:
        # Use the same region tessellation and pose as the Workbench, rather
        # than proving only that prebuilt sidecar bytes can be uploaded.
        painted = prepare_cura_brush_model(
            {**POSITION, f"{mode}_paint": _brush(triangles, by_slot)}, source,
            bed_width=plate.width, bed_depth=plate.depth, tool_count=1, base_tool=0,
        )
        model = painted.stl
        sidecars = {"uv": _encode(painted.uv), "png": _encode(painted.png)}
        if auto_supports:
            sidecars["auto_supports"] = True
        wire.update(scope=worker.BRUSH_PLACED_SCOPE, brush=sidecars)
    wire["models"] = [_encode(model)]
    selection, digest, models = worker._decode(json.dumps(wire).encode(), worker.MAX_MODEL_BYTES)
    reply = worker._slice(selection, digest, models)
    assert reply["scope"] == wire["scope"] and reply["receipt"] == receipt and reply["preview_only"] is True
    assert reply.get("brush_modes", []) == ([mode] if mode else [])
    assert not any(key in reply for key in ("brush", "_brush", "uv", "png")), "A brush sidecar leaked."
    preview = generated_preview(base64.b64decode(reply["gcode"], validate=True).decode("utf-8"))
    assert preview["complete"] and not preview["sampled"] and preview["segment_count"] > 0
    return preview


def _seam_starts(preview, center):
    starts = {}
    for row in preview["segments"]:
        if row[5] == "WALL-OUTER":
            starts.setdefault(row[4], (row[0], row[1]))
    assert len(starts) > 60
    assert all(abs(x - center[0]) > 8 and abs(y - center[1]) > 8 for x, y in starts.values()), starts
    return Counter("right" if x > center[0] else "left" for x, _ in starts.values())


def _verify_seam(machine, receipt, plate, center):
    cube = _cube()
    first = _preview(machine, receipt, plate, cube, mode="seam", by_slot={0: (4, 5, 10, 11), 1: (6, 7, 8, 9)})
    second = _preview(machine, receipt, plate, cube, mode="seam", by_slot={0: (6, 7, 8, 9), 1: (4, 5, 10, 11)})
    baseline = _preview(machine, receipt, plate, cube)
    off, nearer, farther = (_seam_starts(preview, center) for preview in (baseline, first, second))
    assert off["right"] > 0.85 * off.total(), off
    assert nearer["left"] > 0.85 * nearer.total(), nearer
    assert farther["right"] > 0.85 * farther.total(), farther
    for feature in ("WALL-OUTER", "WALL-INNER", "SKIN"):
        assert first["feature_counts"][feature] == second["feature_counts"][feature] == baseline["feature_counts"][feature]
    return {"baseline_right_starts": off["right"], "painted_left_starts": nearer["left"],
            "painted_right_starts": farther["right"]}


def _verify_support(machine, receipt, plate, center):
    cantilever = _cantilever()
    control = _preview(machine, receipt, plate, cantilever)
    enforced = _preview(machine, receipt, plate, cantilever, mode="support", by_slot={0: (12, 13)})
    # The automatic-support control paints a blocker on the bed-contact
    # faces where it cannot affect the overhang. Move that blocker to the
    # overhang without changing the automatic-support option or geometry.
    automatic = _preview(machine, receipt, plate, cantilever, mode="support", by_slot={1: (8, 9)}, auto_supports=True)
    blocked = _preview(machine, receipt, plate, cantilever, mode="support", by_slot={1: (12, 13)}, auto_supports=True)
    assert not control["feature_counts"].get("SUPPORT") and not blocked["feature_counts"].get("SUPPORT")
    samples = {}
    for label, preview in (("enforcer", enforced), ("automatic", automatic)):
        support_paths = [row for row in preview["segments"] if row[5] == "SUPPORT"]
        assert len(support_paths) > 100
        for x, y, x1, y1, z, *_ in support_paths:
            assert 0 < z <= 8.2 and all(
                center[0] - 5 <= px <= center[0] + 12 and abs(py - center[1]) <= 12
                for px, py in ((x, y), (x1, y1))
            ), (x, y, x1, y1, z)
        samples[f"{label}_support_moves"] = len(support_paths)
    for feature in ("WALL-OUTER", "WALL-INNER", "SKIN"):
        assert len({p["feature_counts"][feature] for p in (enforced, automatic, blocked, control)}) == 1
    return {**samples, "blocker_support_moves": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, required=True)
    args = parser.parse_args()
    if args.store.name != "cura-versions":
        parser.error("The store must be the cura-versions directory")
    combined_service.block_worker_outbound_connections()
    runtime, qualification = read_qualified_cura_version(args.store, VERSION)
    receipt = qualification["source_receipt_sha256"]
    result = {}
    with (patch.object(combined_service, "INSTALLER_UID", os.geteuid()),
          patch.object(worker, "ENGINE_STORE", args.store.parent)):
        for machine in MACHINES:
            plate = signed_cura_plate(runtime, VERSION, machine, receipt=receipt)
            assert plate.brush_qualified and plate.tools == 1 and not plate.centre_origin
            center = (plate.width / 2 + POSITION["x_mm"], plate.depth / 2 + POSITION["y_mm"])
            result[machine] = {"seam": _verify_seam(machine, receipt, plate, center),
                               "support": _verify_support(machine, receipt, plate, center)}
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
