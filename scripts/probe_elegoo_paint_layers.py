"""Official binary test: source-local painted features with native variable layers."""
import argparse
import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from core.slicer_plate_3mf import build_plate_3mf
from core.slicer_snapmaker_semantic_process import apply_semantic_modes
from core.slicer_variable_layers import audit_native_positive_e_variable_layers
from core.slicer_elegoo_seam_offset import elegoo_seam_tool_offset
from core.slicer_elegoo_seam_audit import audit_elegoo_seam
from core.slicer_elegoo_fuzzy_audit import audit_elegoo_fuzzy_region
from core.slicer_elegoo_support_enforcer_audit import audit_elegoo_support_enforcer
from scripts.build_snapmaker_semantic_fixture import make
from scripts.probe_elegoo_native import native_profiles
from slicer_worker.orca_runner import run_orca
from slicer_worker.three_mf_validation import validate_worker_3mf

BED = dict(bed_width=220, bed_depth=220)
BANDS = [dict(from_mm=2, to_mm=8, layer_mm=.12),
         dict(from_mm=11, to_mm=17, layer_mm=.24)]
CHANNELS = dict(support="support_paint", seam="seam_paint",
                fuzzy="fuzzy_skin_paint")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--apprun", required=True, type=Path)
    p.add_argument("--profiles", required=True, type=Path)
    p.add_argument("--kind", required=True, choices=tuple(CHANNELS))
    args = p.parse_args()
    profiles = native_profiles(args.profiles, "cc2")
    _, (item, mesh) = make(
        args.kind, preserve_native_placement=True, full_facet=True,
        return_source=True, **({"seam_face": "back"} if args.kind == "seam" else {}))
    item = copy.deepcopy(item)
    item["variable_layer_profile"] = dict(version=1, bands=BANDS)
    source = (item, mesh)
    archive = build_plate_3mf([source], **BED, preserve_native_object_placement=True)
    validate_worker_3mf(archive, snapmaker_single_material=True)
    process = dict(profiles["process"])
    apply_semantic_modes(process, [item], {CHANNELS[args.kind]})
    with TemporaryDirectory(prefix="elegoo-semantic-layers-") as tmp:
        folder = Path(tmp)
        (folder / "elegoo-semantic-layer-research.marker").write_bytes(b"v1")
        (folder / "input.3mf").write_bytes(archive)
        for kind in ("printer", "process", "filament"):
            value = process if kind == "process" else profiles[kind]
            (folder / (kind + ".json")).write_text(
                json.dumps(value, separators=(",", ":")), encoding="utf-8")
        result = run_orca(args.apprun.resolve(strict=True), folder, timeout_seconds=180)
        gcode = Path(result["gcode_path"]).read_bytes()
    layer = audit_native_positive_e_variable_layers(gcode, BANDS)
    offset = elegoo_seam_tool_offset(profiles["printer"])
    if args.kind == "seam":
        paint = audit_elegoo_seam(gcode, source, **BED, nozzle_xy_offset=offset)
    elif args.kind == "fuzzy":
        paint = audit_elegoo_fuzzy_region(gcode, source, **BED, nozzle_xy_offset=offset)
    else:
        paint = audit_elegoo_support_enforcer(gcode, source, **BED)
    print(json.dumps(dict(kind=args.kind, native_layers=layer,
                          source_local_paint=paint, hardware_verified=False),
                     sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
