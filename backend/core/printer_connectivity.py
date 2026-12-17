from __future__ import annotations

import asyncio
import json
import math
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Callable
from urllib.parse import urlparse, quote

import requests
import websockets
from websockets.exceptions import WebSocketException
from django.utils import timezone

from .live_print_jobs import sync_print_job_from_snapshot
from .print_material_reporting import weight
from .live_material_slots import sync_live_material_slots
from .manufacturer_printer_adapters import (
    ManufacturerAdapterError,
    normalise_anycubic_endpoint,
    normalise_bambu_endpoint,
    normalise_flashforge_endpoint,
    normalise_prusalink_endpoint,
    poll_anycubic_local,
    poll_bambu_local,
    poll_flashforge,
    poll_prusalink,
)


class PrinterConnectionError(RuntimeError):
    pass


@dataclass(frozen=True)
class AdapterDefinition:
    key: str
    label: str
    supported: bool
    experimental: bool
    local_first: bool
    capabilities: dict


COMMON_MONITORING = {
    "online": True,
    "printer_state": True,
    "job": True,
    "progress": True,
    "elapsed_time": True,
    "remaining_time": True,
    "temperatures": True,
    "filename": True,
    "thumbnail": False,
    "camera": False,
    "warnings": True,
    "materials": False,
    "pause": False,
    "resume": False,
    "cancel": False,
    "start_print": False,
}


ADAPTERS = {
    "moonraker": AdapterDefinition(
        key="moonraker",
        label="Moonraker / Klipper",
        supported=True,
        experimental=False,
        local_first=True,
        capabilities={
            **COMMON_MONITORING,
            "pause": True,
            "resume": True,
            "cancel": True,
            "macros": True,
        },
    ),
    "octoprint": AdapterDefinition(
        key="octoprint",
        label="OctoPrint",
        supported=True,
        experimental=False,
        local_first=True,
        capabilities={
            **COMMON_MONITORING,
            "pause": True,
            "resume": True,
            "cancel": True,
        },
    ),
    "creality_local": AdapterDefinition(
        key="creality_local",
        label="Creality local",
        supported=True,
        experimental=True,
        local_first=True,
        capabilities={
            **COMMON_MONITORING,
            "materials": True,
            "camera": True,
            "pause": True,
            "resume": True,
            "cancel": True,
        },
    ),
    "simplyprint": AdapterDefinition(
        key="simplyprint",
        label="SimplyPrint",
        supported=False,
        experimental=False,
        local_first=False,
        capabilities={**COMMON_MONITORING, "materials": True},
    ),
    "bambu_local": AdapterDefinition(
        key="bambu_local",
        label="Bambu Lab local",
        supported=True,
        experimental=True,
        local_first=True,
        capabilities={
            **COMMON_MONITORING,
            "camera": True,
            "materials": True,
            "pause": True,
            "resume": True,
            "cancel": True,
        },
    ),
    "anycubic": AdapterDefinition(
        "anycubic",
        "Anycubic LAN",
        True,
        True,
        True,
        {
            **COMMON_MONITORING,
            "camera": True,
            "materials": True,
            "pause": True,
            "resume": True,
            "cancel": True,
        },
    ),
    "flashforge": AdapterDefinition(
        "flashforge",
        "FlashForge local",
        True,
        True,
        True,
        {
            **COMMON_MONITORING,
            "camera": True,
            "materials": True,
            "pause": True,
            "resume": True,
            "cancel": True,
        },
    ),
    "prusa": AdapterDefinition(
        "prusa",
        "PrusaLink",
        True,
        True,
        True,
        {**COMMON_MONITORING, "camera": True, "pause": True, "resume": True, "cancel": True},
    ),
    "elegoo": AdapterDefinition(
        "elegoo",
        "Elegoo · Moonraker",
        True,
        True,
        True,
        {**COMMON_MONITORING, "pause": True, "resume": True, "cancel": True},
    ),
    "qidi": AdapterDefinition(
        "qidi",
        "QIDI · Moonraker",
        True,
        True,
        True,
        {**COMMON_MONITORING, "camera": True, "pause": True, "resume": True, "cancel": True},
    ),
    "sovol": AdapterDefinition(
        "sovol",
        "Sovol · Moonraker",
        True,
        True,
        True,
        {**COMMON_MONITORING, "camera": True, "pause": True, "resume": True, "cancel": True},
    ),
    "snapmaker": AdapterDefinition(
        "snapmaker",
        "Snapmaker U1 · Moonraker",
        True,
        True,
        True,
        {**COMMON_MONITORING, "camera": True, "pause": True, "resume": True, "cancel": True},
    ),
    "voron": AdapterDefinition(
        "voron",
        "Voron · Moonraker",
        True,
        True,
        True,
        {**COMMON_MONITORING, "camera": True, "pause": True, "resume": True, "cancel": True, "macros": True},
    ),
    "other": AdapterDefinition("other", "Other / custom", False, True, True, dict(COMMON_MONITORING)),
}


