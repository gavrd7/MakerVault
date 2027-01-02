"""Prusa 3 reviewed stock JSON contract for the existing isolated HTTP worker.

The exact source receipt was independently verified in Actions 53170919815
and 53178227173. This identifies review bytes, NOT a release download or
permission to admit a new version. The active installer-owned store must
already select this exact version. The browser never supplies receipt data.
"""
import base64
import math
import os
from pathlib import Path
import signal
import subprocess
import time
import tempfile
import uuid

from .prusa3_candidate_identity import CandidateReceipt
from .prusa3_candidate_staging import reviewed_prusa3_exec_prefix, BINARY, LOADER
from .prusa3_stock_profiles import (parse_stock_slice_request, read_native_json, run_stock_slice,
    make_stock_json, StockSelection, _name)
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
    return _timed_runner(prefix, workdir, timeout)


def _timed_runner(prefix, workdir, timeout):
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
    run = _native_runner(current, workdir, timeout)
    return _run_stock_job(run, workdir, model, request)


def _run_stock_job(run, workdir, model, request):
    selection, _ = parse_stock_slice_request(request)
    workdir = Path(workdir)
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


def _compatible_names(values):
    if not isinstance(values, list) or len(values) > 10000:
        raise WorkerError("Invalid Prusa 3 profile catalogue.")
    result = set()
    for value in values:
        try:
            result.add(_name(value))
        except ValueError:
            # A name outside the supported stock contract is not selectable.
            continue
    return sorted(result, key=lambda value: (value.casefold(), value))


def stock_printer_names(document):
    try:
        names = [profile["name"] for model in document["printer_models"]
                 if model["technology"] == "FFF"
                 for variant in model["variants"] for profile in variant["printer_profiles"]
                 if type(profile["extruders_cnt"]) is int and profile["extruders_cnt"] == 1]
    except (KeyError, TypeError):
        raise WorkerError("Invalid Prusa 3 printer catalogue.") from None
    return _compatible_names(names)


def stock_bed_size(document, printer):
    """Bounded rectangle from the exact native printer catalogue, not guessed defaults."""
    try:
        matches = [profile for model in document["printer_models"]
                   if model["technology"] == "FFF"
                   for variant in model["variants"] for profile in variant["printer_profiles"]
                   if profile["name"] == printer and type(profile["extruders_cnt"]) is int
                   and profile["extruders_cnt"] == 1]
        if len(matches) != 1:
            raise ValueError
        bed = matches[0]["bed"]
        # The reviewed beta catalogue uses this exact origin and rectangle type.
        # Unknown bed types/origins are not approximated by their bounding boxes.
        if bed["type"] != "Rectangle" or bed["origin"] != "[0, 0]":
            raise ValueError
        size = [bed[key] for key in ("width", "height", "max_print_height")]
        if not all(type(v) in (int, float) and math.isfinite(v) and 0 < v <= 1000 for v in size):
            raise ValueError
        return size
    except (KeyError, TypeError, ValueError, OverflowError):
        raise WorkerError("Unsupported Prusa 3 stock bed geometry.") from None


def stock_process_options(document):
    try:
        rows = document["print_profiles"]
        if not isinstance(rows, list) or len(rows) > 10000:
            raise ValueError
        options = {}
        for row in rows:
            name = _name(row["name"])
            if name in options:
                raise ValueError
            tools = _compatible_names(row["tool_print_profiles"])
            materials = _compatible_names(row["filament_profiles"])
            if tools and materials:
                options[name] = {"name": name, "tools": tools, "materials": materials}
        return [options[key] for key in sorted(options, key=lambda value: (value.casefold(), value))]
    except (KeyError, TypeError, ValueError):
        raise WorkerError("Invalid Prusa 3 process catalogue.") from None


def stock_process_values(document):
    """Return three bounded inert native defaults only, never raw configs or G-code."""
    try:
        process = document["configuration"]["print_settings"]
        density = process["fill_density"]
        if not isinstance(density, dict) or density.get("is_percent") is not True:
            raise ValueError
        values = {"layer_height":process["layer_height"], "wall_loops":process["perimeters"],
                  "sparse_infill_density":density["value"]}
        limits = {"layer_height":(.05,1), "wall_loops":(1,12), "sparse_infill_density":(0,100)}
        for key, value in values.items():
            lo,hi=limits[key]
            if type(value) not in ((int,) if key=="wall_loops" else (int,float)) or not math.isfinite(value) or not lo<=value<=hi:
                raise ValueError
        return values
    except (KeyError,TypeError,ValueError,OverflowError):
        raise WorkerError("Unsupported Prusa 3 stock process metadata.") from None


