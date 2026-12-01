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
    report = {
        "native_purge_extrusion_before_mm": round(volume_before, 3),
        "native_purge_extrusion_after_mm": round(volume_after, 3),
        "native_purge_delta_mm": round(volume_after - volume_before, 3),
        "purge_extrusion_changed": effective,
        "control_tower_positive_e_moves": before["tower_feature_moves"],
        "modified_tower_positive_e_moves": after["tower_feature_moves"],
        "native_material_change_commands": [before["toolchanges"], after["toolchanges"]],
        "native_vendor_command_counts": [commands_before, commands_after],
        "native_vendor_command_examples": [sample_before, sample_after],
        "native_vendor_command_examples_changed": sample_before != sample_after,
        "firmware_purge_verified": False,
    }
    if not effective and not research_diagnostics:
        raise WorkerError(
            "Elegoo native CANVAS purge extrusion is unchanged; CC2 may rely on "
            "firmware-side material change rather than generated E moves.")
    return report
