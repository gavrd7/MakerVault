"""Native Elegoo combined painting with independent production G-code audits."""
import argparse
import copy
import json
from pathlib import Path
import tempfile

from core.slicer_elegoo_fuzzy_audit import audit_elegoo_fuzzy_region
from core.slicer_elegoo_seam_audit import audit_elegoo_seam
from core.slicer_elegoo_seam_offset import elegoo_seam_tool_offset
from core.slicer_elegoo_support_enforcer_audit import audit_elegoo_support_enforcer
from core.slicer_material_gcode_audit import MaterialGcodeAuditError
from core.slicer_plate_3mf import build_plate_3mf
from core.slicer_snapmaker_semantic_process import apply_semantic_modes
from scripts.build_snapmaker_semantic_fixture import make
from core.slicer_plate_3mf import _triangles
from scripts.probe_elegoo_native import native_profiles
from slicer_worker.orca_runner import run_orca
from slicer_worker.three_mf_validation import validate_worker_3mf

BED = {"bed_width": 220, "bed_depth": 220}
MODES = {"support-fuzzy": ("support_paint", "fuzzy_skin_paint"),
         "seam-fuzzy": ("seam_paint", "fuzzy_skin_paint"),
         "support-seam": ("support_paint", "seam_paint"),
         "support-seam-fuzzy": ("support_paint", "seam_paint", "fuzzy_skin_paint")}


def combined_source(kind):
    if kind in ("support-seam", "support-seam-fuzzy"):
        _, (item, mesh) = make("support-fuzzy", preserve_native_placement=True,
                               full_facet=True, return_source=True)
        # The T-bracket source is centered in XY and starts at Z=0.
        # Paint the back wall, independently of the right underside support
        # mask and the existing front-wall fuzzy mask.
        triangles = list(_triangles(mesh))
        lower = [min(v[a] for tri in triangles for v in tri) for a in range(3)]
        upper = [max(v[a] for tri in triangles for v in tri) for a in range(3)]
        origin = ((lower[0]+upper[0])/2, (lower[1]+upper[1])/2, lower[2])
        patches = [{"face": i, "polygon": [[v[a]-origin[a] for a in range(3)] for v in tri]}
                   for i, tri in enumerate(triangles)
                   if all(abs(v[1]-upper[1]) < 1e-6 for v in tri)]
        if not patches:
            raise ValueError("No independent back-wall seam facets.")
        item["seam_paint"] = {"version": 2, "signature": item["support_paint"]["signature"],
                              "regions": [{"slot": 0, "patches": patches}]}
        if kind == "support-seam":
            item.pop("fuzzy_skin_paint")
        return item, mesh
    if kind == "support-fuzzy":
        return make(kind, preserve_native_placement=True, full_facet=True,
                    return_source=True)[1]
    _, (item, mesh) = make("seam", preserve_native_placement=True,
                           full_facet=True, seam_face="back", return_source=True)
    _, (fuzzy, other_mesh) = make("fuzzy", preserve_native_placement=True,
                                  full_facet=True, return_source=True)
    if mesh != other_mesh:
        raise ValueError("Native A/B source mesh differs.")
    item["fuzzy_skin_paint"] = fuzzy["fuzzy_skin_paint"]
    return item, mesh


def slice_case(runtime, presets, source, modes):
    sources = source if isinstance(source, list) else [source]
    grouped = len(sources) > 1
    project = build_plate_3mf(sources, **BED, preserve_native_object_placement=True)
    validate_worker_3mf(project, snapmaker_single_material=grouped)
    with tempfile.TemporaryDirectory(prefix="elegoo-combined-paint-") as tmp:
        folder = Path(tmp)
        (folder / "input.3mf").write_bytes(project)
        if grouped:
            # Offline-only reuse of the existing grouped native dialect.
            (folder / "snapmaker-runtime.marker").write_bytes(b"v1")
        for kind, original in presets.items():
            profile = dict(original)
            if kind == "process":
                apply_semantic_modes(profile, [item for item, _ in sources], set(modes))
            (folder / (kind + ".json")).write_text(
                json.dumps(profile, separators=(",", ":")), encoding="utf-8")
        result = run_orca(runtime, folder, timeout_seconds=180)
        return Path(result["gcode_path"]).read_bytes()


def audit_channel(channel, raw, source, offset):
    if channel == "support_paint":
        return audit_elegoo_support_enforcer(raw, source, **BED)
    if channel == "seam_paint":
        return audit_elegoo_seam(raw, source, **BED, nozzle_xy_offset=offset)
    if channel == "fuzzy_skin_paint":
        return audit_elegoo_fuzzy_region(raw, source, **BED, nozzle_xy_offset=offset)
    raise ValueError("Unknown combined native channel.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apprun", type=Path, required=True)
    parser.add_argument("--profiles", type=Path, required=True)
    parser.add_argument("--kind", choices=tuple(MODES), required=True)
    args = parser.parse_args()
    runtime = args.apprun.resolve(strict=True)
    presets = native_profiles(args.profiles, "cc2")
    offset = elegoo_seam_tool_offset(presets["printer"])
    source = combined_source(args.kind)
    modes = MODES[args.kind]
    cases, failures = {}, []
    for removed in (None, *modes):
        item = copy.deepcopy(source[0])
        if removed:
            item.pop(removed)
        name = removed or "combined"
        raw = slice_case(runtime, presets, (item, source[1]), modes)
        cases[name] = {}
        for channel in modes:
            try:
                proof = audit_channel(channel, raw, source, offset)
                cases[name][channel] = {"passed": True, "proof": proof}
                if removed == channel:
                    failures.append(name + ":control retained effect")
            except MaterialGcodeAuditError:
                cases[name][channel] = {"passed": False}
                if removed != channel:
                    failures.append(name + ":" + channel)
    print(json.dumps({"engine": "elegooslicer", "kind": args.kind,
                      "cases": cases, "failures": failures,
                      "printer_submission_verified": False}, sort_keys=True), flush=True)
    if failures:
        raise ValueError("Combined native paint failed independent A/B: " + ", ".join(failures))


if __name__ == "__main__":
    main()
