"""Bounded authenticated transport to the opt-in isolated slicer worker.

This transport is not a Celery task or a job dispatcher. Neither filenames nor
engine command line arguments cross the API. Only the server's fixed worker
URL/token environment settings may select a remote destination.
"""
import base64
import hashlib
import zlib
from .slicer_resource_budget import input_model_budget, gcode_transport_budget
import json
import math
import os
from urllib.parse import urlsplit
import uuid
import re

import requests
from urllib3.exceptions import HTTPError as Urllib3Error


MAX_REQUEST_MODEL = 32 * 1024 * 1024
MAX_REQUEST_PROFILE = 1024 * 1024
MAX_RESPONSE = 90 * 1024 * 1024
MAX_GCODE = 64 * 1024 * 1024
_STREAM_MODEL_THRESHOLD = 1024 * 1024
# Base64 encodes complete three-byte groups, except at the end of the model.
_MODEL_CHUNK_BYTES = 192 * 1024


from .slicer_failure_messages import REASONS, explain_worker_failure


def _native_modifier_version(engine, version):
    """Match the isolated worker native-project schema gate."""
    if not isinstance(version, str):
        return False
    from .slicer_native_version_qualification import anycubic_native_3mf_qualified
    return (engine == "anycubicslicernext" and anycubic_native_3mf_qualified(version)
            or engine in {"elegooslicer", "snapmakerorca", "orcaslicer",
                          "crealityprint", "bambustudio"} and bool(version))


class SlicerWorkerError(ValueError):
    pass


def worker_settings():
    url = os.environ.get("MAKERVAULT_SLICER_WORKER_URL", "").rstrip("/")
    token = os.environ.get("MAKERVAULT_SLICER_WORKER_TOKEN", "")
    if not url or len(token) < 32:
        raise SlicerWorkerError("Isolated slicing service is not configured.")
    parsed = urlsplit(url)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname or parsed.username or parsed.password
        or parsed.path not in {"", "/"} or parsed.query or parsed.fragment
    ):
        raise SlicerWorkerError("Invalid isolated worker service configuration.")
    return url, token


def _session():
    session = requests.Session()
    session.trust_env = False
    return session


def health():
    url, _token = worker_settings()
    session = _session()
    try:
        response = session.get(url + "/health", timeout=(2, 8), allow_redirects=False)
        if response.status_code != 200 or len(response.content) > 4096:
            raise SlicerWorkerError("Slicing worker health check failed.")
        payload = response.json()
        if not isinstance(payload, dict):
            raise SlicerWorkerError("Worker returned invalid health information.")
        supported = {"orcaslicer", "crealityprint", "prusaslicer",
                     "bambustudio", "snapmakerorca", "elegooslicer", "anycubicslicernext"}
        engines = {}
        if isinstance(payload.get("engines"), dict) and len(payload["engines"]) <= len(supported):
            for key, entry in payload["engines"].items():
                if key not in supported or not isinstance(entry, dict):
                    continue
                version, digest = entry.get("version"), entry.get("binary_sha256")
                if (entry.get("ready") is True and isinstance(version, str)
                        and 1 <= len(version) <= 80 and isinstance(digest, str)
                        and len(digest) == 64
                        and all(c in "0123456789abcdef" for c in digest)):
                    engines[key] = {"version": version, "binary_sha256": digest, "ready": True}
        return {
            "ready": payload.get("ready") is True,
            "engine": payload.get("engine") if payload.get("engine") in supported else None,
            "version": str(payload.get("version") or "")[:80],
            "binary_sha256": payload.get("binary_sha256")
                if isinstance(payload.get("binary_sha256"), str) and len(payload["binary_sha256"]) == 64
                else None,
            "engines": engines,
        }
    except (requests.RequestException, ValueError) as exc:
        raise SlicerWorkerError("Isolated slicing worker is unreachable or incompatible.") from exc
    finally:
        session.close()


def read_native_progress(job_id):
    """Optional, bounded read; older workers or unavailable telemetry return None."""
    session = None
    try:
        identifier = str(uuid.UUID(str(job_id)))
        url, token = worker_settings()
        session = _session()
        with session.get(
            url + "/v1/jobs/" + identifier + "/progress",
            headers={"Authorization": "Bearer " + token},
            timeout=(0.4, 0.7), allow_redirects=False, stream=True,
        ) as response:
            if response.status_code != 200:
                return None
            raw = response.raw.read(1025, decode_content=True)
            if len(raw) > 1024:
                return None
            data = json.loads(raw)
    except (requests.RequestException, Urllib3Error, OSError, ValueError):
        return None
    finally:
        if session is not None:
            session.close()
    if not isinstance(data, dict):
        return None
    index, count, plate, total = (data.get(key) for key in (
        "plate_index", "plate_count", "plate_percent", "total_percent",
    ))
    if not all(type(value) is int for value in (index, count, plate, total)):
        return None
    if not (1 <= count <= 200 and 0 <= index <= count and 0 <= plate <= 100 and 0 <= total <= 100):
        return None
    return {"plate_index": index, "plate_count": count, "plate_percent": plate, "total_percent": total}



