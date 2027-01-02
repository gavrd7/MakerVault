"""Optional isolated MakerVault slicing service (worker-only process).

Never invoke this module in MakerVault web/Celery. The service is disabled
without an explicit enabled flag, strong secret and a verified engine.
All file paths are hardcoded scratch names; no arbitrary CLI arguments.
"""
import base64
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import BoundedSemaphore, Thread
import json
import logging
import os
import re
from pathlib import Path
from functools import lru_cache, partial
import tempfile
import uuid
import zlib

from .native_progress import get_progress, run_with_native_progress, supports_progress

from .runner import (MAX_GCODE_BYTES, MAX_MODEL_BYTES, MAX_PROFILE_BYTES, WorkerError,
                     DEFAULT_TIMEOUT_SECONDS, MAX_NATIVE_SLICE_TIMEOUT_SECONDS, run_prusa)
from .orca_runner import run_orca
from .creality_runner import run_creality
from .bambu_runner import run_bambu
from .engine_registry import configured_engines
from .three_mf_validation import validate_worker_3mf
from .resource_budget import model_input_budget, gcode_output_budget
from .material_gcode_audit import expected_native_tools, verify_multi_material_output


def _anycubic_native_3mf_qualified(version):
    """Native schema gates for old reviewed and newly reviewed installed versions.

    No feature metadata from the slicing request is trusted: new versions
    require the installer's reviewed receipt for the *active* SHA-verified
    worker executable. Physical printer submission remains an independent gate.
    """
    from .engine_registry import ENGINE_STORE
    from .engine_compatibility_qualification import (
        ANYCUBIC_REVIEWED_NATIVE_3MF, installed_native_features_pass,
    )
    return installed_native_features_pass(
        ENGINE_STORE, configured_engines(), "anycubicslicernext", version,
        ANYCUBIC_REVIEWED_NATIVE_3MF,
    )


def _anycubic_expanded_qualified(version, *, full=False):
    from .engine_registry import ENGINE_STORE
    from .engine_compatibility_qualification import (
        ANYCUBIC_REVIEWED_NATIVE_3MF, installed_native_features_pass,
    )
    return installed_native_features_pass(
        ENGINE_STORE, configured_engines(), "anycubicslicernext", version,
        ANYCUBIC_REVIEWED_NATIVE_3MF | {"expanded_material_gcode"}
        | ({"full_material_gcode"} if full else set()),
    )


def _native_modifier_version(engine, version):
    """Allow native project contracts for supported installed schema families."""
    if not isinstance(version, str):
        return False
    return (engine == "anycubicslicernext" and _anycubic_native_3mf_qualified(version)
            or engine in {"elegooslicer", "snapmakerorca", "orcaslicer",
                          "crealityprint", "bambustudio"} and bool(version))


logger = logging.getLogger(__name__)

MAX_REQUEST_BYTES = 48 * 1024 * 1024
MAX_OUTPUT_BYTES = MAX_GCODE_BYTES

# One bounded slice at a time. Threaded health checks remain responsive while
# the one approved job is executing, without concurrent CPU/memory spikes.
SLICE_SLOT = BoundedSemaphore(value=1)
# Set only by the combined supervisor after its outbound filter succeeds.
CURA_PREVIEW_SANDBOXED = False

# A thread-per-connection HTTP server must also bound idle/slow request
# connections, independently of the single active slicer subprocess.
MAX_WORKER_CONNECTIONS = 8


