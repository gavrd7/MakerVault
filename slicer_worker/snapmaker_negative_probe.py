"""Real Snapmaker Orca native negative-volume candidate, never a production permission.

Execute the unmodified official fork through MakerVault's existing Orca
runner, structurally validate the 3MF project, then require the same
positive-E subtraction auditor used by the isolated worker.
"""
import json
import shutil
import tempfile
import uuid
from pathlib import Path

from .orca_runner import run_orca
from .modifier_gcode_audit import audit_modifier_positive_e
from .modifier_acceptance_probe import regional_extrusion
from .three_mf_validation import validate_worker_3mf
from .runner import WorkerError


def probe_negative_volume(binary, printer, filament, process):
    # This is a CI-only fixture module: backend is an application package,
    # not part of the isolated worker's import roots. Mirror the existing
    # scripts/build_native_modifier_fixture.py test bootstrap.
    import sys
    backend_root = Path(__file__).resolve().parents[1] / "backend"
    if str(backend_root) not in sys.path:
        sys.path.insert(0, str(backend_root))
    from core.slicer_modifier_3mf import export_modifier_3mf_fixture
    from core.slicer_plate_3mf import build_plate_3mf
    from scripts.build_slicer_multimodel_fixture import cube_fixture_stl

    # The native default is sparse infill; the uncut baseline can legitimately
    # have no paths through a small central 3D region. Raise infill to 100%
    # only for this disposable acceptance comparison so the control *must*
    # deposit material in the intended subtractive interior.
    try:
        process_config = json.loads(process)
    except (ValueError, TypeError, UnicodeDecodeError) as exc:
        raise WorkerError("Invalid native Snapmaker test process.") from exc
    if not isinstance(process_config, dict):
        raise WorkerError("Invalid native Snapmaker test process object.")
    process_config["sparse_infill_density"] = "100%"
    process = json.dumps(process_config, separators=(",", ":")).encode("utf-8")
    source = cube_fixture_stl(30.0)
    parent = {"instance_id": "snapmaker-negative-fixture",
              "x_mm": 0, "y_mm": 0, "z_mm": 0, "rotation_deg": 0,
              "scale_percent": 100, "rotation_xyz_deg": [0, 0],
              "scale_xyz_percent": [100, 100, 100]}
    cutter = {"id": str(uuid.uuid5(uuid.NAMESPACE_DNS, "makervault-snapmaker-u1-negative")),
              "shape": "box", "kind": "negative", "width_mm": 16,
              "depth_mm": 16, "height_mm": 12, "x_mm": 0, "y_mm": 0,
              "z_mm": 15, "settings": {}, "coordinate_space": "world",
              "rotation_xyz_deg": [0, 0, 0], "scale_xyz_percent": [100, 100, 100]}
    baseline = build_plate_3mf([(parent, source)], bed_width=220, bed_depth=220)
    negative = export_modifier_3mf_fixture([
        ({**parent, "modifier_volumes": [cutter]}, source)
    ], bed_width=220, bed_depth=220)
    validate_worker_3mf(baseline)
    validate_worker_3mf(negative, allow_native_modifier_fixture=True)
    results = {}
    baseline_gcode = None
    for name, project in (("baseline", baseline), ("negative", negative)):
        with tempfile.TemporaryDirectory(prefix="snapmaker-negative-native-") as tmp:
            root = Path(tmp)
            (root / "input.3mf").write_bytes(project)
            for kind, raw in (("printer", printer), ("filament", filament), ("process", process)):
                (root / (kind + ".json")).write_bytes(raw)
            if name == "negative":
                (root / "native-modifier-project.marker").write_text("v1")
            outcome = run_orca(Path(binary), root, timeout_seconds=180)
            if outcome.get("status") != "completed":
                raise WorkerError("Snapmaker native negative fixture did not slice.")
            raw = (root / "output.gcode").read_bytes()
            if name == "negative":
                results["subtraction_audit"] = audit_modifier_positive_e(
                    raw, project, "snapmakerorca")
            else:
                baseline_gcode = raw
            results[name] = regional_extrusion(raw)
    # A removed volume creates perimeter walls along its new cavity edges,
    # so *total* deposition in a broad Z band can INCREASE. Comparing total
    # extrusion is not an appropriate proof of real subtraction.
    # Instead, the exact same strict interior audit must reject the original
    # uncut model, while accepting the modified output above. This proves
    # the absent interior is the result of the requested cutter and not an
    # empty/no-infill baseline or a metadata-only 3MF change.
    try:
        audit_modifier_positive_e(baseline_gcode, negative, "snapmakerorca")
    except WorkerError as exc:
        if str(exc) != "Generated G-code deposits material inside a requested negative volume.":
            raise
    else:
        raise WorkerError(
            "Unmodified baseline had no positive-E deposition in the negative-volume interior.")
    initial = results["baseline"]["totals"]["changed"]
    after = results["negative"]["totals"]["changed"]
    return {"status": "passed", "engine": "snapmakerorca",
            "affected_band_extrusion_ratio": round(after / initial, 3) if initial else None,
            "baseline_interior_deposition_proven": True,
            "negative_volume_count": results["subtraction_audit"]["negative_volume_count"],
            "note": "Unmodified official native binary offline G-code only; printer and feature gates unchanged."}
