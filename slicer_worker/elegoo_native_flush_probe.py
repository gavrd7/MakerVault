"""Native Elegoo CANVAS directional flushing A/B qualification.

Compare real deposited purge AND emitted vendor material-change commands.
The official CC2 firmware may perform a purge outside of the G-code's
positive-E tower paths; unchanged tower extrusion is not proof that a
native flush-volume setting is ignored by the firmware.
"""
import io
import math
import re

from .material_gcode_audit import summarize_bambu_flush_signal
from .runner import WorkerError

_MATERIAL_CHANGE = re.compile(
    rb"^\s*(M6211|M6210|M6200|M6201)\b([^;\r\n]{0,160})",
    re.I)


def _purge_amount(evidence):
    return sum(evidence["tower_feature_positive_e_mm"].values()) + sum(
        evidence["stationary_positive_e_mm"].values())


def _vendor_material_commands(raw):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= 90 * 1024 * 1024:
        raise WorkerError("Invalid native Elegoo flushing G-code.")
    sample = []
    total = 0
    for line in io.BytesIO(raw):
        if len(line) > 16384:
            raise WorkerError("Native material-change command exceeds line budget.")
        m = _MATERIAL_CHANGE.match(line)
        if m:
            total += 1
            if total > 250000:
                raise WorkerError("Native material-change command count exceeds budget.")
            if len(sample) < 8:
                sample.append((m.group(1).upper() + m.group(2)).strip().decode("ascii", errors="replace"))
    return total, sample


_L_COMMAND = re.compile(
    rb"^\s*M6211\s+T(?P<tool>\d{1,2})\s+L(?P<length>[0-9]{1,6}(?:\.[0-9]{1,6})?)(?=\s|$)",
    re.I)


def _vendor_purge_lengths(raw):
    """Extract emitted positive firmware purge lengths, grouped by native tool.

    Exclude M6211 machine-setup commands and L0 (tool selection without
    purge). Never parse arbitrary comments or untrusted negative/NaN input.
    """
    by_tool = {}
    for line in io.BytesIO(raw):
        if len(line) > 16384:
            raise WorkerError("Elegoo vendor purge command exceeds line budget.")
        command = line.split(b";", 1)[0].strip()
        match = _L_COMMAND.match(command)
        if not match:
            continue
        tool = int(match.group("tool"))
        value = float(match.group("length"))
        if not 0 <= tool <= 15 or not math.isfinite(value) or not 0 <= value <= 1e6:
            raise WorkerError("Invalid Elegoo vendor purge length.")
        if value > 0:
            by_tool.setdefault(tool, []).append(value)
            if sum(map(len, by_tool.values())) > 250000:
                raise WorkerError("Elegoo vendor purge length count exceeds budget.")
    return {tool: {
        "count": len(values),
        "total_length_mm": round(sum(values), 4),
        "mean_length_mm": round(sum(values) / len(values), 4),
    } for tool, values in sorted(by_tool.items())}


def verify_native_flush_effect(control_gcode, changed_gcode, *, research_diagnostics=False):
    if type(research_diagnostics) is not bool:
        raise WorkerError("Invalid native flushing research mode.")
    before = summarize_bambu_flush_signal(control_gcode)
    after = summarize_bambu_flush_signal(changed_gcode)
    if before["toolchanges"] < 1 or after["toolchanges"] < 1:
        raise WorkerError("Official Elegoo flushing A/B lacks native tool changes.")
    if (before["tower_feature_moves"] < 20 or after["tower_feature_moves"] < 20):
        raise WorkerError("Native Elegoo has insufficient labelled tower purge extrusion.")
    volume_before = _purge_amount(before)
    volume_after = _purge_amount(after)
    if (not math.isfinite(volume_before) or not math.isfinite(volume_after)
            or volume_before < 0.01 or volume_after < 0.01):
        raise WorkerError("Native Elegoo lacks enough bounded purge-extrusion evidence.")
    commands_before, sample_before = _vendor_material_commands(control_gcode)
    commands_after, sample_after = _vendor_material_commands(changed_gcode)
    effective = abs(volume_before - volume_after) >= 1.0
    vendor_before = _vendor_purge_lengths(control_gcode)
    vendor_after = _vendor_purge_lengths(changed_gcode)
    same_tools = (bool(vendor_before) and vendor_before.keys() == vendor_after.keys()
                  and all(vendor_before[tool]["count"] == vendor_after[tool]["count"]
                          for tool in vendor_before))
    vendor_changed = same_tools and any(
        abs(vendor_before[tool]["total_length_mm"] -
            vendor_after[tool]["total_length_mm"]) >= 1.0
        for tool in vendor_before)
    report = {
        "native_purge_extrusion_before_mm": round(volume_before, 3),
        "native_purge_extrusion_after_mm": round(volume_after, 3),
        "native_purge_delta_mm": round(volume_after - volume_before, 3),
        "purge_extrusion_changed": effective,
        "vendor_purge_length_changed": bool(vendor_changed),
        "vendor_purge_before_by_tool": vendor_before,
        "vendor_purge_after_by_tool": vendor_after,
        "native_purge_control_verified": bool(effective or vendor_changed),
        "control_tower_positive_e_moves": before["tower_feature_moves"],
        "modified_tower_positive_e_moves": after["tower_feature_moves"],
        "native_material_change_commands": [before["toolchanges"], after["toolchanges"]],
        "native_vendor_command_counts": [commands_before, commands_after],
        "native_vendor_command_examples": [sample_before, sample_after],
        "native_vendor_command_examples_changed": sample_before != sample_after,
        "firmware_purge_verified": False,
    }
    if not (effective or vendor_changed) and not research_diagnostics:
        raise WorkerError(
            "Elegoo native CANVAS produced no measurable tower-extrusion or "
            "vendor M6211 purge-length change under the requested settings.")
    return report
