"""Compare real native CANVAS purge-tower positions in two G-code outputs.

A requested position in JSON is never proof that the official binary moved
a tower. An A/B test must find positive extrusion in the tower feature and
measure its actual XY movement. Hardware clearance is not asserted here.
"""
import math

from .material_gcode_audit import summarize_bambu_flush_signal
from .runner import WorkerError


def verify_native_tower_translation(control_gcode, moved_gcode, *, delta_x, delta_y=0):
    if (type(delta_x) not in (float, int) or type(delta_y) not in (float, int)
            or any(not math.isfinite(float(value)) or abs(value) > 500
                   for value in (delta_x, delta_y))
            or abs(delta_x) + abs(delta_y) < 5):
        raise WorkerError("Invalid Elegoo native tower A/B displacement.")
    before = summarize_bambu_flush_signal(control_gcode)
    after = summarize_bambu_flush_signal(moved_gcode)
    for evidence in (before, after):
        if (evidence["tower_feature_moves"] < 20
                or evidence["tower_position_moves"] < 20
                or not isinstance(evidence["tower_deposition_bbox_mm"], dict)):
            raise WorkerError(
                "Official Elegoo native G-code has insufficient tower extrusion evidence.")
    bounds_before = before["tower_deposition_bbox_mm"]
    bounds_after = after["tower_deposition_bbox_mm"]
    observed = {}
    for axis, requested in (("x", delta_x), ("y", delta_y)):
        lower = bounds_after["min_" + axis] - bounds_before["min_" + axis]
        upper = bounds_after["max_" + axis] - bounds_before["max_" + axis]
        if abs(lower - requested) > 3 or abs(upper - requested) > 3:
            raise WorkerError(
                "The official Elegoo binary did not honour the requested purge-tower position.")
        observed[axis] = round((lower + upper) / 2, 3)
    if before["toolchanges"] < 1 or after["toolchanges"] < 1:
        raise WorkerError("Native Elegoo purge-tower test did not change tools.")
    return {
        "requested_tower_delta_mm": [delta_x, delta_y],
        "observed_tower_delta_mm": [observed["x"], observed["y"]],
        "control_tower_bbox_mm": bounds_before,
        "moved_tower_bbox_mm": bounds_after,
        "native_tower_positive_e_moves": [
            before["tower_feature_moves"], after["tower_feature_moves"]],
        "printer_hardware_verified": False,
    }