ADAPTER_VALIDATION = {
    "moonraker": {
        "validation": "established_protocol",
        "validation_label": "Established protocol",
        "protocol": "Moonraker / Klipper HTTP",
        "compatibility_hint": "Any printer exposing a compatible Moonraker HTTP API.",
    },
    "octoprint": {
        "validation": "established_protocol",
        "validation_label": "Established protocol",
        "protocol": "OctoPrint HTTP API",
        "compatibility_hint": "Any printer managed through a compatible OctoPrint server.",
    },
    "creality_local": {
        "validation": "hardware_validated",
        "validation_label": "Hardware validated",
        "protocol": "Creality LAN WebSocket",
        "compatibility_hint": "Validated on MakerVault development hardware with a Creality K2; other K-series firmware remains experimental.",
    },
    "bambu_local": {
        "validation": "community_validation",
        "validation_label": "Community validation required",
        "protocol": "Bambu LAN MQTT/TLS",
        "compatibility_hint": "Bambu Lab printers that expose LAN MQTT with a serial number and LAN access code.",
    },
    "prusa": {
        "validation": "community_validation",
        "validation_label": "Community validation required",
        "protocol": "PrusaLink local HTTP API",
        "compatibility_hint": "Printers running a compatible PrusaLink local API.",
    },
    "anycubic": {
        "validation": "community_validation",
        "validation_label": "Community validation required",
        "protocol": "Anycubic signed LAN HTTP + MQTT",
        "compatibility_hint": "Targets Kobra 3 / Kobra S1-generation LAN mode and ACE/ACE Pro telemetry where exposed.",
    },
    "flashforge": {
        "validation": "community_validation",
        "validation_label": "Community validation required",
        "protocol": "FlashForge local HTTP",
        "compatibility_hint": "Targets newer FlashForge local APIs exposing port 8898 detail telemetry and optional material-station data.",
    },
    "elegoo": {
        "validation": "community_validation",
        "validation_label": "Community validation required",
        "protocol": "Moonraker / Klipper HTTP",
        "compatibility_hint": "Neptune 4 family and OrangeStorm models that expose Moonraker; not a generic Centauri profile.",
    },
    "qidi": {
        "validation": "community_validation",
        "validation_label": "Community validation required",
        "protocol": "Moonraker / Klipper HTTP",
        "compatibility_hint": "Klipper-based QIDI models such as Plus4, Q1 Pro, X-Max 3, X-Plus 3, X-Smart 3 and Q2.",
    },
    "sovol": {
        "validation": "community_validation",
        "validation_label": "Community validation required",
        "protocol": "Moonraker / Klipper HTTP",
        "compatibility_hint": "SV08-family printers and other Sovol models that actually expose Moonraker.",
    },
    "snapmaker": {
        "validation": "community_validation",
        "validation_label": "Community validation required",
        "protocol": "Moonraker / Klipper HTTP",
        "compatibility_hint": "Snapmaker U1. Older Snapmaker product families are not assumed to use this protocol.",
    },
    "voron": {
        "validation": "community_validation",
        "validation_label": "Community validation required",
        "protocol": "Moonraker / Klipper HTTP",
        "compatibility_hint": "Voron/community Klipper installations with Moonraker enabled.",
    },
    "simplyprint": {
        "validation": "planned",
        "validation_label": "Service integration",
        "protocol": "SimplyPrint API",
        "compatibility_hint": "Optional cloud/service source; not required for local printer monitoring.",
    },
    "other": {
        "validation": "planned",
        "validation_label": "Not implemented",
        "protocol": "",
        "compatibility_hint": "Reserved for future/custom adapters.",
    },
}


def adapter_catalogue() -> list[dict]:
    rows = []
    for item in ADAPTERS.values():
        validation = ADAPTER_VALIDATION.get(item.key, {
            "validation": "community_validation" if item.experimental else "planned",
            "validation_label": "Community validation required" if item.experimental else "Planned",
            "protocol": "",
            "compatibility_hint": "",
        })
        rows.append({
            "key": item.key,
            "label": item.label,
            "supported": item.supported,
            "experimental": item.experimental,
            "local_first": item.local_first,
            "capabilities": item.capabilities,
            **validation,
        })
    return rows


def normalise_printer_endpoint(raw_url: str) -> str:
    value = str(raw_url or "").strip().rstrip("/")
    if not value:
        raise PrinterConnectionError("Enter the printer service URL.")
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"}:
        raise PrinterConnectionError("Printer service URLs must use HTTP or HTTPS.")
    if not parsed.hostname:
        raise PrinterConnectionError("Printer service URL must include a host.")
    if parsed.username or parsed.password:
        raise PrinterConnectionError("Do not embed credentials in the printer service URL.")
    return value


def normalise_moonraker_endpoint(raw_url: str) -> str:
    """Normalise a Moonraker HTTP endpoint while preserving route prefixes."""
    value = str(raw_url or "").strip().rstrip("/")
    if not value:
        raise PrinterConnectionError("Enter the Moonraker printer host or URL.")
    if "://" not in value:
        parsed = urlparse("//" + value)
        scheme = "http"
    else:
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"}:
            raise PrinterConnectionError("Moonraker endpoints must use HTTP or HTTPS.")
        scheme = parsed.scheme
    if not parsed.hostname:
        raise PrinterConnectionError("Moonraker endpoint must include a host.")
    if parsed.username or parsed.password:
        raise PrinterConnectionError("Do not embed credentials in the Moonraker endpoint.")

    host = parsed.hostname
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    # Preserve explicit reverse-proxy URLs and route prefixes. Bare hosts use
    # Moonraker's conventional 7125 port.
    explicit_url = "://" in value
    port = parsed.port if parsed.port else (None if explicit_url and parsed.path not in {"", "/"} else 7125)
    suffix = f":{port}" if port else ""
    path = (parsed.path or "").rstrip("/")
    return f"{scheme}://{host}{suffix}{path}"


def normalise_creality_endpoint(raw_url: str) -> str:
    """Return the Creality LAN WebSocket endpoint used by Creality Print.

    Existing MakerVault printers commonly store only a host/IP in
    `connection_host`, so the adapter accepts a bare host as well as HTTP/WS
    URLs and canonicalises them to the local WebSocket service on port 9999.
    """
    value = str(raw_url or "").strip().rstrip("/")
    if not value:
        raise PrinterConnectionError("Enter the Creality printer host or WebSocket URL.")

    if "://" not in value:
        parsed = urlparse("//" + value)
        scheme = "ws"
    else:
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https", "ws", "wss"}:
            raise PrinterConnectionError("Creality local endpoints must use a host, HTTP(S), or WS(S) URL.")
        scheme = "wss" if parsed.scheme in {"https", "wss"} else "ws"

    if not parsed.hostname:
        raise PrinterConnectionError("Creality local endpoint must include a host.")
    if parsed.username or parsed.password:
        raise PrinterConnectionError("Do not embed credentials in the Creality printer endpoint.")

    host = parsed.hostname
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"

    # Creality Print's local WebSocket protocol is exposed on 9999. Preserve
    # an explicitly supplied WS/WSS port for reverse proxies/test fixtures;
    # ordinary HTTP UI ports are not the telemetry service.
    port = parsed.port if parsed.scheme in {"ws", "wss"} and parsed.port else 9999
    return f"{scheme}://{host}:{port}"


