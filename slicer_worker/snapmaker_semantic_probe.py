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
                pattern = re.compile(rb'(?<=\\s)' + attribute + rb'="[^"]*"')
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
    for blob in (reference, model):
        with tempfile.TemporaryDirectory(prefix="snapmaker-u1-semantic-") as tmp:
            directory = Path(tmp)
            (directory / "input.3mf").write_bytes(blob)
            (directory / "printer.json").write_bytes(printer)
            (directory / "filament.json").write_bytes(filament)
            (directory / "process.json").write_bytes(
                json.dumps(original, separators=(",", ":")).encode())
            result = run_orca(Path(binary), directory, timeout_seconds=180)
            summaries.append(motion_summary(
                Path(result["gcode_path"]).read_bytes()))
    changed = summaries[0]["motion_sha256"] != summaries[1]["motion_sha256"]
    if not changed:
        raise WorkerError("Native U1 did not change motion commands in response to " +
                          kind + " facet painting.")
    return {"engine": "snapmakerorca", "native_semantic_mode": kind,
            "annotated_facets": annotated, "source_geometry_controlled": True,
            "reference_moving_commands": summaries[0]["moves"],
            "painted_moving_commands": summaries[1]["moves"],
            "native_motion_changed": True,
            "localized_effect_verified": False,
            "printer_submission_verified": False}
