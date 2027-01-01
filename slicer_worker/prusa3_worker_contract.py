"""Prusa 3 reviewed stock JSON contract for the existing isolated HTTP worker.

The exact source receipt was independently verified in Actions 53170919815
and 53178227173. This identifies review bytes, NOT a release download or
permission to admit a new version. The active installer-owned store must
already select this exact version. The browser never supplies receipt data.
"""
import base64
import json
import os
from pathlib import Path
import signal
import subprocess
import time
import uuid

from .prusa3_candidate_identity import CandidateReceipt
from .prusa3_candidate_staging import reviewed_prusa3_exec_prefix
from .prusa3_stock_profiles import parse_stock_slice_request, read_native_json, run_stock_slice
from .prusa_gcode_audit import audit_prusa_positive_e
from .resource_budget import model_input_budget, gcode_output_budget
from .runner import DEFAULT_TIMEOUT_SECONDS, MAX_NATIVE_SLICE_TIMEOUT_SECONDS, WorkerError
from .stl_validation import validate_stl

REVIEWED = CandidateReceipt.parse({
    "version": "3.0.0-beta1",
    "source_commit": "e45e1e9d08781ef3aac1bfaed6af4be1e14b23fb",
    "recipe_commit": "5bc156ff320708c09ec622edd8c48527050b9aa6",
    "runtime_commit": "18d6cb3c63a9e3578f1ae8607f67c8889bce00df7d7b57b60b282a9947a3bc1a",
    "sdk_commit": "a85a0c893626c65b93e03268a8e869fc179315687d179f8d6807660f1cadc23f",
    "recipe_patch_sha256": "63f8687422653e865db84b55bc5a8ea029e6dca7a21a17f2b37e6fca266f3578",
    "binary_sha256": "c5fbf870c5f3d2af5d395681ad0344eacc2b366b521a646474852104e460205e",
    "loader_sha256": "87019dc07e5a5de97f4a39872e5168698605b5c6c38dff8210983ca910a259c4",
    "archive_sha256": "6213d07863a19821557e734b7a17a1fed7d82037f191258782ca30d48f8aa82a",
    "archive_size": 551512942,
})


def decode_prusa3_job(payload):
    required = {"job_id", "engine", "engine_version", "model", "model_format", "prusa3_stock"}
    if (not isinstance(payload, dict) or not required.issubset(payload)
            or set(payload) - required - {"slice_timeout_seconds"}
            or payload["engine"] != "prusaslicer" or payload["engine_version"] != REVIEWED.version
            or payload["model_format"] != "stl"):
        raise WorkerError("Prusa 3 requires a supported stock STL request.")
    try:
        uuid.UUID(str(payload["job_id"]))
        parse_stock_slice_request(payload["prusa3_stock"])
    except (TypeError, ValueError):
        raise WorkerError("Invalid Prusa 3 stock request.") from None
    timeout = payload.get("slice_timeout_seconds", DEFAULT_TIMEOUT_SECONDS)
    if type(timeout) is not int or not 1 <= timeout <= MAX_NATIVE_SLICE_TIMEOUT_SECONDS:
        raise WorkerError("Invalid slice timeout.")
    limit = model_input_budget()
    encoded = payload["model"]
    if not isinstance(encoded, str) or len(encoded) > 4 * ((limit + 2) // 3):
        raise WorkerError("Invalid Prusa 3 model size.")
    try:
        model = base64.b64decode(encoded, validate=True)
        if not model or len(model) > limit:
            raise ValueError
        validate_stl(model)
    except (ValueError, TypeError):
        raise WorkerError("Invalid Prusa 3 STL model.") from None
    return model, payload["prusa3_stock"], timeout


def _native_runner(current, workdir, timeout):
    if (current["version"] != REVIEWED.version or current["binary_sha256"] != REVIEWED.binary_sha256):
        raise WorkerError("Prusa 3 runtime is not reviewed.")
    prefix = reviewed_prusa3_exec_prefix(current["binary"], REVIEWED, approved_digest=REVIEWED.archive_sha256)
    workdir = Path(workdir).resolve(strict=True)
    runtime = workdir / ".runtime"
    runtime.mkdir(mode=0o700)
    deadline = time.monotonic() + timeout
    env = {"HOME": str(workdir), "TMPDIR": str(workdir), "XDG_RUNTIME_DIR": str(runtime),
           "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "PATH": "/usr/bin:/bin"}
    def run(*args):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise WorkerError("Prusa 3 slice timed out.")
        proc = subprocess.Popen([*prefix, *map(str, args)], cwd=workdir, env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True)
        try:
            proc.wait(timeout=remaining)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
            raise WorkerError("Prusa 3 slice timed out.") from None
        if proc.returncode:
            raise WorkerError("Prusa 3 native command failed.")
    return run


def run_prusa3_job(current, workdir, payload):
    """Use existing private scratch and authenticated endpoint, never raw profiles."""
    model, request, timeout = decode_prusa3_job(payload)
    selection, _ = parse_stock_slice_request(request)
    workdir = Path(workdir)
    run = _native_runner(current, workdir, timeout)
    data = workdir / "profile-data"
    data.mkdir()
    (workdir / "input.stl").write_bytes(model)
    models = workdir / "printers.json"
    options = workdir / "profiles.json"
    run("--datadir", data, "--query-printer-models", "--output", models)
    run("--datadir", data, "--query-print-tool-filament-profiles",
        "--printer-profile", selection.printer, "--output", options)
    output = run_stock_slice(run, workdir, read_native_json(models), read_native_json(options), request)
    raw = output.read_bytes()
    if not raw or len(raw) > gcode_output_budget():
        raise WorkerError("Generated G-code exceeded the output size limit.")
    audit_prusa_positive_e(raw)
    return raw