def _validate_input(raw, limit):
    if not isinstance(raw, bytes) or not raw or len(raw) > limit:
        raise SlicerWorkerError("Slicing input is missing or too large.")


def _encode(raw, limit):
    _validate_input(raw, limit)
    return base64.b64encode(raw).decode("ascii")


class _StreamedModelRequest:
    """Send the existing JSON contract without building its large model string.

    Requests uses the exact length rather than chunked transfer encoding.
    The worker retains its original request and model limits and decoders.
    """

    def __init__(self, payload, model):
        self.model = model
        self.prefix = json.dumps(payload, separators=(",", ":")).encode()[:-1] + b',"model":"'
        self.suffix = b'"}'

    def __len__(self):
        return len(self.prefix) + 4 * ((len(self.model) + 2) // 3) + len(self.suffix)

    def __iter__(self):
        yield self.prefix
        view = memoryview(self.model)
        for start in range(0, len(view), _MODEL_CHUNK_BYTES):
            yield base64.b64encode(view[start:start + _MODEL_CHUNK_BYTES])
        yield self.suffix


def run_remote_job(job_id, engine, version, model, printer_profile, filament_profile, process_profile, *, timeout_seconds=900, native_timeout_seconds=300, orca_streamed_plate=False, creality_placed_stl=False, model_format="stl", filament_profiles=None,
                   creality_model_stls=None, creality_tool_ids=None,
                   creality_native_project=False, native_modifier_project=False, prusa_placed_stl=False,
                   anycubic_native_project=False, anycubic_region_seam_project=False,
                   anycubic_painted_modifier_research=False, anycubic_painted_region_project=False,
                   anycubic_tower_flush=None,
                   snapmaker_painted_project=False, elegoo_colour_support_project=False,
                   elegoo_multi_support_project=False, elegoo_multi_semantic_project=False, elegoo_colour_semantic_project=None, elegoo_seam_modifier_project=False,
                    elegoo_colour_layer_project=False, elegoo_seam_negative_project=False,
                   prusa_offline_mmu=None, prusa_offline_xl=None,
                   prusa_offline_colour=None, prusa_offline_xl_colour=None,
                   prusa_offline_multi_colour=None, independent_objects=None):
    if model_format not in {"stl", "3mf"}:
        raise SlicerWorkerError("Unsupported slicer input format.")
    if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 900:
        raise SlicerWorkerError("Invalid slicing timeout.")
    if (type(native_timeout_seconds) is not int or
            not 1 <= native_timeout_seconds <= 10800):
        raise SlicerWorkerError("Invalid native slice timeout.")
    if orca_streamed_plate and (orca_streamed_plate is not True
            or engine != "orcaslicer"
            or model_format != "3mf" or any((
                filament_profiles is not None,
                creality_model_stls is not None,
                creality_tool_ids is not None,
                creality_native_project, native_modifier_project))):
        raise SlicerWorkerError("Invalid streamed Orca plate transport contract.")
    supported = {"orcaslicer", "crealityprint", "prusaslicer"}
    supported.update({"bambustudio", "snapmakerorca", "elegooslicer", "anycubicslicernext"})
    if (engine not in supported or not isinstance(version, str)
            or not version or len(version) > 80
            or (engine == "bambustudio" and not re.fullmatch(r"[0-9]{2}\.[0-9]{2}\.[0-9]{2}\.[0-9]{2}", version))
            or (engine == "anycubicslicernext" and not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+", version))):
        raise SlicerWorkerError("Unsupported slicing worker engine/version.")
    try:
        canonical_id = str(uuid.UUID(str(job_id)))
    except (TypeError, ValueError):
        raise SlicerWorkerError("Invalid slicing job identifier.") from None
    if orca_streamed_plate:
        from .slicer_resource_budget import resource_snapshot
        available = resource_snapshot()["available_bytes"]
        limit = max(0, available - 256 * 1024 * 1024) // 32 if available is not None else 0
        if not limit or len(model) > limit:
            raise SlicerWorkerError("Streamed Orca model exceeds available transfer memory.")
    else:
        from .slicer_resource_budget import input_model_budget
        limit = input_model_budget()
    url, token = worker_settings()
    model_wire = zlib.compress(model, level=6) if creality_placed_stl else model
    _validate_input(model_wire, limit)
    payload = {
        "job_id": canonical_id, "engine": engine, "engine_version": version,
        "printer_profile": _encode(printer_profile, MAX_REQUEST_PROFILE),
        "filament_profile": _encode(filament_profile, MAX_REQUEST_PROFILE),
        "process_profile": _encode(process_profile, MAX_REQUEST_PROFILE),
    }
    if model_format == "3mf":
        payload["model_format"] = "3mf"
    if native_timeout_seconds != 300:
        payload["slice_timeout_seconds"] = native_timeout_seconds
    if independent_objects is not None:
        from .slicer_independent_plate import ENGINES
        if (type(independent_objects) is not int or not 1 <= independent_objects <= 200
                or engine not in ENGINES or model_format != "3mf"
                or filament_profiles is not None or orca_streamed_plate
                or native_modifier_project or creality_native_project
                or (engine == "anycubicslicernext") != (anycubic_native_project is True)):
            raise SlicerWorkerError("Invalid independent model slicing contract.")
        payload["independent_objects"] = independent_objects
    if orca_streamed_plate:
        payload["orca_streamed_plate"] = True
        payload["orca_streamed_sha256"] = hashlib.sha256(model).hexdigest()
    if sum(value is not None for value in (prusa_offline_mmu, prusa_offline_xl,
            prusa_offline_colour, prusa_offline_xl_colour,
            prusa_offline_multi_colour)) > 1:
        raise SlicerWorkerError("Conflicting native Prusa worker contracts.")
    if prusa_offline_xl is not None:
        if (engine != "prusaslicer" or
                model_format != "3mf" or not isinstance(prusa_offline_xl, dict)
                or set(prusa_offline_xl) != {"tools"} or
                prusa_offline_mmu is not None or
                prusa_offline_colour is not None or
                any((filament_profiles is not None, creality_model_stls is not None,
                     creality_tool_ids is not None, creality_native_project,
                     native_modifier_project, prusa_placed_stl))):
            raise SlicerWorkerError("Invalid offline Prusa XL worker contract.")
        tools=prusa_offline_xl["tools"]
        if (not isinstance(tools,(tuple,list)) or not 2<=len(tools)<=200 or
                any(type(t) is not int or not 1<=t<=8 for t in tools)
                or len(set(tools))<2):
            raise SlicerWorkerError("Invalid offline Prusa XL material tool selection.")
        payload["prusa_offline_xl"]={"tools":list(tools)}
    if prusa_offline_mmu is not None:
        if (engine != "prusaslicer" or
                model_format != "3mf" or not isinstance(prusa_offline_mmu, dict)
                or set(prusa_offline_mmu) != {"tools", "tower"}
                or prusa_offline_xl is not None
                or prusa_offline_colour is not None
                or any((filament_profiles is not None, creality_model_stls is not None,
                        creality_tool_ids is not None, creality_native_project,
                        native_modifier_project, prusa_placed_stl))):
            raise SlicerWorkerError("Invalid offline Prusa MMU worker contract.")
        tools = prusa_offline_mmu["tools"]
        tower = prusa_offline_mmu["tower"]
        if (not isinstance(tools, (tuple,list)) or not 2 <= len(tools) <= 200
                or any(type(v) is not int or not 1 <= v <= 5 for v in tools)
                or len(set(tools)) < 2 or
                not isinstance(tower, (tuple,list)) or len(tower) != 5
                or any(type(v) not in (int,float) or not math.isfinite(v)
                       for v in tower)):
            raise SlicerWorkerError("Invalid offline Prusa MMU material and tower mapping.")
        payload["prusa_offline_mmu"] = {"tools": list(tools), "tower": list(tower)}
    for field, details, independent in (
            ("prusa_offline_colour", prusa_offline_colour, False),
            ("prusa_offline_xl_colour", prusa_offline_xl_colour, True)):
        if details is None:
            continue
        required = set() if independent else {"tower"}
        if (engine != "prusaslicer" or
                model_format != "3mf" or not isinstance(details, dict) or
                set(details) not in (required | {"tool"}, required | {"tools"}) or
                any((filament_profiles is not None, creality_model_stls is not None,
                     creality_tool_ids is not None, creality_native_project,
                     native_modifier_project, prusa_placed_stl, creality_placed_stl))):
            raise SlicerWorkerError("Invalid offline Prusa colour worker contract.")
        selection = {}
        if "tools" in details:
            tools = details["tools"]
            if (not isinstance(tools, (tuple, list)) or
                    len(tools) not in ((2,4) if independent else (2,)) or
                    any(type(t) is not int or
                        not 1 <= t <= (7 if independent else 4) for t in tools) or
                    len(set(tools)) != len(tools)):
                raise SlicerWorkerError("Invalid offline Prusa painted tools.")
            selection["tools"] = list(tools)
        else:
            tool = details["tool"]
            if type(tool) is not int or not 1 <= tool <= (7 if independent else 4):
                raise SlicerWorkerError("Invalid offline Prusa painted tool.")
            selection["tool"] = tool
        if not independent:
            tower = details["tower"]
            if (not isinstance(tower, (tuple, list)) or len(tower) != 5 or
                    any(type(v) not in (int, float) or not math.isfinite(v) for v in tower)):
                raise SlicerWorkerError("Invalid offline Prusa painted tower.")
            selection["tower"] = list(tower)
        payload[field] = selection
    if prusa_offline_multi_colour is not None:
        selected=prusa_offline_multi_colour
        if (engine!="prusaslicer" or
                model_format!="3mf" or not isinstance(selected,dict) or
                set(selected)!={"tools","tower"} or
                not isinstance(selected["tools"],(tuple,list)) or
                not 1<=len(selected["tools"])<=7 or
                any(type(t) is not int or not 1<=t<=7 for t in selected["tools"]) or
                list(selected["tools"])!=sorted(set(selected["tools"])) or
                (selected["tower"] is not None and (
                 not isinstance(selected["tower"],(tuple,list)) or
                 len(selected["tower"])!=5 or
                 any(type(v) not in (int,float) or not math.isfinite(v)
                     for v in selected["tower"]))) or
                any((filament_profiles is not None,
                     creality_model_stls is not None,
                     creality_tool_ids is not None,
                     creality_native_project,native_modifier_project,
                     prusa_placed_stl,creality_placed_stl))):
            raise SlicerWorkerError(
                "Invalid signed independent Prusa colour model selection.")
        payload["prusa_offline_multi_colour"]={
            "tools":list(selected["tools"]),"tower":list(selected["tower"]) if selected["tower"] is not None else None}
    if creality_placed_stl:
        if (creality_placed_stl is not True or engine != "crealityprint"
                or model_format != "stl"
                or any((filament_profiles is not None, creality_model_stls is not None,
                        creality_tool_ids is not None, creality_native_project,
                        native_modifier_project, prusa_placed_stl,
                        prusa_offline_mmu is not None, prusa_offline_xl is not None,
                        prusa_offline_colour is not None))):
            raise SlicerWorkerError("Invalid Creality placed-STL worker contract.")
        payload["creality_placed_stl"] = True
        payload["creality_model_raw_sha256"] = hashlib.sha256(model).hexdigest()
    if prusa_placed_stl:
        if (prusa_placed_stl is not True or engine != "prusaslicer"
                or model_format != "stl"
                or filament_profiles is not None or native_modifier_project
                or creality_native_project or creality_model_stls is not None
                or creality_tool_ids is not None):
            raise SlicerWorkerError("Unverified Prusa placed-STL execution contract.")
        payload["prusa_placed_stl"] = True
    if elegoo_seam_negative_project:
        if (elegoo_seam_negative_project is not True or not native_modifier_project
                or engine != "elegooslicer"
                or model_format != "3mf" or filament_profiles is not None
                or elegoo_seam_modifier_project or elegoo_colour_layer_project
                or snapmaker_painted_project or elegoo_colour_support_project
                or elegoo_colour_semantic_project is not None
                or elegoo_multi_support_project or creality_native_project
                or orca_streamed_plate or creality_model_stls is not None):
            raise SlicerWorkerError("Unverified Elegoo seam/negative-volume transport.")
        payload["elegoo_seam_negative_project"] = True
    if elegoo_seam_modifier_project:
        if (elegoo_seam_modifier_project is not True or not native_modifier_project
                or engine != "elegooslicer"
                or model_format != "3mf" or filament_profiles is not None
                or snapmaker_painted_project or elegoo_colour_support_project
                or elegoo_colour_semantic_project is not None
                or elegoo_multi_support_project):
            raise SlicerWorkerError("Unverified Elegoo seam/positive-modifier transport.")
        payload["elegoo_seam_modifier_project"] = True
    if engine == "anycubicslicernext" and model_format == "3mf" and not anycubic_native_project:
        raise SlicerWorkerError("Anycubic native 3MF requires the verified conversion contract.")
    if anycubic_native_project:
        from .slicer_native_version_qualification import anycubic_native_3mf_qualified
        if (anycubic_native_project is not True or engine != "anycubicslicernext"
                or not anycubic_native_3mf_qualified(version) or model_format != "3mf"
                or creality_native_project or snapmaker_painted_project
                or orca_streamed_plate or creality_model_stls is not None
                or creality_tool_ids is not None):
            raise SlicerWorkerError("Unverified Anycubic native 3MF transport.")
        payload["anycubic_native_project"] = True
        if anycubic_region_seam_project:
            if (anycubic_region_seam_project is not True
                    or not native_modifier_project or filament_profiles is not None):
                raise SlicerWorkerError("Unverified Anycubic seam and region transport.")
            payload["anycubic_region_seam_project"] = True
    elif anycubic_region_seam_project:
        raise SlicerWorkerError("Anycubic region seam requires native 3MF transport.")
    if anycubic_tower_flush is not None:
        from .slicer_native_version_qualification import anycubic_tower_flush_qualified
        if (engine != "anycubicslicernext" or not anycubic_native_project
                or native_modifier_project or not isinstance(filament_profiles, (list, tuple))
                or len(filament_profiles) != 2 or not anycubic_tower_flush_qualified(version)):
            raise SlicerWorkerError("Unverified Anycubic native tower purge transport.")
        payload["anycubic_tower_flush"] = anycubic_tower_flush
    if anycubic_painted_modifier_research:
        # Strictly a manually invoked internal research contract; ordinary
        # MakerVault queue admission never sets this flag. The community
        # 2.0.0.7 probe proved a positive infill differential only, not a
        # native negative cutout or an official publisher release.
        if (anycubic_painted_modifier_research is not True
                or engine != "anycubicslicernext" or version != "2.0.0.7"
                or not anycubic_native_project or not native_modifier_project
                or model_format != "3mf" or anycubic_region_seam_project
                or not isinstance(filament_profiles, (tuple, list))
                or len(filament_profiles) != 2):
            raise SlicerWorkerError("Unverified Anycubic painted modifier research transport.")
        payload["anycubic_painted_modifier_research"] = True
    if anycubic_painted_region_project:
        if (anycubic_painted_region_project is not True
                or engine != "anycubicslicernext" or version != "2.0.0.7"
                or model_format != "3mf" or not anycubic_native_project
                or not native_modifier_project or anycubic_region_seam_project
                or anycubic_painted_modifier_research
                or not isinstance(filament_profiles, (tuple, list))
                or len(filament_profiles) != 2):
            raise SlicerWorkerError("Invalid Anycubic native painted-region transport.")
        payload["anycubic_painted_region_project"] = True
    if native_modifier_project:
        approved = _native_modifier_version(engine, version)
        if (native_modifier_project is not True or model_format != "3mf"
                or not approved
                or (filament_profiles is not None and not (
                    anycubic_painted_modifier_research or anycubic_painted_region_project))
                or creality_native_project or creality_model_stls is not None
                or creality_tool_ids is not None):
            raise SlicerWorkerError("Unverified native modifier execution contract.")
        payload["native_modifier_project"] = True
    if filament_profiles is not None:
        if (not ((engine in {"orcaslicer", "bambustudio", "snapmakerorca", "elegooslicer", "anycubicslicernext"} and model_format == "3mf") or
                 (engine == "crealityprint" and
                  ((model_format == "stl" and creality_model_stls is not None) or
                   (model_format == "3mf" and (creality_native_project is True
                                             or creality_native_project == "expanded-v1")))))
                or not isinstance(filament_profiles, (list, tuple))
                or not 2 <= len(filament_profiles) <= 16
                or (engine == "anycubicslicernext" and len(filament_profiles) > 4)):
            raise SlicerWorkerError("Multiple native filaments require an Orca 3MF or Creality multi-STL job.")
        if any(not isinstance(profile, bytes) for profile in filament_profiles):
            raise SlicerWorkerError("Invalid native filament palette.")
        if filament_profiles[0] != filament_profile:
            raise SlicerWorkerError("The first native filament preset must match the legacy profile.")
        payload["filament_profiles"] = [
            _encode(profile, MAX_REQUEST_PROFILE) for profile in filament_profiles
        ]
    if snapmaker_painted_project:
        if (snapmaker_painted_project is not True or engine != "snapmakerorca"
                or model_format != "3mf"
                or not isinstance(filament_profiles,(list,tuple))
                or not 2 <= len(filament_profiles) <= 4
                or creality_native_project or native_modifier_project
                or orca_streamed_plate or creality_model_stls is not None):
            raise SlicerWorkerError("Unverified Snapmaker native painted project transport.")
        payload["snapmaker_painted_project"] = True
    if elegoo_multi_support_project:
        if (elegoo_multi_support_project is not True
                or engine != "elegooslicer"
                or model_format != "3mf" or filament_profiles is not None
                or native_modifier_project or snapmaker_painted_project
                or elegoo_colour_support_project or creality_native_project
                or orca_streamed_plate or creality_model_stls is not None
                or creality_tool_ids is not None):
            raise SlicerWorkerError("Unsupported two-object Elegoo native manual support transport.")
        payload["elegoo_multi_support_project"] = True
    if elegoo_multi_semantic_project:
        if (elegoo_multi_semantic_project is not True
                or engine != "elegooslicer"
                or model_format != "3mf" or filament_profiles is not None
                or native_modifier_project or snapmaker_painted_project
                or elegoo_multi_support_project or elegoo_colour_support_project
                or elegoo_colour_semantic_project is not None
                or elegoo_colour_layer_project or elegoo_seam_modifier_project
                or elegoo_seam_negative_project or creality_native_project
                or orca_streamed_plate or creality_model_stls is not None
                or creality_tool_ids is not None):
            raise SlicerWorkerError("Unverified Elegoo independent semantic model transport.")
        payload["elegoo_multi_semantic_project"] = True
    if elegoo_colour_semantic_project is not None:
        if (elegoo_colour_semantic_project not in ("seam", "fuzzy")
                or engine != "elegooslicer"
                or model_format != "3mf" or not isinstance(filament_profiles, (list, tuple))
                or len(filament_profiles) != 2 or native_modifier_project or snapmaker_painted_project
                or elegoo_colour_support_project or elegoo_multi_support_project
                or creality_native_project or orca_streamed_plate or creality_model_stls is not None):
            raise SlicerWorkerError("Unsupported native Elegoo CANVAS semantic transport.")
        payload["elegoo_colour_semantic_project"] = elegoo_colour_semantic_project
    if elegoo_colour_layer_project:
        if (elegoo_colour_layer_project is not True
                or engine != "elegooslicer"
                or model_format != "3mf"
                or not isinstance(filament_profiles, (list, tuple))
                or len(filament_profiles) not in (2, 4) or native_modifier_project
                or snapmaker_painted_project or elegoo_colour_support_project
                or elegoo_colour_semantic_project is not None
                or elegoo_multi_support_project or elegoo_seam_modifier_project
                or creality_native_project or orca_streamed_plate
                or creality_model_stls is not None or creality_tool_ids is not None):
            raise SlicerWorkerError("Unverified Elegoo colour variable-layer transport.")
        payload["elegoo_colour_layer_project"] = True
    if elegoo_colour_support_project:
        if (elegoo_colour_support_project is not True
                or engine != "elegooslicer"
                or model_format != "3mf"
                or not isinstance(filament_profiles, (tuple, list))
                or len(filament_profiles) not in (2, 4)
                or native_modifier_project or snapmaker_painted_project
                or creality_native_project or orca_streamed_plate
                or creality_model_stls is not None):
            raise SlicerWorkerError("Unsupported native Elegoo combined colour/support transport.")
        payload["elegoo_colour_support_project"] = True
    if creality_native_project:
        from .slicer_creality_qualification import EXPANDED_PALETTES, is_expanded_creality_version, is_plain_creality_version

        plain = creality_native_project == "plain-v1"
        expanded = creality_native_project == "expanded-v1"
        if (engine != "crealityprint" or model_format != "3mf"
                or native_modifier_project or creality_model_stls is not None
                or creality_tool_ids is not None
                or (plain and (not is_plain_creality_version(version) or filament_profiles is not None))
                or (expanded and (not is_expanded_creality_version(version) or filament_profiles is None
                                  or len(filament_profiles) not in EXPANDED_PALETTES))
                or (not plain and not expanded and (
                    creality_native_project is not True
                    or filament_profiles is None or len(filament_profiles) != 2))):
            raise SlicerWorkerError("Invalid Creality self-contained project contract.")
        payload["creality_native_project"] = creality_native_project
    if creality_model_stls is not None:
        if (engine != "crealityprint" or model_format != "stl" or
                filament_profiles is None or not isinstance(creality_model_stls, (list, tuple))
                or not 2 <= len(creality_model_stls) <= 12 or
                not isinstance(creality_tool_ids, (list, tuple)) or
                len(creality_tool_ids) != len(creality_model_stls) or
                any(type(tool) is not int or not 1 <= tool <= len(filament_profiles)
                    for tool in creality_tool_ids) or
                len(set(creality_tool_ids)) < 2 or
                any(not isinstance(item, bytes) for item in creality_model_stls) or
                creality_model_stls[0] != model):
            raise SlicerWorkerError("Invalid Creality native multi-STL model/tool mapping.")
        payload["creality_model_stls"] = [
            _encode(item, input_model_budget()) for item in creality_model_stls
        ]
        payload["creality_tool_ids"] = list(creality_tool_ids)
    elif creality_tool_ids is not None:
        raise SlicerWorkerError("Creality tool IDs require multi-STL models.")
    if len(model_wire) >= _STREAM_MODEL_THRESHOLD and creality_model_stls is None:
        body = _StreamedModelRequest(payload, model_wire)
    else:
        payload["model"] = base64.b64encode(model_wire).decode("ascii")
        body = json.dumps(payload, separators=(",", ":")).encode()
    return _send_slice_request(url, token, body, engine, timeout_seconds, native_timeout_seconds,
                               orca_streamed_plate=orca_streamed_plate)


def _send_slice_request(url, token, body, engine, timeout_seconds, native_timeout_seconds,
                        *, orca_streamed_plate=False):
    """Shared bounded, authenticated transport and exact G-code receipt checks."""
    session = _session()
    response = None
    try:
        response = session.post(
            url + "/v1/slice",
            data=body,
            headers={"Authorization": "Bearer " + token, "Content-Type": "application/json",
                     **({"X-MakerVault-Streamed-Orca": "v1"} if orca_streamed_plate else {})},
            stream=True, timeout=(3, max(timeout_seconds, native_timeout_seconds + 60)), allow_redirects=False,
        )
        if response.status_code != 200:
            # The worker returns bounded, structured stage names. Never
            # include arbitrary response text in job messages or logs.
            allowed = {"validating request", "validating model and profile payloads",
                       "running slicer engine", "validating generated G-code"}
            stage = None
            reason = None
            reason_details = None
            cli_exit_code = None
            validation_category = None
            reasons = set(REASONS)
            try:
                declared_error_length = response.headers.get("Content-Length")
                if (declared_error_length is None or (
                    declared_error_length.isdecimal() and int(declared_error_length) <= 1024
                )):
                    bounded = bytearray()
                    for chunk in response.iter_content(chunk_size=256):
                        bounded.extend(chunk)
                        if len(bounded) > 1024:
                            break
                    if len(bounded) <= 1024:
                        result = json.loads(bounded)
                        if isinstance(result, dict):
                            if result.get("stage") in allowed:
                                stage = result["stage"]
                            if result.get("reason") in reasons:
                                reason = result["reason"]
                            native_code = result.get("cli_exit_code")
                            if (engine == "crealityprint" and type(native_code) is int
                                    and 1 <= native_code <= 255
                                    and isinstance(reason, str)
                                    and reason.startswith("creality-")):
                                cli_exit_code = native_code
                            topic = result.get("validation_category")
                            if (engine == "crealityprint" and native_code == 205
                                    and reason == "creality-cli-validation-error"
                                    and topic in {
                                        "prime-tower", "layer-height", "line-width",
                                        "nozzle", "flow", "filament", "supports",
                                        "build-plate",
                                    }):
                                validation_category = topic
                            setting_keys = result.get("setting_keys") if reason == "native-project-settings-invalid" else None
                            if isinstance(setting_keys, list) and len(setting_keys) <= 8:
                                safe_keys = [key for key in setting_keys
                                             if isinstance(key, str) and
                                             re.fullmatch(r"[a-z][a-z0-9_]{1,63}", key) and
                                             not any(word in key for word in (
                                                 "secret", "password", "token", "apikey",
                                                 "api_key", "authorization", "credential",
                                                 "private", "access_key"
                                             ))]
                                if safe_keys:
                                    reason_details = ", ".join(dict.fromkeys(safe_keys))
            except (ValueError, requests.RequestException, UnicodeDecodeError):
                pass
            message = explain_worker_failure(reason, response.status_code)
            if reason_details:
                message += " Rejected native setting(s): " + reason_details + "."
            if cli_exit_code is not None:
                native_error = {
                    205: "CLI_VALIDATE_ERROR (-51)",
                    232: "CLI_FILE_VERSION_NOT_SUPPORTED (-24)",
                    254: "CLI_INVALID_PARAMS (-2)",
                }.get(cli_exit_code, "native CLI failure")
                # SliceJob.message is bounded to 240 characters. Put the
                # reason marker FIRST and keep a compact, useful diagnostic,
                # otherwise the frontend help never recognises the reason.
                marker = "[" + reason + "] " if reason else ""
                prefix = "Creality Print exit " + str(cli_exit_code) + " (" + native_error + "). "
                if validation_category is not None:
                    prefix += "Validation category: " + validation_category.replace("-", " ") + ". "
                message = (marker + prefix + message)[:240]
            else:
                if validation_category is not None:
                    message += " Validation category: " + validation_category.replace("-", " ") + "."
                if reason:
                    message += " [" + reason + "]"
            # The worker already sends a fixed, allowlisted stage, not raw
            # slicer output or private paths. Preserve it even for a generic
            # validation-error, otherwise native project versus CLI failures
            # become indistinguishable to the operator.
            if stage is not None:
                message += " Stage: " + stage + "."
            raise SlicerWorkerError(message)
        declared = response.headers.get("Content-Length")
        if declared and (not declared.isdecimal() or int(declared) > (gcode_transport_budget() * 2 + 4096)):
            raise SlicerWorkerError("Worker response exceeds the allowed size.")
        buffer = bytearray()
        for chunk in response.iter_content(chunk_size=65536):
            buffer.extend(chunk)
            if len(buffer) > (gcode_transport_budget() * 2 + 4096):
                raise SlicerWorkerError("Worker response exceeds the allowed size.")
        result = json.loads(buffer)
        if not isinstance(result, dict) or result.get("status") != "completed":
            raise SlicerWorkerError("Worker returned an invalid slice result.")
        encoded = result.get("gcode")
        if not isinstance(encoded, str) or len(encoded) > ((gcode_transport_budget() + 2) // 3) * 4 + 8:
            raise SlicerWorkerError("Worker output is not bounded plain-text G-code.")
        try:
            data = base64.b64decode(encoded, validate=True)
        except (ValueError, base64.binascii.Error):
            raise SlicerWorkerError("Invalid encoded G-code output.") from None
        if not data or len(data) > gcode_transport_budget() or b"\x00" in data[:4096]:
            raise SlicerWorkerError("Worker returned unsupported G-code content.")
        if result.get("bytes") != len(data) or result.get("sha256") != hashlib.sha256(data).hexdigest():
            raise SlicerWorkerError("Worker G-code checksum/length verification failed.")
        return data
    except (requests.RequestException, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SlicerWorkerError("Slicer worker transport failed.") from exc
    finally:
        if response is not None:
            response.close()
        session.close()


PRUSA3_STOCK_VERSION = "3.0.0-beta1"


def run_remote_prusa3_stock_job(job_id, model, stock, *, timeout_seconds=900, native_timeout_seconds=300):
    """Send typed stock selection through the same result-verifying worker transport."""
    if (type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 900
            or type(native_timeout_seconds) is not int or not 1 <= native_timeout_seconds <= 10800):
        raise SlicerWorkerError("Invalid slicing timeout.")
    try:
        canonical_id = str(uuid.UUID(str(job_id)))
        if (not isinstance(stock, dict) or set(stock) != {
                "version", "printer", "process", "tool", "material", "controls"}
                or stock["version"] != PRUSA3_STOCK_VERSION
                or not isinstance(stock["controls"], dict)
                or set(stock["controls"]) - {"layer_height", "perimeters", "fill_density"}):
            raise ValueError
        for name in ("printer", "process", "tool", "material"):
            _stock_name(stock[name])
        for key, value in stock["controls"].items():
            if value is None:
                continue
            low, high = {"layer_height": (0.05, 1.0), "perimeters": (1, 15), "fill_density": (0, 100)}[key]
            if (type(value) not in ((int,) if key == "perimeters" else (int, float))
                    or not low <= value <= high):
                raise ValueError
    except (TypeError, ValueError):
        raise SlicerWorkerError("Invalid Prusa 3 stock request.") from None
    _validate_input(model, input_model_budget())
    payload = {"job_id": canonical_id, "engine": "prusaslicer", "engine_version": PRUSA3_STOCK_VERSION,
               "model_format": "stl", "prusa3_stock": stock, "slice_timeout_seconds": native_timeout_seconds}
    if len(model) >= _STREAM_MODEL_THRESHOLD:
        body = _StreamedModelRequest(payload, model)
    else:
        payload["model"] = base64.b64encode(model).decode("ascii")
        body = json.dumps(payload, separators=(",", ":")).encode()
    url, token = worker_settings()
    return _send_slice_request(url, token, body, "prusaslicer", timeout_seconds, native_timeout_seconds)


def _stock_name(value):
    if (not isinstance(value, str) or not 1 <= len(value) <= 299 or value.startswith("-")
            or "," in value or any(ord(ch) < 32 or ord(ch) == 127 for ch in value)):
        raise SlicerWorkerError("Invalid Prusa 3 stock profile name.")
    return value


def _stock_names(values):
    if not isinstance(values, list) or len(values) > 10000:
        raise SlicerWorkerError("Invalid Prusa 3 stock catalogue.")
    return [_stock_name(value) for value in values]


def read_prusa3_stock_profiles(printer=None, stock=None):
    """Read a bounded catalogue from the active exact worker; no external requests."""
    payload = {"engine": "prusaslicer", "engine_version": PRUSA3_STOCK_VERSION}
    if printer is not None:
        payload["printer"] = _stock_name(printer)
    if stock is not None:
        if printer is None or not isinstance(stock,dict) or set(stock)!={"process","tool","material"}:
            raise SlicerWorkerError("Invalid Prusa 3 stock process query.")
        payload["stock"] = {key:_stock_name(value) for key,value in stock.items()}
    url, token = worker_settings()
    maximum = 8 * 1024 * 1024
    session = _session()
    try:
        with session.post(url + "/v1/prusa3/profiles", json=payload,
                          headers={"Authorization": "Bearer " + token}, stream=True,
                          timeout=(3, 70), allow_redirects=False) as response:
            if response.status_code != 200:
                raise SlicerWorkerError("Prusa 3 stock profiles are unavailable.")
            buffer = bytearray()
            for chunk in response.iter_content(chunk_size=65536):
                buffer.extend(chunk)
                if len(buffer) > maximum:
                    raise SlicerWorkerError("Prusa 3 profile catalogue exceeds limits.")
        data = json.loads(buffer)
        expected = {"version", "printers"} | ({"printer", "processes", "bed_size_mm"} if printer is not None else set())
        if stock is not None:
            expected.add("process_values")
        if not isinstance(data, dict) or set(data) != expected or data["version"] != PRUSA3_STOCK_VERSION:
            raise SlicerWorkerError("Invalid Prusa 3 catalogue identity.")
        _stock_names(data["printers"])
        if printer is not None:
            if data["printer"] != printer or printer not in data["printers"]:
                raise SlicerWorkerError("Invalid Prusa 3 printer identity.")
            size = data["bed_size_mm"]
            if (not isinstance(size, list) or len(size) != 3
                    or not all(type(v) in (int, float) and 0 < v <= 1000 and math.isfinite(v) for v in size)):
                raise SlicerWorkerError("Invalid Prusa 3 stock bed geometry.")
            rows = data["processes"]
            if not isinstance(rows, list) or len(rows) > 10000:
                raise SlicerWorkerError("Invalid Prusa 3 process catalogue.")
            for row in rows:
                if not isinstance(row, dict) or set(row) != {"name", "tools", "materials"}:
                    raise SlicerWorkerError("Invalid Prusa 3 process record.")
                _stock_name(row["name"])
                _stock_names(row["tools"])
                _stock_names(row["materials"])
        if stock is not None:
            values = data["process_values"]
            limits = {"layer_height":(.05,1),"wall_loops":(1,12),"sparse_infill_density":(0,100)}
            if (not isinstance(values,dict) or set(values)!=set(limits)
                    or any(type(v) not in ((int,) if key=="wall_loops" else (int,float))
                           or not limits[key][0]<=v<=limits[key][1] or not math.isfinite(v)
                           for key,v in values.items())):
                raise SlicerWorkerError("Invalid Prusa 3 stock process metadata.")
        return data
    except (requests.RequestException, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SlicerWorkerError("Prusa 3 profile catalogue request failed.") from exc
    finally:
        session.close()
