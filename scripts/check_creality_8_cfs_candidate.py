"""Offline Creality 8.0 candidate CFS audit, not production admission.

Build the previously qualified 7.3.3 stock geometry and settings using the
candidate's bundled profiles. Retag only the three version metadata fields
for the direct 8.0 native CLI. Independently apply the existing strict stock
spatial, extrusion, purge and tool-mapping audits without changing the runtime
registry, worker validator, or supported feature matrix.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import zipfile

from check_creality_four_material_plate import (
    candidate, COLOURS, CENTRES, SIZE, verify, fixture_sources, load_profiles,
    audit_expanded_creality_output, audit_creality_assigned_parts,
)
from core.slicer_creality_release_gate import CrealityCfsGateError
from core.slicer_creality_bounds import inspect_creality_extrusion_bounds
from core.slicer_creality_qualification import is_expanded_creality_version
from slicer_worker.headless_env import slicing_environment


def retag(candidate_archive):
    """Change only generated, known metadata fields, never an uploaded file."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(candidate_archive)) as original, zipfile.ZipFile(
            buffer, "w", compression=zipfile.ZIP_DEFLATED) as updated:
        for name in original.namelist():
            content = original.read(name)
            if name == "Metadata/project_settings.config":
                data = json.loads(content)
                if data["version"] != "7.3.3":
                    raise RuntimeError("Unexpected stock fixture version metadata.")
                data["version"] = "8.0.0"
                content = json.dumps(data).encode()
            elif name in ("3D/3dmodel.model", "Metadata/creality.config"):
                old = b"Creality_Print V7.3.3" if name == "3D/3dmodel.model" else b'value="7.3.3"'
                new = old.replace(b"7.3.3", b"8.0.0")
                if content.count(old) != 1:
                    raise RuntimeError("Unexpected stock fixture version identity.")
                content = content.replace(old, new)
            updated.writestr(name, content)
    return buffer.getvalue()


def direct_cli(binary, project):
    with TemporaryDirectory(prefix="creality8-cfs-candidate-") as directory:
        root = Path(directory)
        inp, out = root / "input.3mf", root / "output"
        inp.write_bytes(project)
        result = subprocess.run(
            [str(binary), "--cli", "--slice", "0", "--outputdir", str(out),
             "--need-gcode-file", str(inp)], cwd=root, env=slicing_environment(root),
            capture_output=True, timeout=120)
        if result.returncode:
            raise RuntimeError(f"Candidate native CFS CLI exited {result.returncode}.")
        paths = list(out.rglob("*.gcode"))
        if len(paths) != 1:
            raise RuntimeError("Expected one candidate CFS G-code output.")
        return paths[0].read_bytes()


def check(binary, model, count):
    legacy = model == "K2"
    size = 260 if legacy else SIZE
    if count == 4:
        centres = ((70, 70), (180, 70), (70, 165), (145, 165)) if legacy else CENTRES
        colours = COLOURS
    else:
        centres = (tuple((50 + 45 * (i % 4), min(45 + 44 * (i // 4), 159))
                         for i in range(count)) if legacy else
                   tuple((85 + 60 * (i % 4), 60 + 57 * (i // 4)) for i in range(count)))
        colours = tuple("#%02X%02X%02X" % (i * 11 + 13, (i * 41 + 14) % 255, (i * 75 + 29) % 255)
                        for i in range(count))
    raw = direct_cli(binary, retag(candidate(
        binary, model, size, centres, colours, version="7.3.3", legacy_fixture=legacy)))
    tools = tuple(range(count))
    verify(raw, centres, colours, tools)
    machine, _, _ = load_profiles(binary.parent / "resources/profiles/Creality", model)
    try:
        purge, bounds = audit_expanded_creality_output(
            raw, machine, version="7.3.3", count=count, width=size, depth=size)
    except CrealityCfsGateError as exc:
        # Diagnostic only: 8.0 can insert a progress marker at the stock
        # prime routine boundary. Preserve raw G-code and the failing gate.
        # Compare only a scratch copy, after verifying the exact bounded
        # non-motion M73 and unchanged six expected startup strokes.
        if str(exc) == "Expanded Creality startup extrusion did not match the stock prime routine.":
            bounds = inspect_creality_extrusion_bounds(raw.decode(), width=size, depth=size)
            lines = raw.splitlines(keepends=True)
            if bounds["startup_outside"] == 6 and bounds["toolpath_outside"] == 0:
                first = bounds["outside_samples"][0][0]
                at = first - 2
                if (at > 0 and at + 1 < len(lines)
                        and re.fullmatch(rb"M73 P(?:100|[0-9]{1,2}) R[0-9]{1,6}", lines[at].strip())
                        and b" ".join(lines[at-1].split()) == b"G1 Z0.3 F1200"
                        and re.fullmatch(rb"G1 X[0-9]+ E9 F840", b" ".join(lines[at+1].split()))):
                    diagnostic = b"".join(lines[:at] + lines[at+1:])
                    audit_expanded_creality_output(
                        diagnostic, machine, version="7.3.3", count=count, width=size, depth=size)
                    audit_creality_assigned_parts(
                        raw, fixture_sources(size, centres), tools, width=size, depth=size)
                    print(f"DIAGNOSTIC {model} {count}: bounded M73 marker alone changes strict signature; "
                          "all six stock strokes and source/tool audit match. Raw gate remains failed.", flush=True)
        raise
    sources = fixture_sources(size, centres)
    audit_creality_assigned_parts(raw, sources, tools, width=size, depth=size)
    try:
        audit_creality_assigned_parts(raw, sources, (tools[1], tools[0], *tools[2:]), width=size, depth=size)
    except CrealityCfsGateError:
        pass
    else:
        raise RuntimeError("Swapped candidate tool mapping unexpectedly passed.")
    print(f"8.0.0.7764 {model} {count} tools: {len(raw)} bytes; "
          f"stock startup strokes {bounds['startup_outside']}; model/tower outside {bounds['toolpath_outside']}; "
          f"purge {purge}", flush=True)


def main(binary, counts):
    if is_expanded_creality_version("8.0.0"):
        raise RuntimeError("Candidate unexpectedly present in deployed qualification matrix.")
    for path, digest in ((binary, "b5038d0cdf458dfb847f210cae8c8d957999c4454c50991da62bd4aad1ee29d4"),
                         (binary.parent / "bin/CrealityPrint", "3676f37102798ccce0e3799909691dea8961f91b7db95e41271a2fdbe1810b1d")):
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise RuntimeError("Unexpected candidate executable identity.")
    failures = []
    for model in ("K2", "K2 Plus"):
        for count in counts:
            try:
                check(binary, model, count)
            except (RuntimeError, CrealityCfsGateError) as exc:
                print(f"FAILED {model} {count} tools: {exc}", flush=True)
                failures.append((model, count))
    if failures:
        raise RuntimeError(f"Unqualified candidate model/count combinations: {failures}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--all-counts", action="store_true")
    args = parser.parse_args()
    main(args.binary.resolve(strict=True), range(3, 17) if args.all_counts else (4, 16))
