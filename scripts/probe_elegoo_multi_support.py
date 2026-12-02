"""Official Elegoo native research for two independent source-painted support models.

The real CLI must deposit support under EACH independently assigned model's
horizontal source masks. This uses MakerVault's existing 3MF exporter,
per-model G-code auditor and original Elegoo profiles; it never modifies or
rebuilds the slicer or authorizes production multi-model paint.
"""
import argparse
import json
import tempfile
from pathlib import Path

from core.slicer_elegoo_support_enforcer_audit import audit_elegoo_support_enforcer
from core.slicer_plate_3mf import build_plate_3mf
from core.slicer_snapmaker_semantic_process import apply_semantic_modes
from scripts.build_snapmaker_semantic_fixture import make
from scripts.probe_elegoo_native import native_profiles
from slicer_worker.orca_runner import run_orca
from slicer_worker.three_mf_validation import validate_worker_3mf


def multi_support_project():
    _single, (original, mesh) = make(
        "support", preserve_native_placement=True,
        full_facet=True, return_source=True)
    source_models = [
        ({**original,
          "instance_id": f"elegoo-independent-support-{index}",
          "x_mm": position, "y_mm": 0}, mesh)
        for index, position in enumerate((-42, 42))
    ]
    project = build_plate_3mf(
        source_models, bed_width=220, bed_depth=220,
        preserve_native_object_placement=True)
    # Research-only reuse of the shared single-material grouped semantic
    # dialect. The default worker contract still rejects this combination.
    validate_worker_3mf(project, snapmaker_single_material=True)
    return project, source_models


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apprun", required=True, type=Path)
    parser.add_argument("--profiles", required=True, type=Path)
    args = parser.parse_args()
    profiles = native_profiles(args.profiles, "cc2")
    if str(profiles["printer"].get("support_mms")) != "1":
        parser.error("Expected original native Centauri Carbon 2 MMS printer")
    project, sources = multi_support_project()
    process = dict(profiles["process"])
    apply_semantic_modes(process, [item for item, _raw in sources], {"support_paint"})
    with tempfile.TemporaryDirectory(prefix="elegoo-independent-support-") as tmp:
        folder = Path(tmp)
        (folder / "input.3mf").write_bytes(project)
        # A dedicated, fixed-content marker exercises the exact multi-source
        # research dialect; no production request can set this worker marker.
        (folder / "elegoo-multi-support-research.marker").write_bytes(b"v1")
        for kind in ("printer", "filament", "process"):
            preset = process if kind == "process" else profiles[kind]
            (folder / (kind + ".json")).write_text(
                json.dumps(preset, separators=(",", ":")), encoding="utf-8")
        output = run_orca(
            args.apprun.resolve(strict=True), folder, timeout_seconds=180)
        gcode = Path(output["gcode_path"]).read_bytes()
    proofs = [
        audit_elegoo_support_enforcer(
            gcode, source, bed_width=220, bed_depth=220)
        for source in sources
    ]
    print(json.dumps({
        "engine": "elegooslicer",
        "official_version": "1.5.3.5",
        "independent_native_support_sources": len(sources),
        "source_local_support_proofs": proofs,
        "production_multimodel_support_enabled": False,
        "printer_submission_verified": False,
    }, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
