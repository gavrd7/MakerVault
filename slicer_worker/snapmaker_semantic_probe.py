"""Exact native U1 semantic surface A/B effect probe using MakerVault's worker.

The reference 3MF has IDENTICAL split and welded mesh triangles to the
painted case. Only the requested 3MF paint attribute is removed; a motion
difference therefore cannot be explained by differently tessellated source
geometry. Motion change is a diagnostic, NOT localized semantic proof.
"""
import hashlib
import io
import json
import re
import tempfile
import zipfile
from pathlib import Path

from .orca_runner import run_orca
from .runner import WorkerError
from .three_mf_validation import validate_worker_3mf

ATTRIBUTES = {"support": "paint_supports", "seam": "paint_seam",
              "fuzzy": "paint_fuzzy_skin"}
_MOVE = re.compile(rb"^(?:G0|G1|G2|G3|G00|G01|G02|G03)(?:\s|$)", re.I)


def remove_semantic_attribute(project, kind):
    if kind not in ATTRIBUTES:
        raise WorkerError("Unrecognized native paint semantic mode.")
    validate_worker_3mf(project)
    with zipfile.ZipFile(io.BytesIO(project)) as archive:
        files = [(item.filename, archive.read(item.filename))
                 for item in archive.infolist()]
    output = io.BytesIO()
    removed = 0
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED,
                         allowZip64=False) as archive:
        for name, raw in files:
            if name == "3D/3dmodel.model":
                # Preserve the upstream-compatible 3MF XML byte-for-byte,
                # apart from removing the one native triangle attribute.
                # Re-serialising the entire model changes namespace prefixes
                # and can select a different, failing fork import route.
                attribute = ATTRIBUTES[kind].encode("ascii")
                pattern = re.compile(rb'(?<=\s)' + attribute + rb'="[^"]*"')
                raw, removed = pattern.subn(b"", raw)
                if removed < 2:
                    raise WorkerError("Painted control lacked sufficient native triangles.")
            archive.writestr(name, raw)
    if removed < 2:
        raise WorkerError("Native painted 3MF has no substantial annotated faces.")
    reference = output.getvalue()
    validate_worker_3mf(reference)
    return reference, removed


def motion_summary(raw):
    moves = []
    for line in raw.splitlines():
        code = line.partition(b";")[0].strip().upper()
        if _MOVE.match(code):
            moves.append(code)
    if len(moves) < 50:
        raise WorkerError("Native U1 semantic fixture lacks real motion toolpaths.")
    return {"moves": len(moves),
            "motion_sha256": hashlib.sha256(b"\n".join(moves)).hexdigest()}


