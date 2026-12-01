"""Verify user-requested CANVAS flushing against native M6211 purge lengths.

Official Elegoo 1.5.3.5 encodes the printer-side filament purge as
M6211 T<logical_tool> L<length_mm>. A changed tower E count is NOT
evidence of no purge change: firmware controls the corresponding unload/
purge. This audits the generated firmware request only, never the result
on physical printer hardware.
"""
import io
import json
import math
import re

from .slicer_flush_settings import validate_flush_settings
from .slicer_material_routing import MaterialRoutingError

_CHANGE = re.compile(
    rb"^\s*M6211\s+T(?P<tool>\d{1,2})\s+L(?P<length>\d+(?:\.\d+)?)(?=\s|$)",
    re.I,
)


def audit_elegoo_native_flush_commands(
        output, process_bytes, settings, *, tool_bindings):
    approved = validate_flush_settings(settings)
    if approved is None or not approved["transitions"]:
        return {"native_flush_request_verified": False,
                "reason": "No explicit directional transition overrides"}
    if not isinstance(output, bytes) or not 0 < len(output) <= 90 * 1024 * 1024:
        raise MaterialRoutingError("Invalid bounded native Elegoo G-code.")
    if (not isinstance(tool_bindings, dict) or not 2 <= len(tool_bindings) <= 16
            or set(tool_bindings.values()) != set(range(len(tool_bindings)))
            or any(not isinstance(slot, str) or not slot or
                   type(tool) is not int for slot, tool in tool_bindings.items())):
        raise MaterialRoutingError("Invalid Elegoo slot-to-tool flushing ownership.")
    try:
        process = json.loads(process_bytes)
        diameters = process["filament_diameter"]
        multiplier = process.get("flush_multiplier", ["1"])
        if not isinstance(diameters, list) or len(diameters) != len(tool_bindings):
            raise ValueError("Native diameter vector length mismatch.")
        if not isinstance(multiplier, list) or len(multiplier) != 1:
            raise ValueError("Elegoo CANVAS requires one nozzle flush multiplier.")
        multiplier = float(multiplier[0])
        diameters = [float(item) for item in diameters]
        if not (.1 <= multiplier <= 3 and math.isfinite(multiplier)
                and all(math.isfinite(d) and .5 <= d <= 3 for d in diameters)):
            raise ValueError("Invalid native nozzle/filament dimensions.")
    except (ValueError, TypeError, KeyError, UnicodeError) as exc:
        raise MaterialRoutingError("Invalid native Elegoo flush material vectors.") from exc
    lengths = {tool: [] for tool in range(len(tool_bindings))}
    observed = 0
    for raw_line in io.BytesIO(output):
        if len(raw_line) > 16384:
            raise MaterialRoutingError("Elegoo G-code command exceeds bounded line size.")
        command = raw_line.split(b";", 1)[0]
        hit = _CHANGE.match(command)
        if not hit:
            continue
        tool = int(hit.group("tool"))
        amount = float(hit.group("length"))
        if (tool not in lengths or not math.isfinite(amount)
                or not 0 <= amount <= 1_000_000):
            raise MaterialRoutingError("Invalid Elegoo M6211 material change command.")
        if amount:
            lengths[tool].append(amount)
            observed += 1
            if observed > 250_000:
                raise MaterialRoutingError("Elegoo G-code exceeds purge command budget.")
    evidence = []
    for transition in approved["transitions"]:
        source, dest = transition["from_slot_id"], transition["to_slot_id"]
        if source not in tool_bindings or dest not in tool_bindings:
            raise MaterialRoutingError("Unowned Elegoo flushing transition.")
        to_tool = tool_bindings[dest]
        mm3 = transition["volume_mm3"]
        if mm3 <= 0:
            # Zero is a valid explicit user choice, but firmware may apply
            # a compulsory minimum purge. Do not certify zero on a live unit.
            evidence.append({"to_tool": to_tool, "requested_mm3": 0,
                             "observed": False, "reason": "Firmware minimum unverified"})
            continue
        cross_section = math.pi * (diameters[to_tool] / 2) ** 2
        wanted_length = mm3 * multiplier / cross_section
        matches = [length for length in lengths[to_tool]
                   if abs(length - wanted_length) <= max(.5, wanted_length * .04)]
        # Some configured transitions are never visited by the sliced print.
        # If this target tool was used, however, a missing matching M6211 L
        # would silently ignore the requested native flush override.
        if lengths[to_tool] and not matches:
            raise MaterialRoutingError(
                "Elegoo native M6211 purge length does not match the selected directional flush volume.")
        evidence.append({"to_tool": to_tool, "requested_mm3": mm3,
                         "expected_L_mm": round(wanted_length, 3),
                         "observed": bool(matches)})
    if not any(row.get("observed") for row in evidence):
        raise MaterialRoutingError(
            "Elegoo native G-code did not demonstrate any requested directional purge length.")
    return {"native_flush_request_verified": True,
            "observed_transitions": evidence,
            "printer_hardware_verified": False}