def query_prusa3_profiles(current, workdir, payload):
    """Read only selectable stock names using the active, exact runtime."""
    if (not isinstance(payload, dict)
            or set(payload) not in ({"engine", "engine_version"}, {"engine", "engine_version", "printer"},
                                    {"engine", "engine_version", "printer", "stock"})
            or payload["engine"] != "prusaslicer" or payload["engine_version"] != REVIEWED.version):
        raise WorkerError("Invalid Prusa 3 profile query.")
    printer = _name(payload["printer"]) if "printer" in payload else None
    workdir = Path(workdir)
    run = _native_runner(current, workdir, 60)
    data = workdir / "profile-data"
    data.mkdir()
    models = workdir / "printers.json"
    run("--datadir", data, "--query-printer-models", "--output", models)
    model_document = read_native_json(models)
    names = stock_printer_names(model_document)
    result = {"version": REVIEWED.version, "printers": names}
    if printer is not None:
        if printer not in names:
            raise WorkerError("Unknown Prusa 3 printer profile.")
        options = workdir / "profiles.json"
        run("--datadir", data, "--query-print-tool-filament-profiles",
            "--printer-profile", printer, "--output", options)
        option_document = read_native_json(options)
        result.update({"printer": printer, "bed_size_mm": stock_bed_size(model_document, printer),
                       "processes": stock_process_options(option_document)})
        if "stock" in payload:
            stock = payload["stock"]
            if not isinstance(stock, dict) or set(stock) != {"process", "tool", "material"}:
                raise WorkerError("Invalid Prusa 3 stock process query.")
            selection = StockSelection(printer, *(_name(stock[key]) for key in ("process","tool","material")))
            from .prusa_flatpak_native_acceptance import _cube
            incoming = workdir / "metadata.stl"
            incoming.write_bytes(_cube())
            document = make_stock_json(run, data, incoming, workdir / "metadata.json",
                                       model_document, option_document, selection)
            result["process_values"] = stock_process_values(document)
    return result


def verify_staged_prusa3(staging):
    """Exact source build native smoke before the installer makes it visible."""
    from .prusa_flatpak_native_acceptance import _cube
    staging = Path(staging)
    if (not staging.name.startswith(".prusa3-stage-") or staging.parent.name != "prusaslicer"
            or staging.parent.parent.name != "versions"):
        raise WorkerError("Invalid private staged Prusa 3 runtime.")
    REVIEWED.verify_extracted_runtime(staging)
    runtime, app = staging / "runtime", staging / "app"
    if runtime.is_symlink() or not runtime.is_dir():
        raise WorkerError("Invalid staged Prusa 3 runtime.")
    libs = [runtime / "lib", runtime / "lib/x86_64-linux-gnu", runtime / "lib64",
            app / "lib", app / "lib64"]
    prefix = [str(staging / LOADER), "--library-path", ":".join(map(str, libs)), str(staging / BINARY)]
    with tempfile.TemporaryDirectory(prefix="prusa3-install-probe-") as tmp:
        run = _timed_runner(prefix, Path(tmp), 180)
        result = _run_stock_job(run, Path(tmp), _cube(), {
            "version": REVIEWED.version, "printer": "Prusa MK4S MMU3 0.4",
            "process": "0.20mm STRUCTURAL @MK4S 0.4", "tool": "no tool",
            "material": "Prusament PLA @MK4S 0.4",
            "controls": {"layer_height": 0.24, "perimeters": 3, "fill_density": 20},
        })
        if audit_prusa_positive_e(result)["positive_e_moves"] < 20:
            raise WorkerError("Reviewed Prusa 3 native acceptance failed.")
    from .engine_compatibility_qualification import qualification_record, write_qualification
    write_qualification(staging, qualification_record(
        "prusaslicer", REVIEWED.version, REVIEWED.binary_sha256,
        cli_passed=True, single_material_gcode=True))