def normalise_connection_endpoint(adapter: str, raw_url: str) -> str:
    if adapter in {"moonraker", "elegoo", "qidi", "sovol", "snapmaker", "voron"}:
        return normalise_moonraker_endpoint(raw_url)
    if adapter == "creality_local":
        return normalise_creality_endpoint(raw_url)
    if adapter == "bambu_local":
        try:
            return normalise_bambu_endpoint(raw_url)
        except ManufacturerAdapterError as exc:
            raise PrinterConnectionError(str(exc)) from exc
    if adapter == "prusa":
        try:
            return normalise_prusalink_endpoint(raw_url)
        except ManufacturerAdapterError as exc:
            raise PrinterConnectionError(str(exc)) from exc
    if adapter == "flashforge":
        try:
            return normalise_flashforge_endpoint(raw_url)
        except ManufacturerAdapterError as exc:
            raise PrinterConnectionError(str(exc)) from exc
    if adapter == "anycubic":
        try:
            return normalise_anycubic_endpoint(raw_url)
        except ManufacturerAdapterError as exc:
            raise PrinterConnectionError(str(exc)) from exc
    return normalise_printer_endpoint(raw_url)


def _json(response, context: str) -> dict:
    if response.status_code >= 400:
        raise PrinterConnectionError(f"{context} returned HTTP {response.status_code}.")
    try:
        payload = response.json()
    except ValueError as exc:
        raise PrinterConnectionError(f"{context} returned invalid JSON.") from exc
    if not isinstance(payload, dict):
        raise PrinterConnectionError(f"{context} returned an unexpected response.")
    return payload


def _get(url: str, *, headers=None, timeout=(3, 8)) -> dict:
    try:
        response = requests.get(
            url,
            headers=headers or {},
            timeout=timeout,
            allow_redirects=False,
        )
    except requests.RequestException as exc:
        raise PrinterConnectionError("MakerVault could not reach the printer service.") from exc
    return _json(response, "Printer service")


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _flag(value, default=False):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    number = _finite_number(value)
    if number is not None:
        return number != 0
    text = str(value).strip().casefold()
    if text in {"true", "yes", "on", "connected", "online"}:
        return True
    if text in {"false", "no", "off", "disconnected", "offline", ""}:
        return False
    return default


def _seconds(value):
    number = _number(value)
    if number is None or number < 0:
        return None
    return int(round(number))


def _temperature(actual=None, target=None):
    return {
        "actual_c": _number(actual),
        "target_c": _number(target),
    }


def _blank_snapshot(adapter: str) -> dict:
    return {
        "adapter": adapter,
        "online": False,
        "state": "unknown",
        "state_label": "Unknown",
        "job": {
            "file_name": "",
            "progress": None,
            "elapsed_seconds": None,
            "remaining_seconds": None,
            "current_layer": None,
            "total_layers": None,
        },
        "temperatures": {},
        "thumbnail_url": "",
        "camera_url": "",
        "warnings": [],
        "materials": [],
        "source_metadata": {},
        "captured_at": timezone.now().isoformat(),
    }


