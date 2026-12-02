"""Anycubic Slicer Next material-topology inspection.

This module is intentionally independent of the worker's executable lifecycle.
Anycubic's Kobra X can select multiple filaments through one nozzle; ACE feeder
slots are not extruders.  Only an exact native preset and verified machine
protocol may establish a physical filament-to-feeder mapping.
"""
import json
import math

ENGINE = "anycubicslicernext"
UPSTREAM = "https://github.com/ANYCUBIC-3D/AnycubicSlicerNext"


class AnycubicTopologyError(ValueError):
    """Native machine settings are absent, ambiguous, or unsafe."""


def inspect_native_topology(machine_json):
    """Inspect native slicer nozzle topology without inferring ACE wiring.

    A vector of nozzle diameters describes native slicer extruder settings,
    *not* physical feeder slots.  Kobra X and ACE configurations must be
    resolved separately by a printer-specific protocol adapter.
    """
    try:
        machine = json.loads(machine_json) if isinstance(machine_json, (str, bytes)) else machine_json
    except (ValueError, TypeError, UnicodeDecodeError) as exc:
        raise AnycubicTopologyError("Invalid Anycubic machine profile JSON.") from exc
    if not isinstance(machine, dict):
        raise AnycubicTopologyError("Expected an Anycubic machine profile object.")
    values = machine.get("nozzle_diameter")
    if not isinstance(values, list) or not 1 <= len(values) <= 64:
        raise AnycubicTopologyError("Native nozzle diameter vector is missing.")
    diameters = []
    for value in values:
        if isinstance(value, bool):
            raise AnycubicTopologyError("Invalid native nozzle diameter.")
        try:
            diameter = float(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise AnycubicTopologyError("Invalid native nozzle diameter.") from exc
        if not math.isfinite(diameter) or not 0 < diameter <= 5:
            raise AnycubicTopologyError("Invalid native nozzle diameter.")
        diameters.append(diameter)
    mmu = machine.get("single_extruder_multi_material")
    if mmu not in (None, "0", "1", 0, 1, False, True):
        raise AnycubicTopologyError("Unknown native single-nozzle multi-material flag.")
    single_nozzle_changer = mmu in ("1", 1, True)
    return {
        "native_extruder_settings": len(diameters),
        "nozzle_diameters_mm": diameters,
        "slicer_topology": ("single_nozzle_material_changer" if single_nozzle_changer
                            else "multi_extruder_settings" if len(diameters) > 1
                            else "single_nozzle"),
        "physical_nozzle_count_verified": False,
        "ace_feeder_slots": None,
        "physical_material_mapping_verified": False,
        "printer_submission_verified": False,
    }


def validate_virtual_materials(materials, *, maximum=64):
    """Preserve exact virtual tool indices; never treat these as ACE slot IDs."""
    if not isinstance(materials, list) or not 1 <= len(materials) <= maximum:
        raise AnycubicTopologyError("Invalid native material palette.")
    for index, material in enumerate(materials):
        if not isinstance(material, dict) or not isinstance(material.get("filament_id"), str):
            raise AnycubicTopologyError("Invalid material at virtual index %d." % index)
        if not material["filament_id"].strip():
            raise AnycubicTopologyError("Empty virtual filament ID.")
    return [{"virtual_tool": i, "filament_id": m["filament_id"]} for i, m in enumerate(materials)]
