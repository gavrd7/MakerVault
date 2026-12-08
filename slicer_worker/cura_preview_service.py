"""Authenticated, non-persistent Cura preview on the existing slice worker."""
import base64
import binascii
import hashlib
import hmac
import json
import os
from pathlib import Path
import tempfile

from backend.core.slicer_cura_preview_contract import (
    MAX_GCODE_BYTES, MAX_MODEL_BYTES, MAX_REQUEST_BYTES,
    PREVIEW_OPT_IN, PREVIEW_SCOPE, SHA256, preview_selection,
)

from .combined_service import WORKER_UID
from .cura_qualified_runner import run_qualified_cura_offline
from .engine_registry import ENGINE_STORE
from .resource_budget import gcode_output_budget, model_input_budget
from .runner import WorkerError
from .stl_validation import validate_stl


def _json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate Cura preview request field.")
        result[key] = value
    return result


def _decode(raw, model_limit):
    request = json.loads(raw, object_pairs_hook=_json_object)
    if (not isinstance(request, dict) or set(request) != {
            "scope", "version", "machine", "quality", "material", "receipt", "model",
        } or request["scope"] != PREVIEW_SCOPE):
        raise ValueError("Invalid Cura preview request scope.")
    selection = preview_selection(*(request[key] for key in ("version", "machine", "quality", "material")))
    receipt = request["receipt"]
    if not isinstance(receipt, str) or not SHA256.fullmatch(receipt):
        raise ValueError("Invalid Cura preview receipt.")
    model = request["model"]
    if not isinstance(model, str) or not 0 < len(model) <= 4 * ((model_limit + 2) // 3):
        raise ValueError("Invalid or oversized Cura preview model.")
    try:
        stl = base64.b64decode(model, validate=True)
    except binascii.Error:
        raise ValueError("Invalid Cura preview model encoding.") from None
    if not 0 < len(stl) <= model_limit:
        raise ValueError("Invalid or oversized Cura preview model.")
    return selection, receipt, stl


def _slice(selection, receipt, stl):
    # This is a staging-only preview, not an admission path for massive or
    # remote-world CAD coordinates. Refuse them before launching the engine.
    validate_stl(stl, max_triangles=100_000, max_coordinate_mm=1000)
    with tempfile.TemporaryDirectory(prefix="makervault-cura-preview-") as tmp:
        workdir = Path(tmp)
        (workdir / "input.stl").write_bytes(stl)
        report = run_qualified_cura_offline(
            ENGINE_STORE / "cura-versions", selection["version"], workdir,
            machine_id=selection["machine"], quality_path=selection["quality"],
            material_paths={0: selection["material"]}, timeout_seconds=45,
            _preview_receipt=receipt,
        )
        path = workdir / "output.gcode"
        if path.is_symlink() or not path.is_file():
            raise WorkerError("Cura preview output is unavailable.")
        limit = min(MAX_GCODE_BYTES, gcode_output_budget())
        with path.open("rb") as stream:
            gcode = stream.read(limit + 1)
        if (not 0 < len(gcode) <= limit or len(gcode) != report["bytes"]
                or report["source_receipt_sha256"] != receipt or report["candidate_only"] is not True):
            raise WorkerError("Cura preview output exceeded its budget or lost source provenance.")
        return {
            "scope": PREVIEW_SCOPE, "preview_only": True, "engine": "cura",
            **selection, "receipt": receipt,
            "gcode_sha256": hashlib.sha256(gcode).hexdigest(),
            "gcode": base64.b64encode(gcode).decode("ascii"),
        }


def serve_cura_preview(handler, slot):
    """Use the shared single-slice lock and accept only the app's worker token."""
    # Require the same unprivileged UID as the combined service, never the
    # installer or a legacy container running a different service identity.
    if os.environ.get(PREVIEW_OPT_IN) != "1" or os.geteuid() != WORKER_UID:
        return handler._json(404, {"error": "Cura preview is not enabled."})
    token = os.environ.get("SLICER_WORKER_TOKEN", "")
    if len(token) < 32 or not hmac.compare_digest(
            handler.headers.get("Authorization", ""), "Bearer " + token):
        return handler._json(403, {"error": "Worker request is unauthorized."})
    if handler.headers.get("Transfer-Encoding"):
        return handler._json(400, {"error": "Invalid Cura preview request framing."})
    try:
        length = int(handler.headers.get("Content-Length", "0"))
    except ValueError:
        length = 0
    model_limit = min(MAX_MODEL_BYTES, model_input_budget())
    request_limit = min(MAX_REQUEST_BYTES, 4 * ((model_limit + 2) // 3) + 4096)
    if not 0 < length <= request_limit:
        return handler._json(413, {"error": "Invalid or oversized Cura preview request."})
    if not slot.acquire(blocking=False):
        return handler._json(429, {"error": "Worker is already processing a slice."})
    try:
        handler.connection.settimeout(15)
        raw = handler.rfile.read(length)
        if len(raw) != length:
            raise ValueError("Incomplete Cura preview request.")
        selection, receipt, stl = _decode(raw, model_limit)
        return handler._json(200, _slice(selection, receipt, stl))
    except (ValueError, OSError, KeyError, RecursionError):
        return handler._json(422, {"error": "Cura preview could not qualify the selected model and profiles."})
    finally:
        slot.release()