def poll_moonraker(endpoint_url: str, config: dict | None = None) -> dict:
    base = normalise_printer_endpoint(endpoint_url)
    headers = {
        "Accept": "application/json",
        "User-Agent": "MakerVault/0.7.3 (+Moonraker live printer adapter)",
    }
    api_key = str((config or {}).get("api_key") or "").strip()
    if api_key:
        headers["X-Api-Key"] = api_key

    server = _get(base + "/server/info", headers=headers)
    objects = _get(
        base + "/printer/objects/query?print_stats&display_status&virtual_sdcard&extruder&heater_bed&heaters&toolhead",
        headers=headers,
    )
    result = objects.get("result") or {}
    status = result.get("status") or {}
    print_stats = status.get("print_stats") or {}
    print_info = print_stats.get("info") or {}
    pause_resume = {}
    # pause_resume is a Klipper optional object. Query it separately only
    # when print_stats indicates an active job, so a printer without the
    # module never loses its whole telemetry snapshot.
    if (str(print_stats.get("state") or "").strip().lower() == "printing"
            and print_stats.get("filename")):
        try:
            optional = _get(base + "/printer/objects/query?pause_resume", headers=headers)
            pause_resume = ((optional.get("result") or {}).get("status") or {}).get("pause_resume") or {}
        except PrinterConnectionError:
            pause_resume = {}
    display = status.get("display_status") or {}
    virtual_sd = status.get("virtual_sdcard") or {}
    extruder = status.get("extruder") or {}
    bed = status.get("heater_bed") or {}

    # Discover actual heaters, rather than guessing tool count from the model.
    heaters = status.get("heaters")
    available = heaters.get("available_heaters", []) if isinstance(heaters, dict) else []
    available = available if isinstance(available, list) else []
    extra_tools = sorted({
        name for name in available
        if isinstance(name, str) and re.fullmatch(r"extruder[1-9][0-9]?", name)
    }, key=lambda name: int(name[8:]))[:32]
    temperatures = {
        "tool0": _temperature(extruder.get("temperature"), extruder.get("target")),
        "bed": _temperature(bed.get("temperature"), bed.get("target")),
    }
    tool_names = {"tool0": "extruder"} if isinstance(status.get("extruder"), dict) else {}
    tool_warnings = []
    if extra_tools:
        try:
            extra = _get(base + "/printer/objects/query?" + "&".join(extra_tools), headers=headers)
            extra_status = (extra.get("result") or {}).get("status") or {}
            for name in extra_tools:
                value = extra_status.get(name)
                if isinstance(value, dict):
                    key = "tool" + name[8:]
                    temperatures[key] = _temperature(value.get("temperature"), value.get("target"))
                    tool_names[key] = name
        except PrinterConnectionError:
            tool_warnings.append("Additional nozzle temperatures are temporarily unavailable.")
    toolhead = status.get("toolhead")
    active_extruder = toolhead.get("extruder") if isinstance(toolhead, dict) else None
    active_tool = next((key for key, name in tool_names.items() if name == active_extruder), None)

    state = str(print_stats.get("state") or "").strip().lower() or "unknown"
    state_map = {
        "standby": "idle",
        "printing": "printing",
        "paused": "paused",
        "complete": "complete",
        "cancelled": "cancelled",
        "error": "error",
    }
    normalised_state = state_map.get(state, state)
    # Klipper can signal a paused macro through pause_resume while print_stats
    # still reflects the last reported 'printing' status. Trust the explicit
    # flag only for a currently identified, nonterminal print.
    if (normalised_state in {"printing", "paused"}
            and print_stats.get("filename")
            and isinstance(pause_resume, dict)
            and pause_resume.get("is_paused") is True):
        normalised_state = "paused"
    progress = _number(virtual_sd.get("progress"))
    if progress is None:
        progress = _number(display.get("progress"))
    if progress is not None:
        progress = max(0.0, min(100.0, progress * 100 if progress <= 1 else progress))

    elapsed = _seconds(print_stats.get("print_duration"))
    remaining = None
    if progress and elapsed is not None and progress > 0:
        remaining = max(0, int(round((elapsed / (progress / 100.0)) - elapsed)))

    snapshot = _blank_snapshot("moonraker")
    snapshot.update({
        "online": True,
        "state": normalised_state,
        "state_label": normalised_state.replace("_", " ").title(),
        "job": {
            "file_name": str(print_stats.get("filename") or ""),
            "progress": round(progress, 2) if progress is not None else None,
            "elapsed_seconds": elapsed,
            "remaining_seconds": remaining,
            "current_layer": print_info.get("current_layer"),
            "total_layers": print_info.get("total_layer"),
        },
        "temperatures": temperatures,
        "warnings": [
            str(item)
            for item in ((server.get("result") or {}).get("warnings") or [])
            if str(item).strip()
        ] + tool_warnings,
        "source_metadata": {
            "filament_runout": any(str(value or "").strip().lower() in {
                "filament runout", "filament runout detected", "out of filament", "filament runout!"
            } for value in (print_stats.get("message"), display.get("message"))),
            "klippy_state": str((server.get("result") or {}).get("klippy_state") or ""),
            "virtual_sdcard_active": virtual_sd.get("is_active") is True,
            "moonraker_version": str((server.get("result") or {}).get("moonraker_version") or ""),
            "tool_names": tool_names,
            "active_tool": active_tool,
        },
        "captured_at": timezone.now().isoformat(),
    })
    filename = snapshot["job"]["file_name"]
    filament_mm = _number(print_stats.get("filament_used"))
    if filename and filament_mm is not None and not isinstance(print_stats.get("filament_used"), bool) and math.isfinite(filament_mm) and filament_mm >= 0:
        snapshot["job"]["filament_used_mm"] = filament_mm
        try:
            raw_metadata = _get(base + "/server/files/metadata?filename=" + quote(filename, safe=""), headers=headers).get("result")
            metadata = raw_metadata if isinstance(raw_metadata, dict) else {}
            grams = weight(metadata.get("filament_weight_total"))
            length = _number(metadata.get("filament_total"))
            if grams is not None:
                snapshot["job"]["filament_estimated_g"] = grams
            if grams is not None and length is not None and not isinstance(metadata.get("filament_total"), bool) and math.isfinite(length) and length > 0:
                consumed = weight(Decimal(str(grams)) * Decimal(str(filament_mm)) / Decimal(str(length)))
                if consumed is not None:
                    snapshot["job"]["filament_used_g"] = consumed
                    snapshot["job"]["filament_usage_estimated"] = True
                    snapshot["job"]["filament_usage_basis"] = "extrusion_length"
        except PrinterConnectionError:
            snapshot["warnings"].append("Filament weight metadata is temporarily unavailable.")
    return snapshot


def poll_octoprint(endpoint_url: str, config: dict | None = None) -> dict:
    base = normalise_printer_endpoint(endpoint_url)
    api_key = str((config or {}).get("api_key") or "").strip()
    headers = {
        "Accept": "application/json",
        "User-Agent": "MakerVault/0.7.3 (+OctoPrint live printer adapter)",
    }
    if api_key:
        headers["X-Api-Key"] = api_key

    version = _get(base + "/api/version", headers=headers)
    job_payload = _get(base + "/api/job", headers=headers)
    printer_payload = _get(base + "/api/printer", headers=headers)

    state_text = str((job_payload.get("state") or printer_payload.get("state", {}).get("text") or "Unknown")).strip()
    lower = state_text.casefold()
    if lower in {"pausing", "resuming", "cancelling", "canceling", "finishing"}:
        state = "processing"
    elif "print" in lower:
        state = "paused" if "pause" in lower else "printing"
    elif "pause" in lower:
        state = "paused"
    elif "error" in lower or "offline" in lower:
        state = "error"
    elif "cancel" in lower:
        state = "cancelled"
    elif "complete" in lower or "finish" in lower:
        state = "complete"
    else:
        state = "idle"

    progress_data = job_payload.get("progress") or {}
    completion = _number(progress_data.get("completion"))
    if completion is not None:
        # OctoPrint's documented job response reports completion as a 0..1
        # fraction. Accept 0..100 values too for compatibility with plugins
        # and older/alternate response shims.
        completion = completion * 100 if 0 <= completion <= 1 else completion
    job = job_payload.get("job") or {}
    file_data = job.get("file") or {}
    elapsed = _seconds(progress_data.get("printTime"))
    remaining = _seconds(progress_data.get("printTimeLeft"))
    if remaining is None:
        estimated = _seconds(job.get("estimatedPrintTime"))
        if estimated is not None and elapsed is not None:
            remaining = max(0, estimated - elapsed)
    temps = printer_payload.get("temperature") or {}
    tool0 = temps.get("tool0") or {}
    bed = temps.get("bed") or {}

    snapshot = _blank_snapshot("octoprint")
    snapshot.update({
        "online": True,
        "state": state,
        "state_label": state_text or state.title(),
        "job": {
            "file_name": str(file_data.get("path") or file_data.get("name") or file_data.get("display") or ""),
            "progress": round(max(0.0, min(100.0, completion)), 2) if completion is not None else None,
            "elapsed_seconds": elapsed,
            "remaining_seconds": remaining,
            "current_layer": None,
            "total_layers": None,
        },
        "temperatures": {
            "tool0": _temperature(tool0.get("actual"), tool0.get("target")),
            "bed": _temperature(bed.get("actual"), bed.get("target")),
        },
        "warnings": [str(job_payload.get("error"))] if job_payload.get("error") else [],
        "source_metadata": {
            "api": str(version.get("api") or ""),
            "server": str(version.get("server") or ""),
            "text": str(version.get("text") or ""),
        },
        "captured_at": timezone.now().isoformat(),
    })
    return snapshot


