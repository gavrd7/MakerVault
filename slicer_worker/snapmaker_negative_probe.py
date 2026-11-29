"""Real Snapmaker Orca native negative-volume candidate, never a production permission.

Execute the unmodified official fork through MakerVault's existing Orca
runner, structurally validate the 3MF project, then require the same
positive-E subtraction auditor used by the isolated worker.
"""
import json
import tempfile
import uuid
from pathlib import Path

from .orca_runner import run_orca
from .modifier_gcode_audit import audit_modifier_positive_e
from .modifier_acceptance_probe import regional_extrusion
from .three_mf_validation import validate_worker_3mf
from .runner import WorkerError



def _crosses_core(x, y, nx, ny, *, centre=(110, 110), radius=5):
    """Clip a planar segment against the open cutter core.

    Long infill lines may cross the cavity even if both endpoints and the
    midpoint are outside it. Tangencies alone do not deposit inside it.
    """
    lo, hi = 0.0, 1.0
    for start, end, axis_centre in ((x, nx, centre[0]), (y, ny, centre[1])):
        lower, upper = axis_centre - radius, axis_centre + radius
        delta = end - start
        if abs(delta) < 1e-12:
            if not lower < start < upper:
                return False
            continue
        a, b = sorted(((lower - start) / delta, (upper - start) / delta))
        lo, hi = max(lo, a), min(hi, b)
        if hi - lo <= 1e-9:
            return False
    return hi - lo > 1e-9


def fixture_core_positive_e_paths(gcode, diagnostics=None, *, shape="box", offset_x=0, core_radius=None):
    """Count actual native extrusion deep within the fixed cutter interior.

    This independent acceptance check does not reuse the 3MF section mesh,
    so incorrect, empty or mirrored cutter metadata cannot prove subtraction.
    Test fixture cube is centred at (110, 110); the 16 mm cutter occupies
    XY (102..118), Z (9..21), with a 3 mm interior safety inset.
    """
    # Sample strictly inside the solid portion of the actual cutter. A
    # torus has a hole on its axis, and a cone narrows toward its top.
    centre = (110 + offset_x + (4.8 if shape == "torus" else 0), 110)
    radius = 1 if shape in {"torus", "cone"} else 3 if shape == "sphere" else 5
    if core_radius is not None:
        radius = core_radius
    from .modifier_acceptance_probe import _COMMAND, _WORDS
    x = y = z = e = 0.0
    relative_xyz = relative_e = False
    matches = 0
    planar = band = 0
    bounds = [float('inf'), float('inf'), float('-inf'), float('-inf')]
    for raw in gcode.decode("utf-8").splitlines():
        code = raw.partition(";")[0].strip().upper()
        cmd = _COMMAND.match(code)
        if cmd is None:
            continue
        op = cmd.group(1)
        if op in ("M82", "M83"):
            relative_e = op == "M83"
            continue
        if op in ("G90", "G91"):
            relative_xyz = op == "G91"
            continue
        words = {key: float(value) for key, value in _WORDS.findall(code)}
        if op == "G92":
            x, y, z, e = (words.get("X", x), words.get("Y", y),
                           words.get("Z", z), words.get("E", e))
            continue
        nx = x + words["X"] if relative_xyz and "X" in words else words.get("X", x)
        ny = y + words["Y"] if relative_xyz and "Y" in words else words.get("Y", y)
        nz = z + words["Z"] if relative_xyz and "Z" in words else words.get("Z", z)
        extruded = 0.0
        if "E" in words:
            extruded = words["E"] if relative_e else words["E"] - e
            if not relative_e:
                e = words["E"]
        if (op in ("G1", "G01") and extruded > 0 and
                (nx != x or ny != y) and abs(nz - z) < 1e-6):
            planar += 1
            bounds[0] = min(bounds[0], x, nx)
            bounds[1] = min(bounds[1], y, ny)
            bounds[2] = max(bounds[2], x, nx)
            bounds[3] = max(bounds[3], y, ny)
            if 12 < nz < 18:
                band += 1
                if _crosses_core(x, y, nx, ny, centre=centre, radius=radius):
                    matches += 1
        x, y, z = nx, ny, nz
    if diagnostics is not None:
        diagnostics.update({
            "all_planar_moves": planar,
            "z_12_18_planar_moves": band,
            "xy_deposition_bounds_mm": (
                [round(v, 2) for v in bounds] if planar else None),
            "core_crossing_moves": matches,
        })
    return matches


def probe_negative_volume(binary, printer, filament, process, *, shape="box"):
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
              "scale_xyz_percent": [100, 100, 100],
              "process_overrides": {"wall_loops": 2}}
    cutter = {"id": str(uuid.uuid5(uuid.NAMESPACE_DNS, "makervault-snapmaker-u1-negative")),
              "shape": shape, "kind": "negative", "width_mm": 16,
              "depth_mm": 16, "height_mm": 12, "x_mm": 0, "y_mm": 0,
              "z_mm": 15, "settings": {}, "coordinate_space": "world",
              "rotation_xyz_deg": [0, 0, 0], "scale_xyz_percent": [100, 100, 100]}
    baseline = build_plate_3mf([(parent, source)], bed_width=220, bed_depth=220)
    cutters = [cutter]
    if shape == "cylinder":
        # Two non-overlapping cavities with independent identities and occupied controls.
        cutters = [{**cutter, "id": str(uuid.uuid5(uuid.NAMESPACE_DNS, f"u1-cut-{x}")),
                    "width_mm": 9, "depth_mm": 10, "x_mm": x} for x in (-7, 7)]
    negative = export_modifier_3mf_fixture([
        ({**parent, "modifier_volumes": cutters}, source)
    ], bed_width=220, bed_depth=220)
    validate_worker_3mf(baseline)
    validate_worker_3mf(negative, allow_native_modifier_fixture=True)
    results = {}
    baseline_gcode = negative_gcode = None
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
                negative_gcode = raw
                results["subtraction_audit"] = audit_modifier_positive_e(
                    raw, project, "snapmakerorca")
            else:
                baseline_gcode = raw
            results[name] = regional_extrusion(raw)
    # Compare known fixed-core actual extrusion, not total regional infill:
    # a cavity adds legitimate walls and may increase its enclosing Z band's
    # overall filament use. Native 3MF metadata alone cannot satisfy this.
    baseline_diagnostics, negative_diagnostics = {}, {}
    baseline_core = negative_core = 0
    for volume in cutters:
        options = {"shape": shape, "offset_x": volume["x_mm"],
                   "core_radius": 2 if len(cutters) > 1 else None}
        before = fixture_core_positive_e_paths(baseline_gcode, baseline_diagnostics, **options)
        after_cut = fixture_core_positive_e_paths(negative_gcode, negative_diagnostics, **options)
        if before < 20 or after_cut:
            raise WorkerError("Native U1 cutter failed its independent occupied-core comparison.")
        baseline_core += before
        negative_core += after_cut
    if results["subtraction_audit"]["negative_volume_count"] != len(cutters):
        raise WorkerError("U1 subtraction audit omitted a cutter.")
    initial = results["baseline"]["totals"]["changed"]
    after = results["negative"]["totals"]["changed"]
    return {"status": "passed", "engine": "snapmakerorca",
            "affected_band_extrusion_ratio": round(after / initial, 3) if initial else None,
            "baseline_interior_deposition_proven": True,
            "baseline_core_moves": baseline_core,
            "negative_core_moves": negative_core,
            "negative_volume_count": results["subtraction_audit"]["negative_volume_count"],
            "note": "Unmodified official native binary offline G-code only; printer and feature gates unchanged."}
