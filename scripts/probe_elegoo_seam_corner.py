"""Find a genuine native left seam using *only* upstream 3MF facet enforcers.

Experiments keep original STL geometry, official unchanged v1.5.3.5 AppRun,
physical printer offset and standard MakerVault source-matching paint. Native
left-face enforcers alone yield x=119.79 instead of x=100.21; try tiny
adjacent-face enforcer strips so upstream candidate search can choose the
shared left edge. Every result is audited against the ORIGINAL requested
left face, not the extra narrow research mask.
"""
import argparse
import json
from pathlib import Path
import tempfile

from scripts.probe_elegoo_native import native_profiles
from scripts.build_snapmaker_semantic_fixture import make
from core.slicer_plate_3mf import build_plate_3mf, _triangles
from core.slicer_elegoo_seam_offset import elegoo_seam_tool_offset
from core.slicer_snapmaker_seam_audit import audit_snapmaker_seam
from slicer_worker.orca_runner import run_orca
from slicer_worker.snapmaker_semantic_probe import _native_cube_seam_starts


def _left_strip(poly, limit):
    """Sutherland-Hodgman clipping to STL-local X <= left+strip_width."""
    out = list(poly)
    clipped = []
    for previous, current in zip(out[-1:] + out[:-1], out):
        inside_before = previous[0] <= limit + 1e-7
        inside_now = current[0] <= limit + 1e-7
        if inside_before != inside_now:
            t = (limit - previous[0]) / (current[0] - previous[0])
            clipped.append(tuple(
                previous[i] + t * (current[i] - previous[i])
                for i in range(3)))
        if inside_now:
            clipped.append(tuple(current))
    # MakerVault's V2 colour/semantic paint validator requires JSON-style
    # vertex lists, not tuples (the 3MF exporter checks exact types).
    return [list(vertex) for vertex in clipped] if len(clipped) >= 3 else []


def _source_case(face, width, include_left):
    _, (original, mesh) = make(
        "seam", preserve_native_placement=True,
        full_facet=True, seam_face="left", return_source=True)
    source = (original, mesh)
    triangles = list(_triangles(mesh))
    low = [min(point[k] for tri in triangles for point in tri) for k in range(3)]
    high = [max(point[k] for tri in triangles for point in tri) for k in range(3)]
    origin = ((low[0] + high[0]) / 2, (low[1] + high[1]) / 2, low[2])
    left_limit = low[0] - origin[0] + width
    strips = []
    for idx in ((8, 9) if face == "back" else (4, 5)
                if face == "front" else (4, 5, 8, 9)):
        tri = triangles[idx]
        local = [tuple(p[k] - origin[k] for k in range(3)) for p in tri]
        patch = _left_strip(local, left_limit)
        if patch:
            strips.append({"face": idx, "polygon": patch})
    if not strips:
        raise ValueError("Experiment has no narrow adjacent-face paint.")
    original_patches = original["seam_paint"]["regions"][0]["patches"]
    item = dict(original)
    item["seam_paint"] = {
        **original["seam_paint"],
        "regions": [{"slot": 0,
                     "patches": (original_patches if include_left else []) + strips}]}
    model = build_plate_3mf(
        [(item, mesh)], bed_width=220, bed_depth=220,
        preserve_native_object_placement=True)
    return model, source


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apprun", type=Path, required=True)
    parser.add_argument("--profiles", type=Path, required=True)
    args = parser.parse_args()
    originals = native_profiles(args.profiles, "cc2")
    nozzle_offset = elegoo_seam_tool_offset(originals["printer"])
    evidence = {}
    for face, width, include_left, algorithm in (
        ("back", .5, True, "random"),
        ("back", 2.0, True, "random"),
        ("front", .5, True, "random"),
        ("front", 2.0, True, "random"),
        ("both", .5, True, "random"),
        ("both", 2.0, True, "random"),
        ("back", 2.0, False, "random"),
        ("back", 2.0, False, "aligned"),
        ("both", 2.0, False, "aligned"),
        ("both", 2.0, True, "aligned"),
    ):
        name = f"{face}:{width}:{'left+strip' if include_left else 'strip-only'}:{algorithm}"
        try:
            model, original_source = _source_case(face, width, include_left)
            with tempfile.TemporaryDirectory(prefix="elegoo-left-corner-") as tmp:
                directory = Path(tmp)
                (directory / "input.3mf").write_bytes(model)
                for kind in ("printer", "filament", "process"):
                    native = dict(originals[kind])
                    if kind == "process":
                        native["seam_position"] = algorithm
                    (directory / (kind + ".json")).write_text(
                        json.dumps(native, separators=(",", ":")), encoding="utf-8")
                output = run_orca(
                    args.apprun.resolve(strict=True), directory,
                    timeout_seconds=180)
                gcode = Path(output["gcode_path"]).read_bytes()
                evidence[name] = {
                    "native_seam_count": _native_cube_seam_starts(gcode),
                    "original_left_source": audit_snapmaker_seam(
                        gcode, original_source,
                        bed_width=220, bed_depth=220,
                        nozzle_xy_offset=nozzle_offset,
                        first_extrusion_start=True,
                        research_diagnostics=True)}
                evidence[name]["passed"] = evidence[name][
                    "original_left_source"]["native_seam_qualified"]
        except Exception as exc:
            evidence[name] = {
                "passed": False,
                "error_type": type(exc).__name__,
                "error": str(exc)[:180]}
    print(json.dumps({
        "engine": "elegooslicer", "version": "1.5.3.5",
        "native_left_corner_facets": evidence,
        "printer_submission_verified": False}, sort_keys=True), flush=True)
    if not any(item["passed"] for item in evidence.values()):
        raise ValueError(
            "Left seam remains unsupported by native adjacent-corner facet research.")


if __name__ == "__main__":
    main()