def _finite_number(value):
    number = _number(value)
    if number is None or not math.isfinite(number):
        return None
    return number


def _creality_state(payload: dict, *, ignore_error=False) -> str:
    err = payload.get("err")
    errcode = _finite_number(err.get("errcode") if isinstance(err, dict) else err)
    if not ignore_error and errcode not in (None, 0):
        return "error"

    filename = str(payload.get("printFileName") or "").strip()
    progress = _finite_number(
        payload.get("printProgress")
        if payload.get("printProgress") is not None
        else payload.get("dProgress")
    )
    raw_state = _finite_number(payload.get("state"))
    raw_state = int(raw_state) if raw_state is not None else None

    # A K2 can pause during self-test before G-code extrusion begins. The
    # explicit paused state must win over the self-test progress marker so
    # Resume remains available when the operator clears a build-plate warning.
    if filename and raw_state == 5:
        return "paused"
    if filename and raw_state == 4:
        return "cancelled"
    self_test = _finite_number(payload.get("withSelfTest"))
    if self_test is not None and 1 <= self_test <= 99:
        return "self-testing"

    if filename:
        if progress is not None and progress >= 100:
            return "complete"
        if raw_state == 1:
            return "printing"
        if raw_state == 0:
            return "processing"
    return "idle"


def _normalise_creality_colour(value) -> str:
    text = str(value or "").strip().lstrip("#")
    if len(text) == 7 and text.startswith("0"):
        text = text[1:]
    if len(text) >= 8:
        text = text[:6]
    if len(text) == 6 and all(char in "0123456789abcdefABCDEF" for char in text):
        return "#" + text.lower()
    return ""


def _creality_boxs_info(payload) -> dict | None:
    if not isinstance(payload, dict):
        return None
    if isinstance(payload.get("boxsInfo"), dict):
        return payload["boxsInfo"]
    params = payload.get("params")
    if isinstance(params, dict) and isinstance(params.get("boxsInfo"), dict):
        return params["boxsInfo"]
    return None


def _creality_materials(boxs_info) -> list[dict]:
    if not isinstance(boxs_info, dict):
        return []
    boxes = boxs_info.get("materialBoxs")
    if not isinstance(boxes, list):
        return []

    result = []
    for box in boxes:
        if not isinstance(box, dict):
            continue
        try:
            box_type = int(box.get("type") or 0)
            box_id = int(box.get("id"))
        except (TypeError, ValueError):
            continue
        if box_type != 0 or not 1 <= box_id <= 4:
            continue
        materials = box.get("materials")
        if not isinstance(materials, list):
            continue
        for raw in materials:
            if not isinstance(raw, dict):
                continue
            try:
                slot_id = int(raw.get("id"))
                material_state = int(raw.get("state") or 0)
            except (TypeError, ValueError):
                continue
            if material_state <= 0 or not 0 <= slot_id <= 3:
                continue
            percent = _finite_number(raw.get("percent"))
            result.append({
                "system": "creality_cfs",
                "unit_index": box_id - 1,
                "slot_index": slot_id,
                "vendor": str(raw.get("vendor") or ""),
                "material": str(raw.get("type") or ""),
                "product_name": str(raw.get("name") or ""),
                "color_hex": _normalise_creality_colour(raw.get("color")),
                "remaining_percent": max(0.0, min(100.0, percent)) if percent is not None else None,
                "selected": _flag(raw.get("selected")),
                "rfid_detected": material_state == 2,
                "material_code": str(raw.get("rfid") or ""),
                "min_temp_c": _finite_number(raw.get("minTemp")),
                "max_temp_c": _finite_number(raw.get("maxTemp")),
                "box_temperature_c": _finite_number(box.get("temp")),
                "box_humidity_percent": _finite_number(box.get("humidity")),
            })
    return result


