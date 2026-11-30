"""Native Elegoo CANVAS directional flushing A/B qualification.

A process JSON difference does not prove changed purge toolpaths. Two native
runs on the identical model and palette must produce different deposited purge
amounts when directional flush requests differ. This is not physical flush
quality, colour purity, or a firmware verification.
"""
import math

from .material_gcode_audit import summarize_bambu_flush_signal
from .runner import WorkerError


def _purge_amount(evidence):
    return sum(evidence["tower_feature_positive_e_mm"].values()) + sum(
        evidence["stationary_positive_e_mm"].values())


def verify_native_flush_effect(control_gcode, changed_gcode):
    before = summarize_bambu_flush_signal(control_gcode)
    after = summarize_bambu_flush_signal(changed_gcode)
    if before["toolchanges"] < 1 or after["toolchanges"] < 1:
        raise WorkerError("Official Elegoo flushing A/B lacks native tool changes.")
    if (before["tower_feature_moves"] < 20 or after["tower_feature_moves"] < 20):
        raise WorkerError("Native Elegoo has insufficient labelled tower purge extrusion.")
    volume_before = _purge_amount(before)
    volume_after = _purge_amount(after)
    if (not math.isfinite(volume_before) or not math.isfinite(volume_after)
            or volume_before < 0.01 or volume_after < 0.01
            or abs(volume_before - volume_after) < 1.0):
        raise WorkerError(
            "Official Elegoo generated no measurable purge change from directional flushing.")
    return {
        "native_purge_extrusion_before_mm": round(volume_before, 3),
        "native_purge_extrusion_after_mm": round(volume_after, 3),
        "native_purge_delta_mm": round(volume_after - volume_before, 3),
        "control_tower_positive_e_moves": before["tower_feature_moves"],
        "modified_tower_positive_e_moves": after["tower_feature_moves"],
        "native_material_change_commands": [
            before["toolchanges"], after["toolchanges"]],
        "firmware_purge_verified": False,
    }