class BoundedWorkerHTTPServer(ThreadingHTTPServer):
    """No unbounded per-client threads, including during long slices."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._connections = BoundedSemaphore(MAX_WORKER_CONNECTIONS)

    def process_request(self, request, client_address):
        if not self._connections.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._connections.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._connections.release()



def configured_engine():
    """Legacy single-engine accessor for tests and older installations."""
    entries = configured_engines()
    return next(iter(entries.values()), None) if len(entries) == 1 else None


def _decode_payload(payload):
    expected = {
        "job_id", "engine", "engine_version",
        "model", "printer_profile", "filament_profile", "process_profile",
    }
    if not isinstance(payload, dict) or not expected.issubset(payload) or (
            set(payload) - expected - {"model_format", "independent_objects", "filament_profiles", "creality_model_stls", "creality_tool_ids", "creality_native_project", "native_modifier_project", "prusa_placed_stl", "creality_placed_stl", "creality_model_raw_sha256", "prusa_offline_mmu", "prusa_offline_xl", "prusa_offline_colour", "prusa_offline_xl_colour", "prusa_offline_multi_colour",
                "orca_streamed_plate", "orca_streamed_sha256", "slice_timeout_seconds", "snapmaker_painted_project", "elegoo_colour_support_project",
                "elegoo_multi_support_project", "elegoo_multi_semantic_project", "elegoo_colour_semantic_project",
                "elegoo_seam_modifier_project", "elegoo_colour_layer_project",
                "elegoo_seam_negative_project", "anycubic_native_project",
                "anycubic_region_seam_project", "anycubic_painted_modifier_research",
                "anycubic_painted_region_project", "anycubic_tower_flush"}):
        raise WorkerError("Invalid slicing job payload.")
    try:
        uuid.UUID(str(payload["job_id"]))
    except (TypeError, ValueError):
        raise WorkerError("Invalid job identifier.") from None
    if payload["engine"] not in {"orcaslicer", "crealityprint", "prusaslicer", "bambustudio", "snapmakerorca", "elegooslicer", "anycubicslicernext"}:
        raise WorkerError("Unsupported isolated worker engine.")
    if (not isinstance(payload["engine_version"], str)
            or not payload["engine_version"].strip()
            or len(payload["engine_version"]) > 80):
        raise WorkerError("Invalid engine version identity.")
    if payload["engine"] == "elegooslicer" and (not isinstance(payload["engine_version"], str) or
            not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+", payload["engine_version"])):
        raise WorkerError("Unsupported Elegoo Slicer native runtime version.")
    if payload["engine"] == "snapmakerorca" and (not isinstance(payload["engine_version"], str) or
            not re.fullmatch(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}(?:-(?:alpha|beta|rc)(?:[.-]?[0-9]{1,4})?)?", payload["engine_version"])):
        raise WorkerError("Unsupported Snapmaker Orca native runtime version.")
    if payload["engine"] != "anycubicslicernext" and any(key in payload for key in (
            "anycubic_native_project", "anycubic_region_seam_project",
            "anycubic_painted_modifier_research", "anycubic_painted_region_project", "anycubic_tower_flush")):
        raise WorkerError("Anycubic native project flags cannot target another engine.")
    if payload["engine"] == "anycubicslicernext":
        if (not isinstance(payload["engine_version"], str) or not
                re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+", payload["engine_version"])):
            raise WorkerError("Unsupported Anycubic native runtime version.")
        project = payload.get("anycubic_native_project") is True
        if "anycubic_native_project" in payload and not project:
            raise WorkerError("Invalid Anycubic native project transport flag.")
        if project:
            if (not _anycubic_native_3mf_qualified(payload["engine_version"])
                    or payload.get("model_format") != "3mf"):
                raise WorkerError("Unverified Anycubic native project schema.")
        elif payload.get("model_format", "stl") != "stl":
            raise WorkerError("Anycubic 3MF requires verified native project transport.")
        if any(key in payload for key in (
                "creality_native_project", "snapmaker_painted_project",
                "orca_streamed_plate", "orca_streamed_sha256", "creality_model_stls",
                "prusa_placed_stl", "prusa_offline_mmu", "prusa_offline_xl",
                "prusa_offline_colour", "prusa_offline_xl_colour",
                "prusa_offline_multi_colour", "elegoo_colour_support_project",
                "elegoo_multi_support_project", "elegoo_multi_semantic_project",
                "elegoo_colour_semantic_project", "elegoo_seam_modifier_project",
                "elegoo_colour_layer_project", "elegoo_seam_negative_project")
                or (not project and any(key in payload for key in (
                    "filament_profiles", "native_modifier_project",
                    "anycubic_region_seam_project", "anycubic_painted_region_project")))):
            raise WorkerError("Invalid Anycubic native project transport combination.")
        if "anycubic_tower_flush" in payload:
            from .engine_registry import ENGINE_STORE
            from .engine_compatibility_qualification import (
                ANYCUBIC_REVIEWED_NATIVE_3MF, installed_native_features_pass)
            if (not project or payload.get("native_modifier_project") is True
                    or not installed_native_features_pass(
                        ENGINE_STORE, configured_engines(), "anycubicslicernext",
                        payload["engine_version"], ANYCUBIC_REVIEWED_NATIVE_3MF |
                        {"tower_flush_volume_effect"})):
                raise WorkerError("Native tower purge requires exact official binary evidence.")
        if "anycubic_region_seam_project" in payload and (
                payload["anycubic_region_seam_project"] is not True
                or not project or payload.get("native_modifier_project") is not True
                or "filament_profiles" in payload):
            raise WorkerError("Invalid Anycubic seam/region combination.")
        if "anycubic_painted_region_project" in payload and (
                payload["anycubic_painted_region_project"] is not True
                or payload["engine_version"] != "2.0.0.7"
                or not project or payload.get("native_modifier_project") is not True
                or "anycubic_region_seam_project" in payload
                or "anycubic_painted_modifier_research" in payload
                or not isinstance(payload.get("filament_profiles"), list)
                or len(payload["filament_profiles"]) != 2):
            raise WorkerError("Invalid Anycubic qualified painted-region contract.")
        if "anycubic_painted_modifier_research" in payload and (
                payload["anycubic_painted_modifier_research"] is not True
                or payload["engine_version"] != "2.0.0.7"
                or not project or payload.get("native_modifier_project") is not True
                or payload.get("anycubic_region_seam_project") is True
                or not isinstance(payload.get("filament_profiles"), list)
                or len(payload["filament_profiles"]) != 2):
            raise WorkerError("Invalid isolated Anycubic painted modifier research contract.")
    model_format = payload.get("model_format", "stl")
    if model_format not in {"stl", "3mf"}:
        raise WorkerError("Unsupported model input format.")
    if payload["engine"] == "prusaslicer" and model_format == "3mf" and (
            any(key in payload for key in (
                "filament_profiles", "creality_model_stls", "creality_tool_ids",
                "creality_native_project", "native_modifier_project", "prusa_placed_stl"))):
        raise WorkerError("Invalid native Prusa project execution contract.")
    native_prusa_keys=("prusa_offline_mmu","prusa_offline_xl",
                       "prusa_offline_colour","prusa_offline_xl_colour",
                       "prusa_offline_multi_colour")
    if sum(key in payload for key in native_prusa_keys)>1:
        raise WorkerError("Conflicting isolated native Prusa material contracts.")
    if "prusa_offline_multi_colour" in payload:
        details=payload["prusa_offline_multi_colour"]
        if (payload["engine"]!="prusaslicer" or
                model_format!="3mf" or
                not isinstance(details,dict) or
                set(details)!={"tools","tower"} or
                not isinstance(details.get("tools"),list) or
                not 1<=len(details["tools"])<=7 or
                any(type(t) is not int or not 1<=t<=7 for t in details["tools"]) or
                details["tools"]!=sorted(set(details["tools"])) or
                any(key in payload for key in (
                    "filament_profiles","creality_model_stls",
                    "creality_tool_ids","creality_native_project",
                    "native_modifier_project","prusa_placed_stl"))):
            raise WorkerError("Invalid Prusa independently painted worker contract.")
    if "prusa_offline_xl" in payload:
        metadata = payload["prusa_offline_xl"]
        if (payload["engine"] != "prusaslicer" or
                model_format != "3mf"
                or not isinstance(metadata, dict) or set(metadata) != {"tools"}
                or "prusa_offline_mmu" in payload
                or "prusa_offline_colour" in payload
                or any(key in payload for key in (
                    "filament_profiles", "creality_model_stls", "creality_tool_ids",
                    "creality_native_project", "native_modifier_project", "prusa_placed_stl"))):
            raise WorkerError("Invalid Prusa offline XL execution contract.")
    if "prusa_offline_mmu" in payload:
        metadata = payload["prusa_offline_mmu"]
        if (payload["engine"] != "prusaslicer" or
                model_format != "3mf"
                or "prusa_offline_xl" in payload
                or "prusa_offline_colour" in payload
                or not isinstance(metadata, dict)
                or set(metadata) != {"tools", "tower"}
                or any(key in payload for key in (
                    "filament_profiles", "creality_model_stls", "creality_tool_ids",
                    "creality_native_project", "native_modifier_project", "prusa_placed_stl"))):
            raise WorkerError("Invalid Prusa offline MMU execution contract.")
    if "prusa_offline_xl_colour" in payload:
        metadata=payload["prusa_offline_xl_colour"]
        if (payload["engine"]!="prusaslicer" or
                model_format!="3mf" or
                not isinstance(metadata,dict) or set(metadata) not in ({"tool"},{"tools"}) or
                any(key in payload for key in (
                    "prusa_offline_mmu","prusa_offline_xl","prusa_offline_colour",
                    "filament_profiles","creality_model_stls","creality_tool_ids",
                    "creality_native_project","native_modifier_project",
                    "prusa_placed_stl"))):
            raise WorkerError("Invalid offline Prusa XL colour contract.")
    if "prusa_offline_colour" in payload:
        metadata=payload["prusa_offline_colour"]
        if (payload["engine"]!="prusaslicer" or
                model_format!="3mf" or
                not isinstance(metadata,dict) or set(metadata) not in
                ({"tool","tower"},{"tools","tower"}) or
                any(key in payload for key in (
                    "prusa_offline_mmu","prusa_offline_xl","filament_profiles",
                    "creality_model_stls","creality_tool_ids",
                    "creality_native_project","native_modifier_project",
                    "prusa_placed_stl"))):
            raise WorkerError("Invalid offline Prusa colour execution contract.")
    if ("creality_model_raw_sha256" in payload) != ("creality_placed_stl" in payload):
        raise WorkerError("Missing authenticated Creality placed STL digest.")
    digest = payload.get("creality_model_raw_sha256")
    if digest is not None and (not isinstance(digest, str) or len(digest) != 64
                              or any(c not in "0123456789abcdef" for c in digest)):
        raise WorkerError("Invalid Creality placed STL digest.")
    if "creality_placed_stl" in payload and (
            payload["creality_placed_stl"] is not True or
            payload["engine"] != "crealityprint" or
            model_format != "stl" or
            any(key in payload for key in (
                "filament_profiles", "creality_model_stls", "creality_tool_ids",
                "creality_native_project", "native_modifier_project",
                "prusa_placed_stl", "prusa_offline_mmu", "prusa_offline_xl",
                "prusa_offline_colour"))):
        raise WorkerError("Invalid Creality placed-STL execution contract.")
    if "prusa_placed_stl" in payload and (
            payload["prusa_placed_stl"] is not True or
            payload["engine"] != "prusaslicer" or
            model_format != "stl" or
            any(key in payload for key in (
                "filament_profiles", "creality_model_stls", "creality_tool_ids",
                "creality_native_project", "native_modifier_project"))):
        raise WorkerError("Invalid Prusa placed-STL execution contract.")
    if ("creality_model_raw_sha256" in payload) != ("creality_placed_stl" in payload):
        raise WorkerError("Missing authenticated Creality placed STL digest.")
    creality_digest = payload.get("creality_model_raw_sha256")
    if "creality_placed_stl" in payload:
        if (payload["creality_placed_stl"] is not True
                or payload["engine"] != "crealityprint"
                or not isinstance(payload["engine_version"], str)
                or model_format != "stl"
                or not isinstance(creality_digest, str) or len(creality_digest) != 64
                or any(c not in "0123456789abcdef" for c in creality_digest)
                or any(key in payload for key in (
                    "filament_profiles", "creality_model_stls", "creality_tool_ids",
                    "creality_native_project", "native_modifier_project",
                    "orca_streamed_plate", "orca_streamed_sha256"))):
            raise WorkerError("Invalid Creality placed-STL execution contract.")
    streamed = payload.get("orca_streamed_plate") is True
    if "orca_streamed_plate" in payload or "orca_streamed_sha256" in payload:
        digest = payload.get("orca_streamed_sha256")
        if (not streamed or payload["engine"] != "orcaslicer"
                or model_format != "3mf"
                or not isinstance(digest, str) or len(digest) != 64
                or any(c not in "0123456789abcdef" for c in digest)
                or any(key in payload for key in (
                    "filament_profiles", "creality_model_stls", "creality_tool_ids",
                    "creality_native_project", "native_modifier_project"))):
            raise WorkerError("Invalid streamed Orca plate contract.")
    native_timeout = payload.get("slice_timeout_seconds", DEFAULT_TIMEOUT_SECONDS)
    if (type(native_timeout) is not int or
            not 1 <= native_timeout <= MAX_NATIVE_SLICE_TIMEOUT_SECONDS):
        raise WorkerError("Invalid native slice timeout.")
    if streamed:
        from .streamed_orca_validation import streamed_orca_memory_budget
        streamed_limit = streamed_orca_memory_budget() // 8
        if not streamed_limit:
            raise WorkerError("Insufficient worker memory for streamed Orca geometry.")
    else:
        streamed_limit = model_input_budget()
    files = {"model_format": model_format, "slice_timeout_seconds": native_timeout}
    for key, limit in (
        ("model", streamed_limit),
        ("printer_profile", MAX_PROFILE_BYTES),
        ("filament_profile", MAX_PROFILE_BYTES),
        ("process_profile", MAX_PROFILE_BYTES),
    ):
        encoded = payload[key]
        if not isinstance(encoded, str) or len(encoded) > ((limit + 2) // 3) * 4 + 8:
            raise WorkerError("Oversized or invalid slicing input.")
        try:
            raw = base64.b64decode(encoded, validate=True)
        except (ValueError, base64.binascii.Error):
            raise WorkerError("Invalid slicing input encoding.") from None
        if not raw or len(raw) > limit:
            raise WorkerError("Invalid slicing input size.")
        files[key] = raw
    if payload.get("creality_placed_stl") is True:
        from .stl_validation import validate_stl
        # This optional contract is only ever activated by the authenticated
        # Creality 7.3.1 single-material placed-plate request. Decompress
        # strictly to the maximum representable bounded binary STL, and
        # reject trailing streams and mismatched source digests.
        limit = min(84 + 50 * 1_500_000, model_input_budget())
        try:
            stream = zlib.decompressobj()
            original = stream.decompress(files["model"], limit + 1)
        except zlib.error as exc:
            raise WorkerError("Invalid Creality placed STL compression.") from exc
        if (not stream.eof or stream.unconsumed_tail or stream.unused_data
                or len(original) > limit or len(original) < 84
                or hashlib.sha256(original).hexdigest() != digest):
            raise WorkerError("Creality placed STL integrity or expansion check failed.")
        validate_stl(original, max_triangles=1_500_000)
        files["model"] = original
        files["creality_placed_stl"] = True
    if streamed:
        if hashlib.sha256(files["model"]).hexdigest() != payload["orca_streamed_sha256"]:
            raise WorkerError("Streamed Orca plate integrity check failed.")
        from .streamed_orca_validation import validate_streamed_orca_3mf
        validate_streamed_orca_3mf(files["model"])
        files["orca_streamed_plate"] = True
    if payload.get("prusa_placed_stl") is True:
        files["prusa_placed_stl"] = True
    if "filament_profiles" in payload:
        palette = payload["filament_profiles"]
        if (not ((payload["engine"] in {"orcaslicer", "bambustudio", "snapmakerorca", "elegooslicer", "anycubicslicernext"} and model_format == "3mf") or
                 (payload["engine"] == "crealityprint" and (
                    (model_format == "stl" and "creality_model_stls" in payload) or
                    (model_format == "3mf" and (payload.get("creality_native_project") is True
                                                or payload.get("creality_native_project") == "expanded-v1")))))
                or not isinstance(palette, list) or not 2 <= len(palette) <= 16
                or (payload["engine"] == "anycubicslicernext" and len(palette) > 4
                    and not _anycubic_expanded_qualified(payload["engine_version"], full=len(palette) > 8))):
            raise WorkerError("Multi-filament requests require native 3MF and two to sixteen presets.")
        decoded = []
        for entry in palette:
            if not isinstance(entry, str) or len(entry) > ((MAX_PROFILE_BYTES + 2)//3)*4 + 8:
                raise WorkerError("Invalid native filament palette entry.")
            try:
                raw = base64.b64decode(entry, validate=True)
            except (ValueError, base64.binascii.Error):
                raise WorkerError("Invalid native filament palette encoding.") from None
            if not raw or len(raw) > MAX_PROFILE_BYTES:
                raise WorkerError("Invalid native filament palette size.")
            decoded.append(raw)
        # A single-profile request and the first palette item must agree,
        # preventing disagreement between legacy and multi-tool contracts.
        if decoded[0] != files["filament_profile"]:
            raise WorkerError("Native filament palette does not match its first preset.")
        files["filament_profiles"] = decoded
    if "prusa_offline_mmu" in payload:
        from .prusa_offline_contract import validate_prusa_offline_mmu_inputs
        details = payload["prusa_offline_mmu"]
        receipt = validate_prusa_offline_mmu_inputs(
            project=files["model"], printer=files["printer_profile"],
            filament=files["filament_profile"], process=files["process_profile"],
            tools=details["tools"], tower=details["tower"])
        files["prusa_offline_mmu"] = {
            "tools": list(receipt["tools"]), "tower": details["tower"]}
    if "prusa_offline_xl" in payload:
        from .prusa_offline_contract import validate_prusa_offline_xl_inputs
        details = payload["prusa_offline_xl"]
        receipt = validate_prusa_offline_xl_inputs(
            project=files["model"], printer=files["printer_profile"],
            filament=files["filament_profile"], process=files["process_profile"],
            tools=details["tools"])
        files["prusa_offline_xl"] = {"tools": list(receipt["tools"])}
    if "prusa_offline_xl_colour" in payload:
        from .prusa_offline_contract import validate_prusa_offline_xl_colour_inputs
        details=payload["prusa_offline_xl_colour"]
        receipt=validate_prusa_offline_xl_colour_inputs(
            project=files["model"],printer=files["printer_profile"],
            filament=files["filament_profile"],process=files["process_profile"],
            **({"tools":details["tools"]} if "tools" in details
               else {"tool":details["tool"]}))
        files["prusa_offline_xl_colour"]={
            "tools":receipt["tools"],
            **({"dual_partial":True} if receipt["dual_partial"] else {})
        } if "tools" in receipt else {
                "tool":receipt["tool"],
                "partial_wall":receipt["partial_wall"],
                "partial_top":receipt["partial_top"],
                "partial_slanted":receipt["partial_slanted"],
                "partial_curved":receipt["partial_curved"],
                **({"partial_planar_xy":True} if receipt["partial_planar_xy"] else {}),
                **({"painted_layers":True} if receipt["painted_layers"] else {})}
    if "prusa_offline_colour" in payload:
        from .prusa_offline_contract import validate_prusa_offline_colour_inputs
        details=payload["prusa_offline_colour"]
        receipt=validate_prusa_offline_colour_inputs(
            project=files["model"],printer=files["printer_profile"],
            filament=files["filament_profile"],process=files["process_profile"],
            **({"tools":details["tools"]} if "tools" in details
               else {"tool":details["tool"]}),tower=details["tower"])
        files["prusa_offline_colour"]={
            **({"tools":receipt["tools"]} if "tools" in receipt
               else {"tool":receipt["tool"]}),"tower":receipt["tower"],
            "partial_wall":receipt["partial_wall"],
            "partial_top":receipt["partial_top"],
            "partial_curved":receipt["partial_curved"],
            **({"partial_planar_xy":True} if receipt["partial_planar_xy"] else {}),
            "dual_partial":receipt["dual_partial"],
            "compound_volume":receipt["compound_volume"],
            "colour_fuzzy":receipt["colour_fuzzy"],
            "colour_seam":receipt["colour_seam"],
            "colour_support":receipt["colour_support"]}
    if "prusa_offline_multi_colour" in payload:
        from .prusa_offline_contract import validate_prusa_offline_multi_colour_inputs
        details=payload["prusa_offline_multi_colour"]
        receipt=validate_prusa_offline_multi_colour_inputs(
            project=files["model"],printer=files["printer_profile"],
            filament=files["filament_profile"],process=files["process_profile"],
            tools=details["tools"],tower=details["tower"])
        files["prusa_offline_multi_colour"]={
            "tools":receipt["tools"],"tower":receipt["tower"]}
    if "creality_model_stls" in payload:
        if (payload["engine"] != "crealityprint" or model_format != "stl" or
                "filament_profiles" not in files):
            raise WorkerError("Creality multi-STL requires a native filament palette.")
        stls = payload["creality_model_stls"]
        tools = payload.get("creality_tool_ids")
        if (not isinstance(stls, list) or not 2 <= len(stls) <= 12 or
                not isinstance(tools, list) or len(tools) != len(stls) or
                any(type(tool) is not int or not 1 <= tool <= len(files["filament_profiles"])
                    for tool in tools) or len(set(tools)) < 2):
            raise WorkerError("Invalid Creality multi-STL model/tool mapping.")
        decoded = []
        for entry in stls:
            if not isinstance(entry, str) or len(entry) > ((MAX_MODEL_BYTES + 2)//3)*4 + 8:
                raise WorkerError("Invalid Creality multi-STL model size.")
            try:
                raw = base64.b64decode(entry, validate=True)
            except (ValueError, base64.binascii.Error):
                raise WorkerError("Invalid Creality multi-STL model encoding.") from None
            if not raw or len(raw) > MAX_MODEL_BYTES:
                raise WorkerError("Invalid Creality multi-STL model size.")
            from .stl_validation import validate_stl
            validate_stl(raw)
            decoded.append(raw)
        if decoded[0] != files["model"]:
            raise WorkerError("Creality first model does not match job input.")
        files["creality_model_stls"] = decoded
        files["creality_tool_ids"] = tools
    elif "creality_tool_ids" in payload:
        raise WorkerError("Creality tool assignments require native STL models.")
    elegoo_seam_negative = payload.get("elegoo_seam_negative_project") is True
    if "elegoo_seam_negative_project" in payload and (
            not elegoo_seam_negative or payload["engine"] != "elegooslicer"
            or payload.get("native_modifier_project") is not True
            or model_format != "3mf"
            or any(key in payload for key in (
                "filament_profiles", "elegoo_seam_modifier_project",
                "elegoo_colour_layer_project", "elegoo_colour_support_project",
                "elegoo_colour_semantic_project", "elegoo_multi_support_project",
                "snapmaker_painted_project", "creality_native_project"))):
        raise WorkerError("Unverified Elegoo seam/negative-volume worker contract.")
    elegoo_seam_modifier = payload.get("elegoo_seam_modifier_project") is True
    if "elegoo_seam_modifier_project" in payload and (
            not elegoo_seam_modifier or payload["engine"] != "elegooslicer"
            or payload.get("native_modifier_project") is not True
            or model_format != "3mf"
            or any(key in payload for key in ("filament_profiles",
                "elegoo_colour_support_project", "elegoo_colour_semantic_project",
                "elegoo_multi_support_project", "snapmaker_painted_project",
                "elegoo_seam_negative_project"))):
        raise WorkerError("Unverified Elegoo seam/positive-modifier worker contract.")
    if "native_modifier_project" in payload:
        # This is a distinct single-material contract. Neither a 2+ tool
        # palette nor an arbitrary uploaded native project can request it.
        approved = _native_modifier_version(payload["engine"], payload["engine_version"])
        if (payload["native_modifier_project"] is not True
                or not approved
                or model_format != "3mf"
                or any(key in payload for key in (
                    "creality_native_project", "creality_model_stls",
                    "creality_tool_ids"))
                or ("filament_profiles" in payload and
                    payload.get("anycubic_painted_modifier_research") is not True
                    and payload.get("anycubic_painted_region_project") is not True)):
            raise WorkerError("Unverified modifier project execution contract.")
        if payload["engine"] == "crealityprint":
            from .creality_modifier_validation import validate_creality_modifier_project
            validate_creality_modifier_project(files["model"])
        elif (payload.get("anycubic_painted_modifier_research") is True
              or payload.get("anycubic_painted_region_project") is True):
            from .modifier_3mf_validation import validate_modifier_fixture_3mf
            qualified = payload.get("anycubic_painted_region_project") is True
            validate_modifier_fixture_3mf(
                files["model"], allow_base_colour=True,
                allow_painted_negative_probe=qualified)
            if qualified:
                from .modifier_gcode_audit import modifier_bounds
                _, types = modifier_bounds(files["model"], "anycubicslicernext",
                                           include_kinds=True)
                if len(types) != 1 or types[0] not in ("modifier_part", "negative_part"):
                    raise WorkerError("Unqualified Anycubic painted region geometry.")
                files["anycubic_painted_region_project"] = True
                files["anycubic_painted_negative_project"] = types[0] == "negative_part"
        else:
            validate_worker_3mf(files["model"], allow_native_modifier_fixture=True,
                                snapmaker_single_material=(payload["engine"] == "snapmakerorca"
                                    or elegoo_seam_modifier or elegoo_seam_negative
                                    or payload.get("anycubic_region_seam_project") is True))
            if elegoo_seam_modifier:
                from .modifier_3mf_validation import validate_elegoo_seam_modifier_3mf
                validate_elegoo_seam_modifier_3mf(files["model"])
            if elegoo_seam_negative:
                from .modifier_3mf_validation import validate_elegoo_seam_negative_3mf
                validate_elegoo_seam_negative_3mf(files["model"])
        if payload.get("anycubic_region_seam_project") is True:
            from .modifier_3mf_validation import validate_anycubic_seam_region_3mf
            validate_anycubic_seam_region_3mf(files["model"])
        files["native_modifier_project"] = True
        if payload.get("anycubic_painted_modifier_research") is True:
            files["anycubic_painted_modifier_research"] = True
        if elegoo_seam_modifier:
            files["elegoo_seam_modifier_project"] = True
        if elegoo_seam_negative:
            files["elegoo_seam_negative_project"] = True
    if "snapmaker_painted_project" in payload:
        if (payload["snapmaker_painted_project"] is not True or
                payload["engine"] != "snapmakerorca" or
                model_format != "3mf" or not 2 <= len(files.get("filament_profiles",[])) <= 4 or
                any(key in payload for key in (
                    "native_modifier_project","creality_native_project",
                    "creality_model_stls","orca_streamed_plate"))):
            raise WorkerError("Unsupported native Snapmaker painted project.")
        from .snapmaker_component_validation import validate_snapmaker_painted_components
        project_kind = validate_snapmaker_painted_components(
            files["model"],printer=files["printer_profile"],
            process=files["process_profile"],
            filaments=files["filament_profiles"])
        files["snapmaker_painted_project"] = True
        if project_kind in ("painted_region", "painted_multi_region"):
            files["snapmaker_painted_region"] = True
    if "elegoo_multi_support_project" in payload:
        if (payload["elegoo_multi_support_project"] is not True
                or payload["engine"] != "elegooslicer"
                or model_format != "3mf"
                or "filament_profiles" in files
                or any(key in payload for key in (
                    "native_modifier_project", "snapmaker_painted_project",
                    "elegoo_colour_support_project", "creality_native_project",
                    "orca_streamed_plate", "creality_model_stls",
                    "creality_tool_ids"))):
            raise WorkerError("Unsupported native Elegoo two-model support contract.")
        try:
            native_process = json.loads(files["process_profile"])
        except (ValueError, UnicodeError):
            raise WorkerError("Invalid Elegoo painted-support native process.") from None
        if (not isinstance(native_process, dict)
                or str(native_process.get("enable_support")) != "1"
                or native_process.get("support_type") != "normal(manual)"):
            raise WorkerError(
                "Elegoo two-model support requires exact native manual-support process settings.")
        files["elegoo_multi_support_project"] = True
    if "elegoo_multi_semantic_project" in payload:
        if (payload["elegoo_multi_semantic_project"] is not True
                or payload["engine"] != "elegooslicer"
                or model_format != "3mf" or "filament_profiles" in files
                or any(key in payload for key in (
                    "native_modifier_project", "snapmaker_painted_project",
                    "elegoo_multi_support_project", "elegoo_colour_support_project",
                    "elegoo_colour_semantic_project", "elegoo_colour_layer_project",
                    "elegoo_seam_modifier_project", "elegoo_seam_negative_project",
                    "creality_native_project", "orca_streamed_plate",
                    "creality_model_stls", "creality_tool_ids"))):
            raise WorkerError("Unverified Elegoo independent multi-source semantic contract.")
        # Set the signed eligibility mode first; common 3MF validation must
        # enforce archive/member/geometry limits before paint XML inspection.
        files["elegoo_multi_semantic_project"] = True
    if "elegoo_colour_semantic_project" in payload:
        mode = payload["elegoo_colour_semantic_project"]
        if (mode not in ("seam", "fuzzy") or payload["engine"] != "elegooslicer"
                or model_format != "3mf"
                or len(files.get("filament_profiles", [])) != 2
                or any(key in payload for key in ("native_modifier_project", "snapmaker_painted_project",
                    "elegoo_colour_support_project", "elegoo_multi_support_project", "creality_native_project",
                    "orca_streamed_plate", "creality_model_stls", "creality_tool_ids"))):
            raise WorkerError("Unsupported native Elegoo CANVAS semantic contract.")
        files["elegoo_colour_semantic_project"] = mode
    if "elegoo_colour_layer_project" in payload:
        if (payload["elegoo_colour_layer_project"] is not True
                or payload["engine"] != "elegooslicer"
                or model_format != "3mf"
                or len(files.get("filament_profiles", [])) not in (2, 4)
                or any(key in payload for key in (
                    "native_modifier_project", "snapmaker_painted_project",
                    "elegoo_colour_support_project", "elegoo_colour_semantic_project",
                    "elegoo_multi_support_project", "elegoo_seam_modifier_project",
                    "creality_native_project", "orca_streamed_plate",
                    "creality_model_stls", "creality_tool_ids"))):
            raise WorkerError("Unsupported Elegoo colour variable-layer contract.")
        if len(files["filament_profiles"]) == 4:
            native_process = json.loads(files["process_profile"])
            if not isinstance(native_process, dict) or str(native_process.get("enable_prime_tower")) != "0":
                raise WorkerError("Elegoo four-colour variable layers require a disabled prime tower.")
        files["elegoo_colour_layer_project"] = True
    if "elegoo_colour_support_project" in payload:
        if (payload["elegoo_colour_support_project"] is not True
                or payload["engine"] != "elegooslicer"
                or model_format != "3mf"
                or len(files.get("filament_profiles", [])) not in (2, 4)
                or any(key in payload for key in (
                    "native_modifier_project", "snapmaker_painted_project",
                    "creality_native_project", "orca_streamed_plate",
                    "creality_model_stls", "creality_tool_ids"))):
            raise WorkerError("Unsupported native Elegoo combined colour/support contract.")
        files["elegoo_colour_support_project"] = True
    if "independent_objects" in payload:
        from .independent_plate import ENGINES
        count = payload["independent_objects"]
        if (type(count) is not int or not 1 <= count <= 200
                or payload["engine"] not in ENGINES or model_format != "3mf"
                or set(payload) - expected - {"model_format", "independent_objects",
                                              "slice_timeout_seconds", "anycubic_native_project"}
                or (payload["engine"] == "anycubicslicernext") !=
                   (payload.get("anycubic_native_project") is True)):
            raise WorkerError("Unsupported independent model slicing contract.")
        files["independent_objects"] = count
    if "creality_native_project" in payload:
        from .creality_project_validation import (
            EXPANDED_CONTRACT, EXPANDED_PALETTES, PLAIN_CONTRACT,
            is_expanded_creality_version, is_plain_creality_version, validate_creality_project,
        )
        mode = payload["creality_native_project"]
        plain = mode == PLAIN_CONTRACT
        expanded = mode == EXPANDED_CONTRACT
        count = len(files.get("filament_profiles", []))
        version = payload["engine_version"]
        if (payload["engine"] != "crealityprint" or model_format != "3mf"
                or "native_modifier_project" in payload
                or "creality_model_stls" in payload or "creality_tool_ids" in payload
                or (plain and (not is_plain_creality_version(version) or "filament_profiles" in payload))
                or (expanded and (not is_expanded_creality_version(version) or count not in EXPANDED_PALETTES))
                or (not plain and not expanded and (mode is not True or count != 2))):
            raise WorkerError("Invalid Creality project slicing contract.")
        validate_creality_project(
            files["model"], native_tool_count=1 if plain else count,
            expected_version=version if plain or expanded else None,
            expanded=expanded)
        files["creality_native_project"] = (f"{mode}:{count}:{version}" if expanded else
            "plain-v1:8.0.0" if plain and version == "8.0.0" else mode)
    elif model_format == "3mf" and payload["engine"] == "prusaslicer":
        if not (files.get("prusa_offline_mmu") or files.get("prusa_offline_xl") or files.get("prusa_offline_colour") or
                files.get("prusa_offline_xl_colour") or
                files.get("prusa_offline_multi_colour")):
            from .prusa_3mf_validation import validate_prusa_native_3mf
            if "independent_objects" in files:
                validate_prusa_native_3mf(files["model"], independent_objects=files["independent_objects"])
            else:
                validate_prusa_native_3mf(files["model"])
    elif model_format == "3mf" and not files.get("native_modifier_project") and not streamed and not files.get("snapmaker_painted_project"):
        options = {"native_tool_count": len(files["filament_profiles"])
                   if "filament_profiles" in files else None}
        if payload["engine"] == "bambustudio":
            options["allow_bambu_project"] = True
            if "filament_profiles" in files:
                options["allow_bambu_combined_paint"] = True
                options["allow_bambu_layer_ranges"] = True
        if payload["engine"] == "anycubicslicernext" and payload.get("anycubic_native_project") is True:
            options["allow_anycubic_semantics"] = True
        if payload["engine"] == "snapmakerorca":
            options["snapmaker_single_material" if "filament_profiles" not in files else "allow_snapmaker_semantics"] = True
        if files.get("elegoo_colour_semantic_project"):
            options["elegoo_research_colour_semantic"] = ("paint_seam" if files["elegoo_colour_semantic_project"] == "seam" else "paint_fuzzy_skin")
        if files.get("elegoo_colour_support_project"):
            options["allow_elegoo_research_colour_support"] = True
        if files.get("elegoo_colour_layer_project"):
            options["allow_elegoo_colour_layer_ranges"] = True
        if files.get("elegoo_multi_support_project") or files.get("elegoo_multi_semantic_project"):
            options["snapmaker_single_material"] = True
        if "independent_objects" in files:
            options["independent_objects"] = files["independent_objects"]
        validate_worker_3mf(files["model"], **options)
        if files.get("elegoo_multi_semantic_project"):
            from .elegoo_multi_semantic_validation import validate_elegoo_multi_semantic_3mf
            kinds = validate_elegoo_multi_semantic_3mf(files["model"])
            if "paint_supports" in kinds:
                try:
                    process = json.loads(files["process_profile"])
                except (ValueError, UnicodeError):
                    raise WorkerError("Invalid Elegoo multi-model native process.") from None
                if (not isinstance(process, dict)
                        or str(process.get("enable_support")) != "1"
                        or process.get("support_type") != "normal(manual)"):
                    raise WorkerError("Elegoo independent support requires native manual-support process.")
        if files.get("elegoo_multi_support_project"):
            from .elegoo_multi_support_research import validate_elegoo_multi_support_research
            validate_elegoo_multi_support_research(files["model"])
    if payload.get("anycubic_native_project") is True:
        # The backend maps the semantic paint controls; independently make
        # sure the native process actually enables those source 3MF facets.
        # Otherwise a valid archive could silently slice without the
        # requested support, seam or painted-only fuzzy effect.
        from .anycubic_process_contract import validate_anycubic_semantic_process
        semantics = validate_anycubic_semantic_process(
            files["model"], files["process_profile"], version=payload["engine_version"],
            native_tool_count=len(files.get("filament_profiles") or []))
        if semantics["independent_support_models"]:
            from .engine_registry import ENGINE_STORE
            from .engine_compatibility_qualification import (
                ANYCUBIC_REVIEWED_NATIVE_3MF, installed_native_features_pass)
            if not installed_native_features_pass(
                    ENGINE_STORE, configured_engines(), "anycubicslicernext",
                    payload["engine_version"], ANYCUBIC_REVIEWED_NATIVE_3MF |
                    {"independent_support_models"}):
                raise WorkerError("Independent Anycubic support requires reviewed native A/B evidence.")
        if len(files.get("filament_profiles") or []) > 4:
            from .anycubic_native_feature_admission import validate_expanded_plain_project
            from .anycubic_native_project import expanded_tool_process
            validate_expanded_plain_project(files["model"])
            expanded_tool_process(json.loads(files["printer_profile"]),
                                  json.loads(files["process_profile"]),
                                  len(files["filament_profiles"]))
        if payload.get("anycubic_native_project") is True:
            # Every runtime, including the historical 2.0.0.7 research build,
            # requires source-specific exact native deposition/effect evidence.
            # Inspect the validated source, not client-selected feature
            # flags, and check each native effect against the active ELF.
            from .anycubic_native_feature_admission import (
                required_anycubic_native_features, validate_anycubic_independent_tower)
            from .engine_registry import ENGINE_STORE
            from .engine_compatibility_qualification import installed_native_features_pass
            required = required_anycubic_native_features(files["model"])
            validate_anycubic_independent_tower(
                required, json.loads(files["process_profile"]))
            if semantics["independent_support_models"]:
                required = (required - {"combined_features"}) | {"independent_support_models"}
            if not installed_native_features_pass(
                    ENGINE_STORE, configured_engines(), "anycubicslicernext",
                    payload["engine_version"], required):
                raise WorkerError(
                    "Selected Anycubic runtime lacks reviewed native evidence "
                    "for one or more source-project features.")
        if "anycubic_tower_flush" in payload:
            from .anycubic_tower_flush import (
                map_native_tower_flush, source_tower_exclusions, validate_tower_flush_request)
            request = validate_tower_flush_request(payload["anycubic_tower_flush"])
            source_tower_exclusions(files["model"])
            process = json.loads(files["process_profile"])
            # The explicit tower-purge request opts into enabling the tower;
            # width, position, other settings and machine scripts are preserved.
            process = {**process, "enable_prime_tower": "1"}
            printer, process = map_native_tower_flush(
                json.loads(files["printer_profile"]), process,
                [json.loads(f) for f in files.get("filament_profiles", [])], **request)
            files["printer_profile"] = json.dumps(printer).encode("utf-8")
            files["process_profile"] = json.dumps(process).encode("utf-8")
            files["anycubic_tower_flush"] = request
        files["anycubic_native_project"] = True
    if payload.get("anycubic_region_seam_project") is True:
        files["anycubic_region_seam_project"] = True
    return files


class Handler(BaseHTTPRequestHandler):
    server_version = "MakerVaultSlicerWorker/0"

    def log_message(self, format, *args):
        # Avoid logging tokens, private filenames or raw source.
        pass

    def _json(self, status, value):
        body = json.dumps(value, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        try:
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            # Health probe may disconnect during cold native verification.
            return

    def _slice_result(self, data, receipt_bytes):
        # Keep the existing wire JSON, but avoid a full base64 string and an
        # additional full JSON bytes buffer for a potentially large result.
        metadata = json.dumps({
            "status": "completed", "bytes": receipt_bytes,
            "sha256": hashlib.sha256(data).hexdigest(),
        }, separators=(",", ":")).encode("utf-8")
        prefix, suffix = metadata[:-1] + b',"gcode":"', b'"}'
        encoded_length = 4 * ((len(data) + 2) // 3)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(prefix) + encoded_length + len(suffix)))
        # Only the final block may have base64 padding.
        block_size = 192 * 1024
        view = memoryview(data)
        try:
            self.end_headers()
            self.wfile.write(prefix)
            for start in range(0, len(view), block_size):
                self.wfile.write(base64.b64encode(view[start:start + block_size]))
            self.wfile.write(suffix)
        except (BrokenPipeError, ConnectionResetError):
            return

    def _job_progress(self, job_id):
        token = os.environ.get("SLICER_WORKER_TOKEN", "")
        supplied = self.headers.get("Authorization", "")
        if (len(token) < 32
                or not hmac.compare_digest(supplied.encode("latin-1"), ("Bearer " + token).encode("utf-8"))):
            return self._json(403, {"error": "Worker request is unauthorized."})
        try:
            if str(uuid.UUID(job_id)) != job_id:
                raise ValueError
        except ValueError:
            return self._json(404, {"error": "Not found."})
        frame = get_progress(job_id)
        if frame is None:
            return self._json(404, {"error": "No native progress available."})
        return self._json(200, frame)

    def do_GET(self):
        match = re.fullmatch(r"/v1/jobs/([0-9a-f-]{36})/progress", self.path)
        if match:
            return self._job_progress(match[1])
        if self.path != "/health":
            return self._json(404, {"error": "Not found."})
        engines = configured_engines()
        current = next(iter(engines.values()), None) if len(engines) == 1 else None
        return self._json(200, {
            "ready": bool(engines), "engine": current["engine"] if current else None,
            "version": current["version"] if current else None,
            "binary_sha256": current["binary_sha256"] if current else None,
            "engines": {key: {"version": value["version"],
                              "binary_sha256": value["binary_sha256"], "ready": True}
                        for key, value in engines.items()},
        })

    def do_POST(self):
        if self.path == "/v1/cura-preview":
            # Legacy single-engine workers cannot run the Cura protocol.
            if not CURA_PREVIEW_SANDBOXED:
                return self._json(404, {"error": "Cura slicing is not available on this worker."})
            from backend.core.slicer_cura_preview_contract import cura_workbench_enabled
            if not cura_workbench_enabled():
                return self._json(404, {"error": "Cura preview is not enabled."})
            from .cura_preview_service import serve_cura_preview
            return serve_cura_preview(self, SLICE_SLOT)
        if self.path not in {"/v1/slice", "/v1/prusa3/profiles"}:
            return self._json(404, {"error": "Not found."})
        engines = configured_engines()
        if not engines:
            return self._json(503, {"error": "No verified slicing engine is installed."})
        supplied = self.headers.get("Authorization", "")
        expected = "Bearer " + next(iter(engines.values()))["token"]
        if not hmac.compare_digest(supplied, expected):
            return self._json(403, {"error": "Worker request is unauthorized."})
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        request_limit = max(MAX_REQUEST_BYTES, model_input_budget() * 2 + 12 * 1024 * 1024)
        if self.headers.get("X-MakerVault-Streamed-Orca") == "v1":
            from .streamed_orca_validation import streamed_orca_memory_budget
            request_limit = max(0, streamed_orca_memory_budget() // 6 + 4 * 1024 * 1024)
        if self.path == "/v1/prusa3/profiles":
            request_limit = 4096
        if not 0 < length <= request_limit:
            return self._json(413, {"error": "Invalid or oversized request."})
        if not SLICE_SLOT.acquire(blocking=False):
            return self._json(429, {"error": "Worker is already processing a slice."})
        stage = "validating request"
        try:
            self.connection.settimeout(30)
            request = json.loads(self.rfile.read(length))
            if not isinstance(request, dict):
                raise WorkerError("Job request must be a JSON object.")
            current = engines.get(request.get("engine"))
            if not current or request.get("engine_version") != current["version"]:
                raise WorkerError("Requested engine/version is unavailable.")
            stage = "validating model and profile payloads"
            if self.path == "/v1/prusa3/profiles":
                from .prusa3_worker_contract import query_prusa3_profiles
                if current["engine"] != "prusaslicer" or not current["version"].startswith("3."):
                    raise WorkerError("Requested Prusa 3 profile catalogue is unavailable.")
                with tempfile.TemporaryDirectory(prefix="makervault-prusa3-profiles-") as tmp:
                    result = query_prusa3_profiles(current, Path(tmp), request)
                if len(json.dumps(result, separators=(",", ":")).encode()) > 8 * 1024 * 1024:
                    raise WorkerError("Prusa 3 profile catalogue exceeds limits.")
                return self._json(200, result)
            if current["engine"] == "prusaslicer" and current["version"].startswith("3."):
                from .prusa3_worker_contract import run_prusa3_job
                if self.headers.get("X-MakerVault-Streamed-Orca"):
                    raise WorkerError("Invalid Prusa 3 request envelope.")
                with tempfile.TemporaryDirectory(prefix="makervault-prusa3-") as tmp:
                    data = run_prusa3_job(current, Path(tmp), request)
                return self._slice_result(data, len(data))
            files = _decode_payload(request)
            if ((self.headers.get("X-MakerVault-Streamed-Orca") == "v1")
                    != bool(files.get("orca_streamed_plate"))):
                raise WorkerError("Unverified streamed Orca request envelope.")
            with tempfile.TemporaryDirectory(prefix="makervault-slice-") as tmp:
                workdir = Path(tmp)
                extension = ".json" if current["engine"] in {"orcaslicer", "crealityprint", "bambustudio", "snapmakerorca", "elegooslicer", "anycubicslicernext"} else ".ini"
                for field, name in (
                    ("model", "input." + files["model_format"]), ("printer_profile", "printer" + extension),
                    ("filament_profile", "filament" + extension),
                    ("process_profile", "process" + extension),
                ):
                    (workdir / name).write_bytes(files[field])
                if "filament_profiles" in files:
                    for index, native in enumerate(files["filament_profiles"]):
                        (workdir / ("filament-" + str(index) + ".json")).write_bytes(native)
                if "independent_objects" in files:
                    (workdir / "independent-plate.marker").write_text(str(files["independent_objects"]))
                if files.get("creality_native_project"):
                    mode = files["creality_native_project"]
                    (workdir / "creality-native-project.marker").write_text(
                        "v1" if mode is True else mode)
                if files.get("native_modifier_project"):
                    (workdir / "native-modifier-project.marker").write_text("v1")
                if (files.get("anycubic_painted_modifier_research") or
                        files.get("anycubic_painted_region_project")):
                    # The internal signed worker path uses the same tightly
                    # validated exact two-tool 3MF conversion.
                    (workdir / "anycubic-modifier-colour-research.marker").write_bytes(b"v1")
                if files.get("anycubic_painted_negative_project"):
                    (workdir / "anycubic-painted-negative-probe.marker").write_bytes(b"probe-v1")
                if files.get("elegoo_seam_modifier_project"):
                    (workdir / "elegoo-seam-modifier.marker").write_bytes(b"v1")
                if files.get("elegoo_seam_negative_project"):
                    (workdir / "elegoo-seam-negative.marker").write_bytes(b"v1")
                if current["engine"] == "snapmakerorca":
                    (workdir / "snapmaker-runtime.marker").write_text("v1")
                if files.get("snapmaker_painted_project"):
                    (workdir / "snapmaker-painted-project.marker").write_text("v1")
                if files.get("elegoo_multi_semantic_project"):
                    (workdir / "elegoo-multi-semantic.marker").write_bytes(b"v1")
                if files.get("elegoo_multi_support_project"):
                    # This explicit server-side contract was validated above.
                    # No untrusted caller can create markers in worker scratch.
                    (workdir / "elegoo-multi-support-research.marker").write_bytes(b"v1")
                if files.get("elegoo_colour_semantic_project"):
                    (workdir / ("elegoo-colour-" + files["elegoo_colour_semantic_project"] + "-research.marker")).write_text("v1")
                if files.get("elegoo_colour_layer_project"):
                    (workdir / "elegoo-colour-layers.marker").write_bytes(b"v1")
                if files.get("elegoo_colour_support_project"):
                    # Only the authenticated, independently validated worker
                    # contract may activate the existing strict native marker.
                    (workdir / "elegoo-colour-support-research.marker").write_text("v1")
                if files.get("creality_placed_stl"):
                    (workdir / "creality-placed-stl.marker").write_text("v1")
                if files.get("orca_streamed_plate"):
                    (workdir / "orca-streamed-plate.marker").write_text("v1")
                if files.get("prusa_placed_stl"):
                    (workdir / "prusa-placed-stl.marker").write_text("v1")
                if files.get("prusa_offline_mmu"):
                    (workdir / "prusa-offline-mmu.marker").write_text("v1")
                if files.get("prusa_offline_xl"):
                    (workdir / "prusa-offline-xl.marker").write_text("v1")
                if files.get("prusa_offline_colour") or (files.get("prusa_offline_multi_colour") or {}).get("tower") is not None:
                    (workdir / "prusa-offline-colour.marker").write_text("v1")
                if files.get("prusa_offline_multi_colour") and files["prusa_offline_multi_colour"]["tower"] is None:
                    (workdir / "prusa-offline-xl-colour.marker").write_text("v1")
                if files.get("prusa_offline_xl_colour"):
                    (workdir / "prusa-offline-xl-colour.marker").write_text("v1")

                if "creality_model_stls" in files:
                    for index, raw in enumerate(files["creality_model_stls"]):
                        (workdir / ("input-" + str(index) + ".stl")).write_bytes(raw)
                    (workdir / "creality-material-map.json").write_text(
                        json.dumps({"model_count": len(files["creality_model_stls"]),
                                    "filament_count": len(files["filament_profiles"]),
                                    "tool_ids": files["creality_tool_ids"]}))
                stage = "running slicer engine"
                runner = {"orcaslicer": run_orca,
                          "snapmakerorca": run_orca,
                          "elegooslicer": run_orca,
                          "anycubicslicernext": run_orca,
                          "crealityprint": run_creality,
                          "prusaslicer": run_prusa,
                          "bambustudio": run_bambu}[current["engine"]]
                if (current["engine"] == "prusaslicer" and
                        (files.get("prusa_offline_mmu") or
                         files.get("prusa_offline_colour") or
                         (files.get("prusa_offline_multi_colour") or {}).get("tower") is not None)):
                    from .prusa_gcode_audit import run_prusa_mmu_with_numeric_recheck
                    output_audit=None
                    if (files.get("prusa_offline_multi_colour") or {}).get("tower") is not None:
                        from .prusa_multi_colour import audit_prusa_multi_colour_worker_output
                        output_audit=lambda candidate: audit_prusa_multi_colour_worker_output(
                            candidate,files)
                    receipt, data = run_prusa_mmu_with_numeric_recheck(
                        runner, current["binary"], workdir,
                        timeout_seconds=files["slice_timeout_seconds"],
                        max_bytes=gcode_output_budget(),output_audit=output_audit,
                        retry_native_failure=bool((files.get("prusa_offline_colour") or {}).get("partial_planar_xy")))
                else:
                    if supports_progress(current["engine"], current["version"]):
                        runner = partial(run_with_native_progress, str(uuid.UUID(request["job_id"])), runner)
                    receipt = runner(current["binary"], workdir,
                                     timeout_seconds=files["slice_timeout_seconds"],
                                     **({"version": current["version"]} if current["engine"] == "bambustudio" else
                                        ({"native_family": "anycubic",
                                          **({"anycubic_project_version": current["version"],
                                              "experimental_no_arrange": bool(files.get("anycubic_tower_flush")),
                                              "anycubic_semantic_research": (not files.get("native_modifier_project")
                                                  and len(files.get("filament_profiles") or []) <= 4),
                                              "anycubic_region_seam_research": bool(files.get("anycubic_region_seam_project")),
                                              "anycubic_modifier_colour_research": bool(
                                                  files.get("anycubic_painted_modifier_research")
                                                  or files.get("anycubic_painted_region_project")),
                                              "anycubic_painted_negative_probe": bool(
                                                  files.get("anycubic_painted_negative_project"))}
                                             if files.get("anycubic_native_project") else {})}
                                         if current["engine"] == "anycubicslicernext" else {})))
                    data = (workdir / "output.gcode").read_bytes()
                    if not data or len(data) > gcode_output_budget():
                        raise WorkerError("Generated G-code exceeded the output size limit.")
                stage = "validating generated G-code"
                if current["engine"] == "prusaslicer":
                    from .prusa_gcode_audit import audit_prusa_positive_e
                    audit_prusa_positive_e(data)
                if files.get("prusa_offline_mmu"):
                    from .prusa_material_gcode_audit import audit_prusa_material_model_gcode
                    details = files["prusa_offline_mmu"]
                    audit_prusa_material_model_gcode(
                        data, files["model"], printer_ini=files["printer_profile"],
                        tools=details["tools"], tower=details["tower"],
                        process_ini=files["process_profile"])
                if files.get("prusa_offline_colour"):
                    from .prusa_colour_gcode_audit import audit_prusa_offline_colour_gcode
                    details=files["prusa_offline_colour"]
                    if "tools" in details:
                        if details.get("dual_partial"):
                            from .prusa_dual_partial import audit_prusa_dual_partial_gcode
                            audit_prusa_dual_partial_gcode(
                                data,files["model"],
                                printer_ini=files["printer_profile"],
                                tools=details["tools"],tower=details["tower"])
                        else:
                            from .prusa_colour_gcode_audit import audit_prusa_dual_colour_gcode
                            audit_prusa_dual_colour_gcode(
                                data,files["model"],
                                printer_ini=files["printer_profile"],
                                tools=details["tools"],tower=details["tower"])
                    elif details.get("partial_wall"):
                        from .prusa_partial_surface import audit_prusa_partial_wall_gcode
                        audit_prusa_partial_wall_gcode(
                            data, files["model"], tool=details["tool"],
                            tower=details["tower"],
                        process_ini=files["process_profile"])
                    elif details.get("partial_top"):
                        from .prusa_top_surface import audit_prusa_partial_top_gcode
                        audit_prusa_partial_top_gcode(
                            data, files["model"], tool=details["tool"],
                            tower=details["tower"])
                    elif details.get("partial_curved"):
                        from .prusa_curved_surface import audit_prusa_curved_surface_gcode
                        audit_prusa_curved_surface_gcode(
                            data, files["model"], tool=details["tool"],
                            tower=details["tower"])
                    elif details.get("partial_planar_xy"):
                        from .prusa_curved_surface import audit_prusa_curved_surface_gcode
                        audit_prusa_curved_surface_gcode(
                            data, files["model"], tool=details["tool"],
                            tower=details["tower"],allow_planar=True)
                    else:
                        audit_prusa_offline_colour_gcode(
                            data,files["model"],printer_ini=files["printer_profile"],
                            tool=details["tool"],tower=details["tower"])
                    # A painted infill modifier can be present without a
                    # cavity. Audit *every* signed native region, not only the
                    # two-volume compound path.
                    from .prusa_colour_compound import audit_prusa_painted_volume_effects
                    audit_prusa_painted_volume_effects(data, files["model"])
                    if details.get("colour_fuzzy"):
                        from .prusa_colour_fuzzy import audit_prusa_colour_fuzzy_gcode
                        audit_prusa_colour_fuzzy_gcode(data,files["model"])
                    if details.get("colour_seam"):
                        from .prusa_colour_seam import audit_prusa_colour_seam_gcode
                        audit_prusa_colour_seam_gcode(data,files["model"])
                    if details.get("colour_support"):
                        from .prusa_colour_support import audit_prusa_colour_support_gcode
                        audit_prusa_colour_support_gcode(data,files["model"])
                if files.get("prusa_offline_multi_colour"):
                    from .prusa_multi_colour import audit_prusa_multi_colour_worker_output
                    audit_prusa_multi_colour_worker_output(data,files)
                if files.get("prusa_offline_xl_colour"):
                    details=files["prusa_offline_xl_colour"]
                    if "tools" in details and len(details["tools"])==4:
                        from .prusa_four_wall_audit import audit_prusa_four_wall_gcode
                        audit_prusa_four_wall_gcode(
                            data,files["model"],printer_ini=files["printer_profile"],
                            tools=details["tools"])
                    elif "tools" in details:
                        if details.get("dual_partial"):
                            from .prusa_dual_partial import audit_prusa_dual_partial_gcode
                            audit_prusa_dual_partial_gcode(
                                data,files["model"],printer_ini=files["printer_profile"],
                                tools=details["tools"],tower=None)
                        else:
                            from .prusa_colour_gcode_audit import audit_prusa_dual_colour_gcode
                            audit_prusa_dual_colour_gcode(
                                data,files["model"],printer_ini=files["printer_profile"],
                                tools=details["tools"],tower=None)
                    elif details.get("partial_wall"):
                        from .prusa_partial_surface import audit_prusa_partial_wall_gcode
                        audit_prusa_partial_wall_gcode(
                            data, files["model"], tool=details["tool"])
                    elif details.get("partial_top"):
                        from .prusa_top_surface import audit_prusa_partial_top_gcode
                        audit_prusa_partial_top_gcode(
                            data, files["model"], tool=details["tool"])
                    elif details.get("partial_slanted"):
                        from .prusa_slanted_surface import audit_prusa_slanted_surface_gcode
                        audit_prusa_slanted_surface_gcode(
                            data, files["model"], tool=details["tool"])
                    elif details.get("partial_curved"):
                        from .prusa_curved_surface import audit_prusa_curved_surface_gcode
                        audit_prusa_curved_surface_gcode(
                            data, files["model"], tool=details["tool"])
                    elif details.get("partial_planar_xy"):
                        from .prusa_curved_surface import audit_prusa_curved_surface_gcode
                        audit_prusa_curved_surface_gcode(
                            data, files["model"], tool=details["tool"],
                            allow_planar=True)
                    else:
                        from .prusa_colour_gcode_audit import audit_prusa_xl_colour_gcode
                        audit_prusa_xl_colour_gcode(
                            data,files["model"],printer_ini=files["printer_profile"],
                            tool=details["tool"])
                    from .prusa_colour_compound import audit_prusa_painted_volume_effects
                    audit_prusa_painted_volume_effects(data, files["model"])
                    if details.get("painted_layers"):
                        from .prusa_multi_colour import audit_prusa_multi_colour_gcode
                        audit_prusa_multi_colour_gcode(
                            data,files["model"],printer_ini=files["printer_profile"],
                            tower=None,process_ini=files["process_profile"])
                if files.get("prusa_offline_xl"):
                    from .prusa_material_gcode_audit import audit_prusa_material_model_gcode
                    audit_prusa_material_model_gcode(
                        data, files["model"], printer_ini=files["printer_profile"],
                        tools=files["prusa_offline_xl"]["tools"],
                        process_ini=files["process_profile"])
                if files.get("native_modifier_project") or files.get("snapmaker_painted_region"):
                    # A successful native CLI exit is not proof that every
                    # requested region was used in the generated toolpaths.
                    from .modifier_gcode_audit import audit_modifier_positive_e
                    translation_xy = (0.0, 0.0)
                    if (files.get("elegoo_seam_modifier_project") or
                            files.get("elegoo_seam_negative_project")):
                        from .elegoo_modifier_offset import nozzle_to_modifier_translation
                        translation_xy = nozzle_to_modifier_translation(
                            files["printer_profile"])
                    if current["engine"] == "bambustudio":
                        from .bambu_runner import verified_bambu_modifier_shift
                        translation_xy = verified_bambu_modifier_shift(
                            files["model"], workdir / "bambu-sliced.3mf")
                    audit_modifier_positive_e(
                        data, files["model"], current["engine"],
                        translation_xy=translation_xy)
                if (files.get("anycubic_painted_modifier_research") or
                        files.get("anycubic_painted_region_project")):
                    # Supplement the existing source-region positive-E audit.
                    # Two tool selections can otherwise be satisfied by
                    # depositing only on a purge tower, not the painted model.
                    from .anycubic_painted_modifier_audit import (
                        audit_anycubic_painted_modifier_model)
                    audit_anycubic_painted_modifier_model(data, files["model"])
                if "filament_profiles" in files:
                    expected = (set(tool - 1 for tool in files["creality_tool_ids"])
                                if "creality_tool_ids" in files
                                else expected_native_tools(files["model"]))
                    verify_multi_material_output(data, expected)
                if files.get("anycubic_tower_flush"):
                    from .anycubic_tower_flush import audit_native_tower_flush
                    audit_native_tower_flush(data, files["model"], **files["anycubic_tower_flush"])
                return self._slice_result(data, receipt["bytes"])
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError, WorkerError) as exc:
            # Only report a bounded diagnostic category, never command output,
            # profile JSON, private paths, bearer tokens or source filenames.
            safe_reasons = {
                "Native tower purge requires exact official binary evidence.": "anycubic-tower-purge-unqualified",
                "Native tower purge did not match every requested directional volume.": "anycubic-tower-purge-effect",
                "Native tower extrusion overlaps a model or leaves the bed.": "anycubic-tower-purge-overlap",
                "Native tower purge needs an enabled 60 mm tower and no model/support purge.": "anycubic-tower-purge-process",
                "Invalid Creality modifier upload size.": "creality-region-archive-invalid",
                "Unsafe Creality modifier XML declaration.": "creality-region-archive-invalid",
                "Malformed native Creality modifier XML.": "creality-region-archive-invalid",
                "Invalid native Creality modifier object identity.": "creality-region-graph-invalid",
                "Unsafe Creality modifier relationship.": "creality-region-graph-invalid",
                "Unsupported external modifier mesh relationship.": "creality-region-graph-invalid",
                "Invalid Creality native modifier model.": "creality-region-graph-invalid",
                "Unexpected modifier mesh units.": "creality-region-graph-invalid",
                "Invalid native Creality model generator.": "creality-region-graph-invalid",
                "Nonprinting modifier may not enter the build.": "creality-region-graph-invalid",
                "Invalid Creality modifier project identity.": "creality-region-metadata-invalid",
                "Unapproved Creality modifier project version.": "creality-region-metadata-invalid",
                "Unsafe native modifier metadata.": "creality-region-metadata-invalid",
                "Unexpected Creality modifier material tool.": "creality-region-metadata-invalid",
                "Unexpected Creality modifier settings entry.": "creality-region-metadata-invalid",
                "Unsafe Creality modifier plate.": "creality-region-metadata-invalid",
                "Unapproved Creality modifier plate setting.": "creality-region-metadata-invalid",
                "Invalid modifier target plate object.": "creality-region-metadata-invalid",
                "Unsafe Creality modifier plate item.": "creality-region-metadata-invalid",
                "Creality modifier native settings exceed nesting limit.": "creality-region-profiles-invalid",
                "Oversized native modifier project settings.": "creality-region-profiles-invalid",
                "Unsafe native modifier project setting.": "creality-region-profiles-invalid",
                "Oversized native modifier settings vector.": "creality-region-profiles-invalid",
                "Invalid native modifier project value.": "creality-region-profiles-invalid",
                "Oversized native modifier project field.": "creality-region-profiles-invalid",
                # Fixed worker-authored error strings only: never echo raw
                # native 3MF/project contents or private preset data.
                "Unsafe Creality modifier project archive.": "creality-region-archive-invalid",
                "Invalid Creality native modifier parent.": "creality-region-graph-invalid",
                "Invalid native external modifier object graph.": "creality-region-graph-invalid",
                "Unsafe Creality modifier external link.": "creality-region-graph-invalid",
                "Unsafe external modifier mesh identity.": "creality-region-graph-invalid",
                "Invalid external modifier mesh count.": "creality-region-graph-invalid",
                "Creality modifier part count mismatch.": "creality-region-parts-invalid",
                "Creality native region part type mismatch.": "creality-region-parts-invalid",
                "Unexpected Creality modifier settings sections.": "creality-region-metadata-invalid",
                "Creality modifier source object mapping is invalid.": "creality-region-metadata-invalid",
                "Creality modifier native metadata owner mismatch.": "creality-region-metadata-invalid",
                "Invalid native modifier profile vector.": "creality-region-profiles-invalid",
                "Invalid Creality modifier native palette.": "creality-region-profiles-invalid",
                "Unapproved native modifier process settings.": "creality-region-profiles-invalid",
                "Malformed Creality native modifier archive.": "creality-region-archive-invalid",
                "Invalid native region part-to-component mapping.": "creality-region-parts-invalid",
                "Unsafe native region component graph.": "creality-region-graph-invalid",

                "Generated G-code deposits material inside a requested negative volume.": "native-negative-deposition",
                "Requested native modifier has no model deposition in the generated G-code.": "native-modifier-no-deposition",
                "Unable to audit native modifier geometry.": "native-region-geometry-invalid",
                "Invalid Creality Print JSON profile.": "creality-profile-json-invalid",
                "Creality Print profile requires a self-contained, verified native preset.": "creality-profile-parent-unresolved",
                "Creality Print profile nesting exceeds the limit.": "creality-profile-structure-invalid",
                "Creality Print profile has too many properties.": "creality-profile-structure-invalid",
                "Creality Print profile contains too many entries.": "creality-profile-structure-invalid",
                "Creality Print native profile includes a blocked post-processing command.": "creality-post-processing-blocked",
                "Unsafe native profile setting.": "unsafe-profile-settings",
                "Verified Creality Print executable is unavailable.": "creality-engine-unavailable",
                "Creality Print output directory must not exist yet.": "creality-output-path-conflict",
                "Creality Print did not complete the CLI slice in time.": "creality-cli-timeout",
                "Creality Print failed to slice using the selected native profiles.": "creality-cli-exited",
                "Creality Print CLI could not initialise its headless Qt platform.": "creality-qt-platform-failed",
                "Creality Print CLI is missing a runtime library.": "creality-runtime-library-missing",
                "Creality Print CLI rejected a command-line option.": "creality-cli-option-invalid",
                "Creality Print CLI rejected its command-line parameters.": "creality-cli-parameters-invalid",
                "Creality Print CLI received conflicting commands.": "creality-cli-command-conflict",
                "Creality Print CLI did not recognise a slicing command.": "creality-cli-command-missing",
                "Creality Print CLI could not load a native preset.": "creality-native-preset-invalid",
                "Creality Print rejected its embedded 3MF project configuration.": "creality-native-project-invalid",
                "Creality Print rejected the 3MF project file version.": "creality-project-version-unsupported",
                "Creality Print rejected native 3MF slicing parameters during validation.": "creality-cli-validation-error",
                "Creality Print produced no safe output directory.": "creality-no-output-directory",
                "Creality Print did not produce exactly one supported G-code artifact.": "creality-unexpected-output-layout",
                "Creality Print G-code output is empty or oversized.": "creality-missing-gcode",
                "Creality Print output exceeds the G-code limit.": "output-too-large",
                "Creality Print produced unsupported binary G-code.": "invalid-gcode",
                "Creality Print worker could not launch the approved binary.": "creality-launch-failed",
                "OrcaSlicer failed. Check the engine-native profiles.": "engine-exited",
                "Reviewed Bambu Studio executable is unavailable.": "engine-unavailable",
                "Bambu Studio CLI rejected the native profiles or model.": "bambu-cli-exited",
                "Bambu Studio native runtime exited with status 126.": "bambu-runtime-exit-126",
                "Bambu Studio native CLI aborted with SIGABRT.": "bambu-cli-aborted",
                "Bambu generated unsupported binary or empty G-code.": "invalid-gcode",
                "Bambu native output must contain exactly one G-code plate.": "unexpected-output-layout",
                "Bambu native output includes an unexpected G-code plate.": "unexpected-output-layout",
                "Bambu combined painting needs an exact native project palette.": "validation-error",
                "Bambu multi-material 3MF requires native project settings.": "validation-error",
                "Bambu project settings require a bounded native palette.": "validation-error",
                "Unsafe Bambu project setting keys.": "validation-error",
                "Missing Bambu native preset identity.": "validation-error",
                "Bambu project palette does not match the native tool count.": "validation-error",
                "Invalid Bambu project filament colour.": "validation-error",
                "Invalid Bambu project nozzle diameter.": "validation-error",
                "Isolated worker could not execute Bambu Studio.": "engine-launch-failed",
                "Orca profile requires an unbundled parent preset; use a verified complete native profile bundle.": "unresolved-profile-parent",
                "OrcaSlicer produced no safe output directory.": "no-output-directory",
                "OrcaSlicer must produce exactly one G-code plate and only expected metadata.": "unexpected-output-layout",
                "Generated G-code exceeded the output size limit.": "output-too-large",
                "Requested engine/version is unavailable.": "engine-version-mismatch",
                "OrcaSlicer output is missing or exceeds its limit.": "missing-gcode",
                "Invalid native Orca JSON profile.": "invalid-profile-json",
                "Orca profile must be a JSON object.": "invalid-profile-json",
                "Native Orca profile nesting exceeds its limit.": "invalid-profile-structure",
                "Native Orca profile contains too many entries.": "invalid-profile-structure",
                "Unsafe Orca profile command or network setting.": "unsafe-profile-settings",
                "Approved OrcaSlicer binary is unavailable.": "engine-unavailable",
                "Invalid slicing job payload.": "invalid-job-payload",
                "Invalid job identifier.": "invalid-job-payload",
                "Unsupported isolated worker engine.": "engine-version-mismatch",
                "Unsupported model input format.": "unsupported-input-format",
                "Oversized or invalid slicing input.": "input-size-invalid",
                "Invalid slicing input encoding.": "input-encoding-invalid",
                "Invalid slicing input size.": "input-size-invalid",
                "Multi-filament requests require Orca 3MF and two to sixteen presets.": "native-palette-contract-invalid",
                "Creality multi-STL requires a native filament palette.": "native-palette-contract-invalid",
                "Invalid Creality multi-STL model/tool mapping.": "native-tool-use-mismatch",
                "Invalid Creality multi-STL model size.": "input-size-invalid",
                "Invalid Creality multi-STL model encoding.": "input-encoding-invalid",
                "Creality first model does not match job input.": "invalid-job-payload",
                "Creality tool assignments require native STL models.": "native-palette-contract-invalid",
                "Invalid native Creality multi-STL filament assignment.": "native-tool-use-mismatch",
                "Creality multi-STL material assignments cannot use 3MF.": "native-palette-contract-invalid",
                "Invalid native filament palette entry.": "native-palette-entry-invalid",
                "Invalid native filament palette encoding.": "native-palette-encoding-invalid",
                "Invalid native filament palette size.": "native-palette-size-invalid",
                "Job request must be a JSON object.": "invalid-job-payload",
                "Input STL failed structural validation.": "invalid-stl",
                "Input STL exceeds the isolated worker geometry budget.": "stl-capacity-limit",
                "Prusa STL model is invalid.": "invalid-stl",
                "Slicing timed out.": "engine-timeout",
                "OrcaSlicer produced unsupported binary G-code.": "invalid-gcode",
                "G-code exceeded size limit.": "output-too-large",
                "Isolated worker could not run OrcaSlicer.": "engine-launch-failed",
                "Modifier fixtures cannot activate other native project extensions.": "invalid-3mf",
                "Anycubic modifier volume extends below build plate.": "native-volume-out-of-bed",
                "Invalid Anycubic native project transport flag.": "invalid-3mf",
                "Anycubic native project flags cannot target another engine.": "invalid-3mf",
                "Anycubic seam/region requires painted printable facets.": "invalid-native-paint-facets",
                "Unverified Anycubic native project schema.": "invalid-3mf",
                "Anycubic 3MF requires verified native project transport.": "invalid-3mf",
                "Invalid Anycubic native project transport combination.": "invalid-3mf",
                "Invalid Anycubic seam/region combination.": "invalid-3mf",
                "Anycubic semantic research cannot combine engine-specific admission modes.": "invalid-3mf",
                "3MF input exceeds worker limits.": "invalid-3mf",
                "3MF triangle count exceeds worker limit.": "invalid-3mf",
                "3MF vertex count exceeds worker limit.": "invalid-3mf",
                "3MF package contents are not bounded.": "invalid-3mf",
                "Bambu project is missing a valid printable height.": "invalid-native-project-settings",
                "Invalid Bambu native filament IDs.": "invalid-native-project-settings",
                "Bambu filament support vector does not match the palette.": "invalid-native-project-settings",
                "Bambu native material vector does not match variants.": "invalid-native-project-settings",
                "Bambu variable layers require an exact native palette.": "invalid-native-layer-settings",
                "Unsafe Bambu native material vector.": "invalid-native-project-settings",
                "Bambu native project does not match the selected filament profiles.": "native-filament-palette-mismatch",
                "Invalid Bambu filament extruder variants.": "invalid-native-project-settings",
                "Invalid Bambu filament self-index.": "invalid-native-project-settings",
                "Bambu filament variant mapping is inconsistent.": "invalid-native-project-settings",
                "3MF archive expansion exceeds the limit.": "invalid-3mf",
                "Unsupported 3MF package members.": "invalid-3mf",
                "Unsupported native 3MF triangle attributes.": "unsupported-native-facet-attributes",
                "Unsupported native painted facet annotation.": "invalid-native-paint-facets",
                "Combined native painting is not verified.": "combined-native-paint-not-supported",
                "Elegoo colour/support research requires two or four independent native materials.": "native-palette-contract-invalid",
                "Elegoo fuzzy object research requires a painted source mask.": "invalid-native-paint-facets",
                "Elegoo fuzzy object research requires an isolated single-filament model.": "native-palette-contract-invalid",
                "Elegoo object-fuzzy research permits one semantic channel only.": "combined-native-paint-not-supported",
                "Elegoo research permits disjoint support and colour facets only.": "combined-native-paint-not-supported",
                "Invalid isolated Elegoo CANVAS semantic research mode.": "native-palette-contract-invalid",
                "Unverified Elegoo two-colour variable-layer project.": "native-palette-contract-invalid",
                "Elegoo two-colour layers require original colour paint and layer bands.": "combined-native-paint-not-supported",
                "Elegoo colour layers require original colour paint, complete native painted tools, and layer bands.": "combined-native-paint-not-supported",
                "Unexpected Elegoo CANVAS semantic research facets.": "combined-native-paint-not-supported",
                "Elegoo CANVAS research requires both selected paint channels.": "combined-native-paint-not-supported",
                "Unsupported native Elegoo CANVAS semantic contract.": "combined-native-paint-not-supported",
                "Elegoo research requires both native colour and support facets.": "combined-native-paint-not-supported",
                "Combining seam and support paint is not verified.": "combined-native-paint-not-supported",
                "Creality multi-channel painting needs a single object.": "combined-native-paint-not-supported",
                "Creality painting extensions need exactly two native tools.": "native-palette-contract-invalid",
                "Snapmaker colour and semantic paint requires a native U1 palette.": "native-palette-contract-invalid",
                "Native variable layer test requires an approved single object.": "native-multimaterial-variable-layers-unsupported",
                "Invalid 3MF project geometry.": "invalid-3mf",
                "Malformed native 3MF plate manifest.": "invalid-3mf",
                "Unsupported native 3MF plate manifest.": "invalid-3mf",
                "Multi-object 3MF requires explicit native plate membership.": "invalid-3mf",
                "3MF plate membership does not match mesh objects.": "invalid-3mf",
                "3MF transform is missing or invalid.": "invalid-3mf",
                "Every native object must select a tool and two native tools must be used.": "native-tool-use-mismatch",
                "Painted colour refers to an unavailable native filament.": "native-paint-tool-out-of-range",
                "Colour painting requires verified native multi-tool slicing.": "native-paint-channel-conflict",
                "Native object extruder.": "native-object-tool-invalid",
                "Invalid native object extruder.": "native-object-tool-invalid",
                "Multi-filament 3MF requires native object assignments.": "native-object-tool-missing",
                "Native filament palette does not match its first preset.": "native-filament-palette-mismatch",
                "Multi-filament palette does not match the native 3MF job.": "native-filament-palette-mismatch",
                "Non-contiguous native filament palette.": "native-filament-palette-mismatch",
                "Invalid native object value.": "native-object-settings-invalid",
                "Unsupported per-object slicer setting.": "native-object-settings-invalid",
                "Invalid native plate instance identity.": "native-plate-instance-invalid",
                "Invalid native filament tool count.": "native-filament-palette-mismatch",
                "Native layer range metadata is oversized.": "invalid-native-layer-ranges",
                "3MF plate metadata is oversized.": "invalid-native-plate",
                "Unexpected 3MF namespace.": "invalid-3mf",
                "3MF build must contain one to 200 objects.": "invalid-3mf",
                "3MF build references unknown objects.": "invalid-3mf",
                "Native variable layer test requires one single-material object.": "native-multimaterial-variable-layers-unsupported",
                "Malformed native variable layer configuration.": "invalid-native-layer-ranges",
                "Unexpected native variable layer structure.": "invalid-native-layer-ranges",
                "Variable layer object does not match native mesh.": "invalid-native-layer-ranges",
                "Invalid native variable layer band count.": "invalid-native-layer-ranges",
                "Unsupported native layer range.": "invalid-native-layer-ranges",
                "Unsupported native layer range setting.": "invalid-native-layer-ranges",
                "Invalid native layer range value.": "invalid-native-layer-ranges",
                "Unsafe native variable layer range.": "invalid-native-layer-ranges",
                "3MF build contains empty objects.": "invalid-3mf",
                "3MF vertex coordinates are invalid.": "invalid-3mf",
                "3MF contains unsafe geometry.": "invalid-3mf",
                "Invalid per-object 3MF settings identity.": "native-object-settings-invalid",
                "Independent 3MF must contain the requested baked object identities.": "invalid-native-plate",
                "Independent 3MF object metadata is incomplete.": "native-plate-instance-invalid",
                "Independent plain plates cannot contain paint attributes.": "native-object-settings-invalid",
                "Independent plain plates cannot contain per-object overrides.": "native-object-settings-invalid",
                "Invalid independent 3MF object count.": "invalid-native-plate",
                "Unsupported independent model slicing contract.": "invalid-native-plate",
                "Invalid per-object settings count.": "native-object-settings-invalid",
                "Unsafe per-object 3MF metadata.": "native-object-settings-invalid",
                "Duplicate native extruder assignment.": "native-object-tool-invalid",
                "Unsafe native object value.": "native-object-settings-invalid",
                "Native object integer value required.": "native-object-settings-invalid",
                "Unknown native 3MF metadata.": "native-object-settings-invalid",
                "Exactly one final native plate mapping is required.": "invalid-native-plate",
                "Unexpected 3MF plate mapping.": "invalid-native-plate",
                "3MF does not target exactly one plate.": "invalid-native-plate",
                "Invalid 3MF native plate instance.": "native-plate-instance-invalid",
                "Unsafe 3MF plate metadata.": "invalid-native-plate",
                "3MF transform is unsafe.": "invalid-3mf",
                "Multi-filament 3MF object lacks an extruder.": "native-object-tool-missing",
                "Invalid native painted tool state.": "native-paint-tool-out-of-range",
                "Invalid multi-material output.": "invalid-gcode",
                "Missing multi-material verification targets.": "native-tool-use-mismatch",
                "Multi-material G-code is not valid UTF-8.": "invalid-gcode",
                "Native output lacks required filament changes and deposited extrusion.": "native-gcode-tools-missing",
                "Native object percent unit is missing.": "native-object-settings-invalid",
            }
            if str(exc).startswith("OrcaSlicer CLI exited: "):
                candidate = str(exc).removeprefix("OrcaSlicer CLI exited: ").removesuffix(".")
                categories = {
                    "qt-platform-failed", "missing-runtime-library", "appimage-runtime-failed",
                    "unsupported-cli-option", "native-profile-load-failed", "engine-exited",
                    "native-project-settings-invalid", "native-project-load-failed",
                    "cli-validation-exit-238", "cli-validation-exit-239",
                    "cli-print-validation-exit-205", "native-line-width-invalid", "native-process-segfault",
                }
                reason = candidate if candidate in categories else "engine-exited"
            else:
                reason = safe_reasons.get(str(exc), "validation-error")
            # For an otherwise unclassified worker admission error, record
            # only a bounded, code-owned source location. Never log exception
            # text, native project data, file paths, profiles or CLI output.
            if (stage == "validating model and profile payloads" and reason in {"validation-error", "creality-region-profiles-invalid"}):
                origin = None
                tb = exc.__traceback__
                while tb is not None:
                    code = tb.tb_frame.f_code
                    candidate = (code.co_filename.rsplit("/", 1)[-1], code.co_name, tb.tb_lineno)
                    if candidate[0] in {
                        "creality_modifier_validation.py",
                        "modifier_3mf_validation.py",
                        "three_mf_validation.py",
                    }:
                        origin = candidate
                    tb = tb.tb_next
                if origin is not None:
                    logger.warning("Native project admission diagnostic: module=%s function=%s line=%d",
                                   *origin)
            logger.warning("Isolated slicer rejected job at %s (%s, %s)", stage,
                           type(exc).__name__, reason)
            response = {
                "error": "Slicing input or output was rejected.",
                "stage": stage, "reason": reason,
            }
            # Safe machine-readable status only; never return raw engine logs,
            # CLI arguments, local paths, profile content or credentials.
            cli_exit_code = getattr(exc, "cli_exit_code", None)
            if (stage == "running slicer engine"
                    and type(cli_exit_code) is int and 1 <= cli_exit_code <= 255
                    and reason.startswith("creality-")):
                response["cli_exit_code"] = cli_exit_code
                topic = getattr(exc, "cli_validation_category", None)
                if (cli_exit_code == 205
                        and reason == "creality-cli-validation-error"
                        and topic in {
                            "prime-tower", "layer-height", "line-width",
                            "nozzle", "flow", "filament", "supports",
                            "build-plate",
                        }):
                    response["validation_category"] = topic
            if reason == "native-project-settings-invalid":
                keys = getattr(exc, "option_keys", ())
                if isinstance(keys, (list, tuple)):
                    import re
                    safe = [key for key in keys[:8]
                            if isinstance(key, str) and re.fullmatch(r"[a-z][a-z0-9_]{1,63}", key)
                            and not any(word in key for word in (
                                "secret", "password", "token", "apikey", "api_key",
                                "authorization", "credential", "private", "access_key"
                            ))]
                    if safe:
                        response["setting_keys"] = list(dict.fromkeys(safe))
            return self._json(422, response)
        except OSError as exc:
            logger.exception("Isolated slicer filesystem failure at %s", stage)
            return self._json(500, {
                "error": "Worker failed to process the slicing job.",
                "stage": stage,
            })
        finally:
            SLICE_SLOT.release()


def main():
    # Socket is intentionally not published by the optional Compose overlay.
    # Only the MakerVault app is attached to the separate internal network.
    server = BoundedWorkerHTTPServer(("0.0.0.0", 8088), Handler)
    server.daemon_threads = True
    server.serve_forever()


if __name__ == "__main__":
    main()