def normalise_creality_snapshot(payload: dict) -> dict:
    """Convert Creality's proprietary LAN telemetry into MakerVault's contract."""
    if not isinstance(payload, dict):
        raise PrinterConnectionError("Creality printer returned an unexpected telemetry payload.")

    state = _creality_state(payload)
    activity_state = _creality_state(payload, ignore_error=True)
    # K-series firmware may keep an old errcode latched after the user
    # dismisses a warning. Trust *unambiguous* job telemetry over that
    # historical error while retaining the raw warning for diagnostics.
    # Do not let 100% alone override an explicit pause/cancel/failure state:
    # those signals may remain after an interrupted print.
    raw_state = _finite_number(payload.get("state"))
    raw_state = int(raw_state) if raw_state is not None else None
    filename_present = bool(str(payload.get("printFileName") or "").strip())
    if state == "error" and filename_present:
        if activity_state == "printing" and raw_state == 1:
            state = "printing"
        elif activity_state == "complete" and raw_state in (0, 1):
            state = "complete"
    progress = _finite_number(
        payload.get("printProgress")
        if payload.get("printProgress") is not None
        else payload.get("dProgress")
    )
    if progress is not None:
        progress = max(0.0, min(100.0, progress))

    filename = str(payload.get("printFileName") or "").strip().replace("\\", "/")
    filename = filename.rsplit("/", 1)[-1] if filename else ""

    err = payload.get("err") if isinstance(payload.get("err"), dict) else {}
    errcode = _finite_number(err.get("errcode"))
    warnings = []
    if errcode not in (None, 0):
        key = err.get("key")
        warnings.append(
            f"Creality error {int(errcode)}"
            + (f" (key {key})" if key not in (None, "") else "")
        )

    cfs_info = payload.get("boxsInfo")
    materials = _creality_materials(cfs_info)

    snapshot = _blank_snapshot("creality_local")
    snapshot.update({
        "online": _flag(payload.get("connect"), default=True),
        "state": state,
        "state_label": {
            "self-testing": "Self-testing",
            "processing": "Preparing",
            "complete": "Complete",
            "cancelled": "Stopped",
        }.get(state, state.replace("_", " ").title()),
        "job": {
            "file_name": filename,
            "progress": round(progress, 2) if progress is not None else None,
            "elapsed_seconds": _seconds(payload.get("printJobTime")),
            "remaining_seconds": _seconds(payload.get("printLeftTime")),
            "current_layer": int(_finite_number(payload.get("layer"))) if _finite_number(payload.get("layer")) is not None else None,
            "total_layers": int(_finite_number(payload.get("TotalLayer"))) if _finite_number(payload.get("TotalLayer")) is not None else None,
        },
        "temperatures": {
            "tool0": _temperature(payload.get("nozzleTemp"), payload.get("targetNozzleTemp")),
            "bed": _temperature(payload.get("bedTemp0"), payload.get("targetBedTemp0")),
            "chamber": _temperature(payload.get("boxTemp"), payload.get("targetBoxTemp")),
        },
        "warnings": warnings,
        "materials": materials,
        "source_metadata": {
            "hostname": str(payload.get("hostname") or ""),
            "model": str(payload.get("model") or ""),
            "model_version": str(payload.get("modelVersion") or ""),
            "raw_state": payload.get("state"),
            "filament_runout": str(err.get("key") or "").lower() in {"filament_runout", "filament runout", "out_of_filament"},
            "activity_state": activity_state,
            "print_id": str(payload.get("printId") or ""),
            "print_start_time": payload.get("printStartTime"),
            "power_loss_recovery": _flag(payload.get("repoPlrStatus")),
            "device_state": payload.get("deviceState"),
            "cfs_connected": _flag(payload.get("cfsConnect")) or bool(materials),
            "cfs_loaded_slots": len(materials),
            "webrtc_support": _flag(payload.get("webrtcSupport")),
            "video_available": _flag(payload.get("video")) or _flag(payload.get("video1")),
            "feedrate_percent": _finite_number(payload.get("curFeedratePct")),
            "flowrate_percent": _finite_number(payload.get("curFlowratePct")),
            "model_fan_percent": _finite_number(payload.get("modelFanPct")),
            "case_fan_percent": _finite_number(payload.get("caseFanPct")),
            "auxiliary_fan_percent": _finite_number(payload.get("auxiliaryFanPct")),
            "used_material_length": _finite_number(payload.get("usedMaterialLength")),
            "material_status": payload.get("materialStatus"),
            "protocol": "Creality LAN WebSocket :9999",
        },
        "captured_at": timezone.now().isoformat(),
    })
    return snapshot


def _creality_payload_data(payload) -> dict:
    if not isinstance(payload, dict):
        return {}
    params = payload.get("params")
    if isinstance(params, dict):
        result = dict(payload)
        result.pop("params", None)
        result.update(params)
        return result
    return dict(payload)


async def _fetch_creality_status(endpoint_url: str) -> dict:
    uri = normalise_creality_endpoint(endpoint_url)
    merged = {}
    try:
        async with websockets.connect(
            uri,
            ping_interval=None,
            subprotocols=["wsslicer"],
            open_timeout=5,
            close_timeout=1,
            proxy=None,
        ) as ws:
            # K-series printers normally send a complete status frame
            # immediately. ReqPrinterPara gives us a deterministic fallback and
            # is read-only.
            await ws.send(json.dumps(
                {"method": "get", "params": {"ReqPrinterPara": 1}},
                separators=(",", ":"),
            ))
            await ws.send(json.dumps(
                {"method": "get", "params": {"boxsInfo": 1}},
                separators=(",", ":"),
            ))
            deadline = asyncio.get_running_loop().time() + 7
            while asyncio.get_running_loop().time() < deadline:
                timeout = max(0.1, deadline - asyncio.get_running_loop().time())
                raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
                if isinstance(raw, (bytes, bytearray)):
                    raw = raw.decode("utf-8", "ignore")
                if raw == "ok":
                    continue
                try:
                    payload = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                if isinstance(payload, dict) and payload.get("ModeCode") == "heart_beat":
                    await ws.send("ok")
                    continue
                boxs_info = _creality_boxs_info(payload)
                if boxs_info is not None:
                    merged["boxsInfo"] = boxs_info

                data = _creality_payload_data(payload)
                if data:
                    # Do not flatten the nested CFS payload over the telemetry
                    # namespace; it has its own normaliser above.
                    data.pop("boxsInfo", None)
                    merged.update(data)

                enough = (
                    "state" in merged
                    and ("printProgress" in merged or "dProgress" in merged)
                    and "nozzleTemp" in merged
                    and "bedTemp0" in merged
                )
                cfs_expected = _flag(merged.get("cfsConnect"))
                if enough and (not cfs_expected or "boxsInfo" in merged):
                    return merged
    except (OSError, asyncio.TimeoutError, WebSocketException) as exc:
        raise PrinterConnectionError("MakerVault could not reach the Creality LAN WebSocket service on port 9999.") from exc

    if merged:
        return merged
    raise PrinterConnectionError("The Creality printer connected but did not return usable telemetry.")


def poll_creality_local(endpoint_url: str, config: dict | None = None) -> dict:
    del config
    try:
        payload = asyncio.run(_fetch_creality_status(endpoint_url))
    except PrinterConnectionError:
        # Preserve the adapter's actionable network/protocol diagnostic.
        raise
    except RuntimeError as exc:
        raise PrinterConnectionError("MakerVault could not start the Creality telemetry reader.") from exc
    return normalise_creality_snapshot(payload)


POLLERS: dict[str, Callable[[str, dict | None], dict]] = {
    "moonraker": poll_moonraker,
    "elegoo": poll_moonraker,
    "qidi": poll_moonraker,
    "sovol": poll_moonraker,
    "snapmaker": poll_moonraker,
    "voron": poll_moonraker,
    "octoprint": poll_octoprint,
    "creality_local": poll_creality_local,
    "bambu_local": poll_bambu_local,
    "prusa": poll_prusalink,
    "flashforge": poll_flashforge,
    "anycubic": poll_anycubic_local,
}