def native_semantic_spatial_evidence(raw):
    """Diagnostic only: localized moving-E outer walls on an unchanged U1 cube.

    Source cube has centre at X/Y=110, dimensions 20 mm, with painted
    source faces 4/5 facing bed Y=100. Only actual deposition counts; tool
    changes, tower paths, comments and retractions cannot qualify a feature.
    """
    import math
    words = re.compile(rb"(?:^|\\s)([XYZE])([-+]?(?:\\d+(?:\\.\\d*)?|\\.\\d+))(?=\\s|$)")
    xyz = {"X": None, "Y": None, "Z": None}
    e, xyz_absolute, e_absolute = 0.0, True, True
    role = ""
    short = [0, 0]
    starts = [0, 0]
    captured = set()
    for line in raw.splitlines():
        code, _, note = line.partition(b";")
        note = note.strip().lower()
        if note.startswith((b"feature:", b"type:")):
            role = note.split(b":", 1)[1].decode("ascii", "replace").strip()
        op = code.strip().upper().split(None, 1)
        if not op:
            continue
        command = op[0]
        if command in (b"G90", b"G91"):
            xyz_absolute = command == b"G90"
            continue
        if command in (b"M82", b"M83"):
            e_absolute = command == b"M82"
            continue
        if command not in (b"G0", b"G00", b"G1", b"G01", b"G92"):
            continue
        values = {k.decode(): float(v) for k, v in words.findall(code.upper())}
        if any(not math.isfinite(v) for v in values.values()):
            raise WorkerError("Invalid native U1 painted path coordinates.")
        if command == b"G92":
            for axis in xyz:
                if axis in values:
                    xyz[axis] = values[axis]
            e = values.get("E", e)
            continue
        old = xyz.copy()
        for axis in xyz:
            if axis in values:
                xyz[axis] = (values[axis] if xyz_absolute or old[axis] is None
                             else old[axis] + values[axis])
        if "E" not in values:
            continue
        delta = values["E"] - e if e_absolute else values["E"]
        e = values["E"] if e_absolute else e + values["E"]
        if (delta <= 1e-6 or command not in (b"G1", b"G01") or
                role not in ("outer wall", "external perimeter") or
                any(old[k] is None or xyz[k] is None for k in xyz)):
            continue
        if (not 2 < xyz["Z"] < 18 or
                not 99 <= xyz["X"] <= 121 or not 99 <= xyz["Y"] <= 121):
            continue
        length = math.hypot(xyz["X"] - old["X"], xyz["Y"] - old["Y"])
        if length <= 1e-6:
            continue
        ymid = (xyz["Y"] + old["Y"]) / 2
        side = 0 if 99 <= ymid < 101.5 else 1 if 118.5 < ymid <= 121 else None
        if side is None:
            continue
        if .01 <= length <= 1.25:
            short[side] += 1
        z = round(xyz["Z"], 3)
        if z not in captured:
            captured.add(z)
            starts[side] += 1
    return {"front_short_outer_e": short[0], "back_short_outer_e": short[1],
            "front_first_outer_layers": starts[0], "back_first_outer_layers": starts[1],
            "sampled_outer_layers": len(captured)}


def probe_semantic_effect(binary, model, printer, filament, process, kind):
    reference, annotated = remove_semantic_attribute(model, kind)
    if not all(isinstance(value, bytes)
               for value in (printer, filament, process)):
        raise WorkerError("Invalid pinned native semantic profiles.")
    original = json.loads(process)
    if not isinstance(original, dict):
        raise WorkerError("Invalid native U1 process.")
    if kind == "fuzzy":
        original.update({"fuzzy_skin": "none",
                         "fuzzy_skin_point_distance": "0.5",
                         "fuzzy_skin_thickness": "0.25"})
    elif kind == "support":
        original.update({"enable_support": "1",
                         "support_type": "normal(auto)"})
    summaries = []
    spatial = []
    for blob in (reference, model):
        with tempfile.TemporaryDirectory(prefix="snapmaker-u1-semantic-") as tmp:
            directory = Path(tmp)
            (directory / "input.3mf").write_bytes(blob)
            (directory / "printer.json").write_bytes(printer)
            (directory / "filament.json").write_bytes(filament)
            (directory / "process.json").write_bytes(
                json.dumps(original, separators=(",", ":")).encode())
            result = run_orca(Path(binary), directory, timeout_seconds=180)
            output = Path(result["gcode_path"]).read_bytes()
            summaries.append(motion_summary(output))
            spatial.append(native_semantic_spatial_evidence(output))
    print(json.dumps({"snapmaker_semantic_spatial_reference": spatial[0],
                      "snapmaker_semantic_spatial_painted": spatial[1],
                      "native_semantic_mode": kind}, sort_keys=True), flush=True)
    changed = summaries[0]["motion_sha256"] != summaries[1]["motion_sha256"]
    if not changed:
        raise WorkerError("Native U1 did not change motion commands in response to " +
                          kind + " facet painting.")
    return {"engine": "snapmakerorca", "native_semantic_mode": kind,
            "annotated_facets": annotated, "source_geometry_controlled": True,
            "reference_moving_commands": summaries[0]["moves"],
            "painted_moving_commands": summaries[1]["moves"],
            "native_motion_changed": True,
            "reference_spatial_evidence": spatial[0],
            "painted_spatial_evidence": spatial[1],
            "localized_effect_verified": False,
            "printer_submission_verified": False}
