"""Fail-closed Creality native CFS evidence gate for explicitly enabled presets.

Offline slicing validation only; nothing here approves printer transfer or
changes the printer, native presets, vendor macros or worker installation.
"""
import json
import math
import re


class CrealityCfsGateError(ValueError):
    """Safe fixed diagnostic reason; never echoes native printer scripts."""


def selected_creality_multicolor_capability(printer_profile):
    """Return true only for an explicit native machine-preset opt-in."""
    try:
        config = json.loads(printer_profile)
    except (TypeError, ValueError, UnicodeDecodeError) as exc:
        raise CrealityCfsGateError(
            "Selected Creality machine settings are invalid.") from exc
    if not isinstance(config, dict):
        raise CrealityCfsGateError("Selected Creality machine settings are invalid.")
    selected = config.get("multicolor_method")
    if selected is None:
        return False
    if type(selected) is bool:
        return selected
    if type(selected) is int and selected in (0, 1):
        return selected == 1
    if type(selected) is str and selected in ("0", "1"):
        return selected == "1"
    raise CrealityCfsGateError(
        "Selected Creality machine has an invalid multicolour capability.")


def audit_creality_multicolor_gcode(data):
    """Demand native balanced purge evidence with the enabled machine gate.

    Only called after a real approved offline worker slice for an explicitly
    opted-in machine preset. Tool selections alone are insufficient.
    """
    if not isinstance(data, bytes) or not 0 < len(data) <= 64 * 1024 * 1024:
        raise CrealityCfsGateError("Native Creality G-code is not bounded.")
    audit = creality_toolchange_macro_audit(data)
    if (not audit["flush_markers_balanced"]
            or not audit["flush_section_count_bounded"]
            or audit["unclassified_flush_g1_e_moves"]):
        raise CrealityCfsGateError(
            "Native Creality flush markers or extrusion sections are invalid.")
    if (not audit["completed_flush_sections"]
            or not audit["positive_extrusion_only_flush_moves"]
            or not audit["m8200_command_count"]
            or audit["tool_select_command_count"] < 2):
        raise CrealityCfsGateError(
            "Native Creality toolchange output has no verified multicolour purge.")
    if audit["extrusion_modes_observed_in_flush"] != ["relative"]:
        raise CrealityCfsGateError(
            "Native Creality flush extrusion must use an explicit relative mode.")
    return {
        "offline_native_purge_observed": True,
        "balanced_flush_sections": audit["completed_flush_sections"],
        "printer_submission_approved": False,
    }


def creality_toolchange_macro_audit(gcode):
    """Report only safe presence/counts of K2 change-script indicators.

    This is not a printer execution trace. Never expose native macro text
    or assume a tool selection alone executed the change-filament script.
    """
    if not isinstance(gcode, bytes) or not 0 < len(gcode) <= 64 * 1024 * 1024:
        raise ValueError("Invalid bounded native toolchange audit input.")
    counts = {
        "flush_start_comment_count": 0,
        "flush_end_comment_count": 0,
        "m8200_command_count": 0,
        "set_velocity_limit_command_count": 0,
        "tool_select_command_count": 0,
    }
    # The marker counts alone can appear plausible even when the generated
    # tool-change sequence has a missing, nested or orphaned flush boundary.
    # Audit sequencing as *offline evidence*, never printer approval.
    open_flush = False
    markers_well_formed = True
    completed_flush_sections = 0
    # Count only explicit positive extrusion-only G1 E moves inside native
    # FLUSH_START/FLUSH_END sections; firmware-side purge is unobservable.
    positive_flush_e_mm = 0.0
    positive_flush_e_moves = 0
    malformed_flush_e_moves = 0
    # Anonymous ordered flush phases, NOT physical filament transitions.
    # The vendor macro may emit several FLUSH sections per tool selection.
    section_lengths = []
    section_length = 0.0
    extrusion_mode = "unspecified"
    modes_seen_in_flush = set()
    resets_in_flush = 0
    for line in gcode.decode("utf-8", errors="replace").splitlines():
        if len(line) > 8192:
            continue
        stripped = line.strip()
        if re.fullmatch(r";\s*FLUSH_START\s*", stripped, re.I):
            counts["flush_start_comment_count"] += 1
            if open_flush:
                markers_well_formed = False
            open_flush = True
            section_length = 0.0
            if len(section_lengths) >= 256:
                markers_well_formed = False
        elif re.fullmatch(r";\s*FLUSH_END\s*", stripped, re.I):
            counts["flush_end_comment_count"] += 1
            if not open_flush:
                markers_well_formed = False
            else:
                completed_flush_sections += 1
                if len(section_lengths) < 256:
                    section_lengths.append(round(section_length, 3))
            open_flush = False
        if stripped.startswith(";"):
            continue
        command = stripped.split(";", 1)[0].strip()
        if re.fullmatch(r"M8[23](?:\s.*)?", command, re.I):
            # M82 means absolute E; M83 means relative E. Preserve the
            # observed mode as evidence, never convert positive E blindly.
            extrusion_mode = "absolute" if command.upper().startswith("M82") else "relative"
        if open_flush:
            modes_seen_in_flush.add(extrusion_mode)
            if re.match(r"^G92(?:\s|$)", command, re.I) and re.search(
                    r"(?:^|\s)E[-+]?\d", command, re.I):
                resets_in_flush += 1
            if re.match(r"^G0?1(?:\s|$)", command, re.I):
                # A G1 with XY or other axes is not an extrusion-only purge;
                # malformed E-only instructions are flagged rather than ignored.
                match = re.fullmatch(
                    r"G0?1\s+E([+-]?(?:\d+(?:\.\d*)?|\.\d+))"
                    r"(?:\s+F(?:\d+(?:\.\d*)?|\.\d+))?\s*",
                    command, re.I)
                if match:
                    value = float(match.group(1))
                    if math.isfinite(value) and value > 0:
                        positive_flush_e_mm += value
                        positive_flush_e_moves += 1
                        section_length += value
                elif re.search(r"(?:^|\s)E\S*", command, re.I):
                    malformed_flush_e_moves += 1
        if re.match(r"^M8200(?:\s|$)", stripped, re.I):
            counts["m8200_command_count"] += 1
        if re.match(r"^SET_VELOCITY_LIMIT(?:\s|$)", stripped, re.I):
            counts["set_velocity_limit_command_count"] += 1
        if re.match(r"^T\d+(?:\s|$)", stripped, re.I):
            counts["tool_select_command_count"] += 1
    return {
        "evidence_source": "generated_gcode_exact_marker_counts_not_printer_execution",
        **counts,
        "flush_markers_balanced": (markers_well_formed and not open_flush),
        "completed_flush_sections": completed_flush_sections,
        "positive_extrusion_only_flush_moves": positive_flush_e_moves,
        "positive_extrusion_only_flush_length_mm": round(positive_flush_e_mm, 3),
        "unclassified_flush_g1_e_moves": malformed_flush_e_moves,
        "anonymous_flush_section_lengths_mm": section_lengths,
        "flush_section_count_bounded": counts["flush_start_comment_count"] <= 256,
        "extrusion_modes_observed_in_flush": sorted(modes_seen_in_flush),
        "extruder_position_resets_in_flush": resets_in_flush,
        "positive_length_semantics": "gcode_e_field_sum_not_net_filament_motion",
        "limitations": (
            "Tool selections alone do not establish execution of the "
            "machine's change_filament_gcode. Marker absence only "
            "applies to recognised K2 commands and comments."
        ),
    }