def _creality_native_idle_evidence(snapshot):
    """Recognise an idle K-series state=0 without a second connection.

    Creality's state=0 can mean idle or preparation, and printFileName may
    retain the last completed/cancelled job. Require explicit idle device
    status, cleared targets AND cleared job counters before trusting it.
    Missing/ambiguous telemetry is never interpreted as idle.
    """
    if snapshot.get("state") != "processing" or not snapshot.get("online"):
        return False
    meta = snapshot.get("source_metadata") or {}
    if meta.get("raw_state") != 0 or meta.get("device_state") != 0:
        return False
    if meta.get("power_loss_recovery") or str(meta.get("material_status") or "0") not in {"0", "0.0"}:
        return False
    temperatures = snapshot.get("temperatures") or {}
    for key in ("tool0", "bed"):
        reading = temperatures.get(key) or {}
        target = _finite_number(reading.get("target_c"))
        if target is None or target > 0:
            return False
    job = snapshot.get("job") or {}
    for key in ("progress", "elapsed_seconds", "remaining_seconds", "current_layer"):
        value = _finite_number(job.get(key))
        if value is None or value != 0:
            return False
    return True


CREALITY_LATCHED_IDLE_MIN_SECONDS = 180


def _creality_latched_idle_signature(snapshot):
    """Return the complete inactive, *latched* job identity or fail closed.

    K2 firmware can retain a cancelled file's progress/remaining values while
    state=0, deviceState=0, heaters=off and the touchscreen/app show Idle.
    Neither counters nor a screen label alone proves a new print is safe.
    """
    if not isinstance(snapshot, dict) or snapshot.get("online") is not True:
        return None
    if snapshot.get("state") != "processing":
        return None
    meta = snapshot.get("source_metadata") or {}
    if meta.get("raw_state") != 0 or meta.get("device_state") != 0:
        return None
    if meta.get("power_loss_recovery"):
        return None
    if str(meta.get("material_status")) not in {"0", "0.0"}:
        return None
    if meta.get("activity_state") != "processing":
        return None
    temps = snapshot.get("temperatures") or {}
    for key in ("tool0", "bed"):
        target = _finite_number((temps.get(key) or {}).get("target_c"))
        if target is None or target != 0:
            return None
    job = snapshot.get("job") or {}
    if not job.get("file_name"):
        return None
    if _finite_number(job.get("elapsed_seconds")) != 0:
        return None
    if _finite_number(job.get("current_layer")) != 0:
        return None
    progress = _finite_number(job.get("progress"))
    remaining = _finite_number(job.get("remaining_seconds"))
    if progress is None or not 0 < progress < 100 or remaining is None or remaining <= 0:
        return None
    # Use all job identity and counter signals, so any new activity resets
    # the countdown even if Creality keeps the same file name.
    return [str(job["file_name"]), progress, remaining,
            str(meta.get("print_id") or ""), str(meta.get("print_start_time") or "")]


def _creality_latched_idle_evidence(connection, snapshot):
    """Require an unchanged, independent native poll history for 3 minutes."""
    signature = _creality_latched_idle_signature(snapshot)
    if signature is None:
        return False, None, None
    previous = (getattr(connection, "last_snapshot", None) or {}).get("source_metadata") or {}
    previous_signature = previous.get("idle_candidate_signature")
    previous_since = previous.get("idle_candidate_since")
    now = timezone.now()
    # Once the same inactive, latched printer response has been confirmed,
    # keep it idle on subsequent independent polls. Previously the first
    # confirmed poll discarded the candidate and the very next poll returned
    # to "Preparing" with the same unchanged old job counters.
    # Any changed signature or active state invalidates this confirmation.
    if (previous.get("native_idle_confirmed") is True
            and previous.get("native_idle_reason") == "latched_job_inactive_180s"
            and previous.get("latched_idle_signature") == signature
            and (getattr(connection, "last_snapshot", None) or {}).get("state") == "idle"):
        return True, None, signature
    if previous_signature != signature or not isinstance(previous_since, str):
        return False, now.isoformat(), signature
    try:
        since = timezone.datetime.fromisoformat(previous_since)
    except ValueError:
        return False, now.isoformat(), signature
    if timezone.is_naive(since) or since > now:
        return False, now.isoformat(), signature
    # The last comparison is with previously persisted telemetry; a repeat
    # of the same payload within a single poll cannot self-authorise idle.
    previous_at = (getattr(connection, "last_snapshot", None) or {}).get("captured_at")
    try:
        observed = timezone.datetime.fromisoformat(previous_at)
    except (TypeError, ValueError):
        return False, now.isoformat(), signature
    if timezone.is_naive(observed) or observed >= now:
        return False, now.isoformat(), signature
    return (now - since).total_seconds() >= CREALITY_LATCHED_IDLE_MIN_SECONDS, previous_since, signature


def _reconcile_creality_processing(connection, snapshot):
    """Clear a latched job only after independent, inactive native evidence."""
    direct = _creality_native_idle_evidence(snapshot)
    confirmed, candidate_since, signature = (
        (False, None, None) if direct else
        _creality_latched_idle_evidence(connection, snapshot)
    )
    if not direct and not confirmed:
        # Carry the observation window through the normal persisted snapshot.
        # Any active/changed state clears it; no state is forced to idle.
        if candidate_since is not None:
            result = dict(snapshot)
            metadata = dict(result.get("source_metadata") or {})
            metadata["idle_candidate_since"] = candidate_since
            metadata["idle_candidate_signature"] = signature
            result["source_metadata"] = metadata
            return result
        return snapshot
    result = dict(snapshot)
    result["state"] = "idle"
    result["state_label"] = "Idle"
    job = dict(result.get("job") or {})
    previous_filename = job.get("file_name") or ""
    job.update({"file_name": "", "progress": None, "elapsed_seconds": None,
                "remaining_seconds": None, "current_layer": None, "total_layers": None})
    result["job"] = job
    metadata = dict(result.get("source_metadata") or {})
    metadata.pop("idle_candidate_since", None)
    metadata.pop("idle_candidate_signature", None)
    if confirmed:
        metadata["latched_idle_signature"] = signature
    metadata.update({"native_idle_confirmed": True,
                     "native_idle_reason": "latched_job_inactive_180s" if confirmed else "cleared_job_counters",
                     "previous_job_filename": previous_filename,
                     # Downstream live history must never treat a stale
                     # cancelled print as a successful completion.
                     "activity_state": "idle"})
    result["source_metadata"] = metadata
    return result


