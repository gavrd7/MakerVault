"""Worker-only experimental CuraEngine offline STL runner.

This module is NOT exposed by service.py, engine_registry.py, or the web API.
A real deployment must first add an administrator-approved, digest-verified
CuraEngine binary and its matching Cura resource bundle to the worker store.

The isolated container provides the actual OS sandbox. This runner adds
bounded inputs, explicit settings scopes, a hard timeout and G-code checks.
"""
import hashlib
import math
import os
from pathlib import Path
import re
import signal
import subprocess

from .runner import (
    MAX_GCODE_BYTES, MAX_MODEL_BYTES, DEFAULT_TIMEOUT_SECONDS,
    MAX_NATIVE_SLICE_TIMEOUT_SECONDS, WorkerError, _output_path, _regular_file,
)
from .stl_validation import validate_stl, StlValidationError

_MODEL = re.compile(r"^(?:input|model_[1-9][0-9]?)\.stl$")
_DEFINITION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}\.def\.json$")
_SETTING = re.compile(r"^[a-z][a-z0-9_]{0,119}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
# A small, inspected subset for *offline basic-slice fixtures*. Do not turn
# this into a general user-facing settings escape hatch. Full Cura setting
# stacks and scripts require their own native validation and provenance.
_SIMPLE_SETTINGS = frozenset({
    "layer_height", "layer_height_0", "wall_line_count", "infill_sparse_density",
    "speed_print", "speed_travel", "material_print_temperature",
    "material_bed_temperature", "support_enable", "support_type",
    "adhesion_type", "machine_width", "machine_depth", "machine_height",
    "machine_center_is_zero", "machine_extruder_count",
    "material_diameter", "retraction_enable", "retraction_amount",
})


def _checked_literal(key, value):
    if not isinstance(key, str) or key not in _SIMPLE_SETTINGS or not _SETTING.fullmatch(key):
        raise WorkerError("Unsupported Cura offline setting.")
    if type(value) is bool:
        literal = "true" if value else "false"
    elif type(value) in (int, float) and math.isfinite(value):
        literal = str(value)
    elif type(value) is str and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", value):
        literal = value
    else:
        raise WorkerError("Cura offline setting value is not a bounded literal.")
    return key + "=" + literal


def _digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _regular_definition(resource_root, definition, expected_sha):
    if not isinstance(definition, str) or not _DEFINITION.fullmatch(definition):
        raise WorkerError("Invalid Cura definition identity.")
    if not isinstance(expected_sha, str) or not _SHA.fullmatch(expected_sha):
        raise WorkerError("Invalid Cura definition digest.")
    root = Path(resource_root)
    if not root.is_absolute() or root.is_symlink() or not root.is_dir():
        raise WorkerError("Cura definition bundle is unavailable.")
    resolved_root = root.resolve(strict=True)
    # Both the resource root and definitions directory must be managed by an
    # administrator. Reject symlinks even when the referenced bytes match.
    definitions = root / "definitions"
    candidate = definitions / definition
    if definitions.is_symlink() or candidate.is_symlink() or not candidate.is_file():
        raise WorkerError("Cura definition is missing or unsafe.")
    if not candidate.resolve(strict=True).is_relative_to(resolved_root):
        raise WorkerError("Cura definition escaped its resource root.")
    size = candidate.stat().st_size
    if not 0 < size <= 1024 * 1024 or _digest(candidate) != expected_sha:
        raise WorkerError("Cura definition digest mismatch.")
    return candidate


def cura_offline_command(binary, workdir, resource_root, *,
                         definition, definition_sha256, binary_sha256,
                         settings=None, extra_models=(), extruder_count=1):
    """Prepare a single-model fixture command; does not execute anything.

    The expected hashes must originate from the installed, reviewed worker
    release manifest, never the end-user payload.
    """
    binary = Path(binary)
    workdir = Path(workdir)
    if not binary.is_absolute() or binary.is_symlink() or not binary.is_file() or not os.access(binary, os.X_OK):
        raise WorkerError("Approved CuraEngine executable is unavailable.")
    if not isinstance(binary_sha256, str) or not _SHA.fullmatch(binary_sha256):
        raise WorkerError("Invalid CuraEngine executable digest.")
    if _digest(binary) != binary_sha256:
        raise WorkerError("CuraEngine executable digest mismatch.")
    if not workdir.is_absolute() or workdir.is_symlink() or not workdir.is_dir():
        raise WorkerError("Cura offline scratch directory is invalid.")
    model = _regular_file(workdir, "input.stl", MAX_MODEL_BYTES)
    try:
        validate_stl(model.read_bytes())
    except StlValidationError:
        raise WorkerError("Cura offline STL model is invalid.") from None
    if type(extruder_count) is not int or not 1 <= extruder_count <= 16:
        raise WorkerError("Invalid Cura extruder count.")
    if not isinstance(extra_models, (tuple, list)) or len(extra_models) > 11:
        raise WorkerError("Invalid Cura offline model list.")
    seen = {"input.stl"}
    validated_models = []
    for entry in extra_models:
        if (not isinstance(entry, (tuple, list)) or len(entry) != 2
                or type(entry[0]) is not str or not _MODEL.fullmatch(entry[0])
                or entry[0] in seen or type(entry[1]) is not int
                or not 0 <= entry[1] < extruder_count):
            raise WorkerError("Invalid Cura offline mesh assignment.")
        seen.add(entry[0])
        candidate = _regular_file(workdir, entry[0], MAX_MODEL_BYTES)
        try:
            validate_stl(candidate.read_bytes())
        except StlValidationError:
            raise WorkerError("Cura offline STL model is invalid.") from None
        validated_models.append((candidate, entry[1]))
    _output_path(workdir)
    definition_path = _regular_definition(resource_root, definition, definition_sha256)
    if settings is None:
        settings = {}
    if not isinstance(settings, dict) or len(settings) > len(_SIMPLE_SETTINGS):
        raise WorkerError("Cura offline settings are invalid.")
    if any(not isinstance(key, str) for key in settings):
        raise WorkerError("Invalid Cura offline setting key.")
    if "machine_extruder_count" in settings:
        if type(settings["machine_extruder_count"]) is not int or settings["machine_extruder_count"] != extruder_count:
            raise WorkerError("Cura machine extruder count does not match the fixture.")
    command = [str(binary), "slice", "-j", str(definition_path)]
    # Inherit Cura defaults from the checked machine definition; these
    # overrides are strictly literal and are not Cura/Uranium expressions.
    for key in sorted(settings):
        command.extend(("-s", _checked_literal(key, settings[key])))
    if extruder_count == 1:
        command.extend(("-l", str(model)))
    else:
        command.extend(("-e0", "-l", str(model)))
    for candidate, extruder in validated_models:
        command.extend(("-e" + str(extruder), "-l", str(candidate)))
    command.extend(("-o", str(workdir / "output.gcode")))
    return command


def run_cura_offline(binary, workdir, resource_root, *,
                     definition, definition_sha256, binary_sha256,
                     settings=None, extra_models=(), extruder_count=1,
                     timeout_seconds=DEFAULT_TIMEOUT_SECONDS):
    """Run only a manually provisioned, pinned CuraEngine offline fixture.

    The normal MakerVault authenticated service deliberately does not expose
    this yet. Physical printer submission is never performed.
    """
    if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= MAX_NATIVE_SLICE_TIMEOUT_SECONDS:
        raise WorkerError("Invalid CuraEngine timeout.")
    command = cura_offline_command(
        binary, workdir, resource_root, definition=definition,
        definition_sha256=definition_sha256, binary_sha256=binary_sha256,
        settings=settings, extra_models=extra_models, extruder_count=extruder_count,
    )
    scratch = Path(workdir)
    proc = None
    try:
        proc = subprocess.Popen(
            command, cwd=str(scratch),
            env={
                "HOME": str(scratch), "TMPDIR": str(scratch),
                "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
                "PATH": "/usr/bin:/bin",
                # CuraEngine resolves inherited definition IDs relative to
                # this administrator-provisioned, version-matched folder.
                "CURA_ENGINE_SEARCH_PATH": str(Path(resource_root) / "definitions"),
            },
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            proc.communicate(timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate()
            raise WorkerError("CuraEngine offline slice timed out.") from None
        if proc.returncode != 0:
            raise WorkerError("CuraEngine offline slice failed.")
        output = _regular_file(scratch, "output.gcode", MAX_GCODE_BYTES)
        with output.open("rb") as stream:
            head = stream.read(min(output.stat().st_size, 65536))
        if b"\x00" in head or not any(
            line.lstrip().startswith((b"G0 ", b"G1 ", b"G0\t", b"G1\t"))
            for line in head.splitlines()
        ):
            raise WorkerError("CuraEngine output does not resemble G-code.")
        return {
            "status": "completed",
            "gcode_path": str(output),
            "bytes": output.stat().st_size,
        }
    except OSError as exc:
        raise WorkerError("Could not launch the approved CuraEngine fixture.") from exc
