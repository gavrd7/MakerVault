"""Official Snapmaker U1 prime tower relocation using existing native Orca worker.

A two-run spatial positive-extrusion comparison on the same source models.
This is not certification of U1 firmware toolchange or physical upload.
"""
import json
import re
import tempfile
from pathlib import Path

from .orca_runner import run_orca
from .runner import WorkerError
from .three_mf_validation import validate_worker_3mf
from .material_gcode_audit import (
    verify_k2_fixture_purge_tower_evidence, verify_two_object_tool_regions,
)

_WORD = re.compile(r"(?:^|\s)([XYE])([-+]?(?:\d+(?:\.\d*)?|\.\d+))(?=\s|$)")


def tower_extrusion_bounds(raw):
    """Observe only labelled, moving positive-E prime tower toolpaths."""
    x = y = e = 0.0
    absolute_xyz = absolute_e = True
    feature = ""
    points = []
    tower_positive_e = 0.0
    for line in raw.decode("utf-8").splitlines():
        code, _, comment = line.partition(";")
        comment = comment.strip().lower()
        if comment.startswith(("feature:", "type:")):
            feature = comment.split(":", 1)[1].strip()
        code = code.strip().upper()
        if not code:
            continue
        operation = code.split(None, 1)[0]
        if operation in ("G90", "G91"):
            absolute_xyz = operation == "G90"
            continue
        if operation in ("M82", "M83"):
            absolute_e = operation == "M82"
            continue
        if operation not in ("G0", "G00", "G1", "G01", "G92"):
            continue
        vals = {key: float(val) for key, val in _WORD.findall(code)}
        if operation == "G92":
            x, y, e = vals.get("X", x), vals.get("Y", y), vals.get("E", e)
            continue
        nx = (x + vals["X"] if not absolute_xyz else vals["X"]) if "X" in vals else x
        ny = (y + vals["Y"] if not absolute_xyz else vals["Y"]) if "Y" in vals else y
        extrusion = (vals["E"] if not absolute_e else vals["E"] - e) if "E" in vals else 0.0
        if "E" in vals and absolute_e:
            e = vals["E"]
        if (feature == "prime tower" and extrusion > 1e-6 and
                (nx != x or ny != y)):
            points.append((nx, ny))
            tower_positive_e += extrusion
        x, y = nx, ny
    if len(points) < 20:
        raise WorkerError("Native U1 generated no verifiable prime tower deposition.")
    return {"count": len(points), "positive_e_mm": round(tower_positive_e, 3),
            "bounds_mm": [round(v, 3) for v in (
                min(p[0] for p in points), min(p[1] for p in points),
                max(p[0] for p in points), max(p[1] for p in points))],
            "centroid_mm": [round(sum(p[i] for p in points) / len(points), 3)
                            for i in range(2)]}


def probe_native_prime_volume(binary, model, printer, filament, process):
    """A/B the native process prime_volume, preserving the official U1 machine.

    A volume slider must demonstrably change tower positive extrusion and
    retain BOTH model toolheads, not only produce different G-code comments.
    """
    if any(not isinstance(value, bytes) for value in
           (model, printer, filament, process)):
        raise WorkerError("Invalid U1 tower material fixture.")
    validate_worker_3mf(model, native_tool_count=2)
    original = json.loads(process)
    if not isinstance(original, dict):
        raise WorkerError("Invalid source-native U1 process.")
    readings = []
    for requested_mm3 in (15, 90):
        derived = {**original, "prime_volume": str(requested_mm3)}
        with tempfile.TemporaryDirectory(prefix="snapmaker-prime-volume-") as tmp:
            directory = Path(tmp)
            (directory / "input.3mf").write_bytes(model)
            (directory / "printer.json").write_bytes(printer)
            (directory / "filament.json").write_bytes(filament)
            (directory / "process.json").write_bytes(
                json.dumps(derived, separators=(",", ":")).encode())
            for tool in range(2):
                (directory / f"filament-{tool}.json").write_bytes(filament)
            result = run_orca(Path(binary), directory, timeout_seconds=180)
            gcode = Path(result["gcode_path"]).read_bytes()
            verify_two_object_tool_regions(gcode)
            verify_k2_fixture_purge_tower_evidence(gcode)
            readings.append(tower_extrusion_bounds(gcode))
    low, high = (item["positive_e_mm"] for item in readings)
    if not (high > low * 1.05 and high - low > 1):
        raise WorkerError("Native U1 prime_volume did not increase real prime tower deposition.")
    return {
        "engine": "snapmakerorca", "native_prime_volume_input_mm3": [15, 90],
        "native_tower_positive_e_mm": [low, high],
        "verified_native_prime_tower_volume": True,
        "printer_submission_verified": False,
    }


def probe_tower_relocation(binary, model, printer, filament, process):
    if (not isinstance(model, bytes) or not isinstance(process, bytes) or
            not isinstance(printer, bytes) or not isinstance(filament, bytes)):
        raise WorkerError("Invalid U1 tower fixture.")
    validate_worker_3mf(model, native_tool_count=2)
    try:
        source = json.loads(process)
    except (ValueError, UnicodeDecodeError):
        raise WorkerError("Invalid native U1 process.") from None
    if not isinstance(source, dict):
        raise WorkerError("Invalid native U1 process.")
    results = []
    for tx, ty in ((15, 15), (45, 25)):
        derived = {**source, "wipe_tower_x": [str(tx)], "wipe_tower_y": [str(ty)]}
        with tempfile.TemporaryDirectory(prefix="snapmaker-u1-tower-") as tmp:
            folder = Path(tmp)
            (folder / "input.3mf").write_bytes(model)
            (folder / "printer.json").write_bytes(printer)
            (folder / "process.json").write_bytes(
                json.dumps(derived, separators=(",", ":")).encode())
            (folder / "filament.json").write_bytes(filament)
            for tool in range(2):
                (folder / f"filament-{tool}.json").write_bytes(filament)
            result = run_orca(Path(binary), folder, timeout_seconds=180)
            raw = Path(result["gcode_path"]).read_bytes()
            verify_two_object_tool_regions(raw)
            verify_k2_fixture_purge_tower_evidence(raw)
            results.append(tower_extrusion_bounds(raw))
    a, b = (row["centroid_mm"] for row in results)
    delta = [round(b[i] - a[i], 3) for i in range(2)]
    if not (abs(delta[0] - 30) <= 2 and abs(delta[1] - 10) <= 2):
        raise WorkerError("Native U1 did not relocate positive-E prime tower paths.")
    return {"engine": "snapmakerorca", "verified_native_tower_delta_mm": delta,
            "tower_positive_e_moves": [row["count"] for row in results],
            "baseline_tower_bounds_mm": results[0]["bounds_mm"],
            "shifted_tower_bounds_mm": results[1]["bounds_mm"],
            "printer_submission_verified": False}