# Versioned, read-only capability report. Every supported live adapter writes
# this on the next successful poll after an upgrade. Unknown is a valid result,
# and must never silently imply a physical toolchange.
MATERIAL_CAPABILITY_SCHEMA = 1
AUTOMATIC_FEEDERS = {
    "creality_local": "cfs_connected",
    "bambu_local": "ams_connected",
    "flashforge": "material_station_connected",
    "anycubic": "ace_connected",
}
MULTI_TOOL_ADAPTERS = {
    "moonraker", "prusa", "snapmaker", "elegoo", "qidi",
    "sovol", "voron", "octoprint", "other",
}


def material_capability_report(connection, snapshot):
    """Normalise material architecture evidence, never printer permissions."""
    metadata = snapshot.get("source_metadata") or {}
    metadata = metadata if isinstance(metadata, dict) else {}
    materials = snapshot.get("materials") or []
    materials = materials if isinstance(materials, list) else []
    report = {
        "schema_version": MATERIAL_CAPABILITY_SCHEMA,
        "available": False,
        "topology": "unknown",
        "detection": "unknown",
        "physical_toolchange_verified": False,
    }
    adapter = connection.adapter
    feeder_key = AUTOMATIC_FEEDERS.get(adapter)
    if feeder_key:
        # Positive observations from the adapter or actual discovered bays.
        # Do not infer from the printer model or an opt-in product flag.
        if metadata.get(feeder_key) is True or bool(materials):
            report.update(available=True, topology="single_nozzle_changer",
                          detection="live_telemetry")
        elif metadata.get(feeder_key) is False:
            report["detection"] = "not_observed"
        return report
    if adapter in MULTI_TOOL_ADAPTERS:
        tool_names = metadata.get("tool_names")
        if isinstance(tool_names, dict) and len(tool_names) > 1:
            # Multiple observed extruders prove multiple available tools,
            # but cannot distinguish IDEX from a toolchanger. Defer topology
            # selection to a capable adapter rather than guessing commands.
            report.update(available=True, topology="unknown",
                          detection="live_tool_inventory")
        return report
    return report


def poll_connection(connection) -> dict:
    definition = ADAPTERS.get(connection.adapter)
    if not definition:
        raise PrinterConnectionError("Unknown printer adapter.")
    if not definition.supported or connection.adapter not in POLLERS:
        suffix = " This adapter is awaiting community hardware validation." if definition.experimental else ""
        raise PrinterConnectionError(f"{definition.label} live polling is not implemented yet.{suffix}")
    if not connection.enabled:
        raise PrinterConnectionError("This printer connection is disabled.")

    try:
        snapshot = POLLERS[connection.adapter](connection.endpoint_url, connection.config or {})
    except ManufacturerAdapterError as exc:
        wrapped = PrinterConnectionError(str(exc))
        connection.status = "disconnected"
        connection.last_error = str(wrapped)
        connection.last_checked_at = timezone.now()
        connection.save(update_fields=["status", "last_error", "last_checked_at", "updated_at"])
        raise wrapped from exc
    except PrinterConnectionError as exc:
        connection.status = "disconnected"
        connection.last_error = str(exc)
        connection.last_checked_at = timezone.now()
        connection.save(update_fields=["status", "last_error", "last_checked_at", "updated_at"])
        raise

    if connection.adapter in {"elegoo", "qidi", "sovol", "snapmaker", "voron"}:
        source_metadata = dict(snapshot.get("source_metadata") or {})
        source_metadata["protocol"] = "Moonraker / Klipper"
        source_metadata["manufacturer_profile"] = connection.adapter
        snapshot = {
            **snapshot,
            "adapter": connection.adapter,
            "source_metadata": source_metadata,
        }

    if connection.adapter == "creality_local":
        snapshot = _reconcile_creality_processing(connection, snapshot)

    job_result = sync_print_job_from_snapshot(connection, snapshot)
    material_result = sync_live_material_slots(connection, snapshot)
    snapshot = {
        **snapshot,
        "maker_vault_job": job_result,
        "maker_vault_materials": material_result,
    }

    now = timezone.now()
    connection.status = "connected"
    connection.last_error = ""
    connection.last_checked_at = now
    connection.last_seen_at = now
    capabilities = dict(definition.capabilities)
    metadata = snapshot.get("source_metadata") or {}
    if connection.adapter == "creality_local":
        capabilities["camera"] = bool(
            metadata.get("video_available") or metadata.get("webrtc_support")
        )
        capabilities["materials"] = bool(
            metadata.get("cfs_connected") or snapshot.get("materials")
        )
    elif connection.adapter == "bambu_local":
        capabilities["camera"] = bool(metadata.get("camera_available"))
        capabilities["materials"] = bool(
            metadata.get("ams_connected") or snapshot.get("materials")
        )
    elif connection.adapter == "prusa":
        capabilities["camera"] = bool(metadata.get("camera_available"))
    elif connection.adapter == "flashforge":
        capabilities["camera"] = bool(metadata.get("camera_available"))
        capabilities["materials"] = bool(
            metadata.get("material_station_connected") or snapshot.get("materials")
        )
    elif connection.adapter == "anycubic":
        capabilities["camera"] = bool(metadata.get("camera_available"))
        capabilities["materials"] = bool(
            metadata.get("ace_connected") or snapshot.get("materials")
        )
    # Always report a versioned capability, even when hardware details are
    # unknown; never convert "unknown" into asserted multi-material support.
    capabilities["material_system"] = material_capability_report(
        connection, snapshot
    )
    connection.capabilities = capabilities
    connection.last_snapshot = snapshot
    connection.save(update_fields=[
        "status", "last_error", "last_checked_at", "last_seen_at",
        "capabilities", "last_snapshot", "updated_at",
    ])
    # Reconcile any explicitly submitted print against this adapter's own
    # freshly collected job telemetry. Polling is strictly read-only and
    # never reissues a printer command.
    from .printer_gcode_submission import reconcile_print_start_receipts
    reconcile_print_start_receipts(connection, snapshot)
    return snapshot
