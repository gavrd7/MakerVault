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


def known_ace_family(printer_model, feeder_family):
    """Provide an advisory compatibility contract, never a physical slot map.

    Anycubic's published Kobra X FAQ excludes first-generation ACE Pro.
    This is intentionally a tiny explicit compatibility list, not a firmware
    protocol or permission to emit a specific tool-change command.
    """
    if not isinstance(printer_model, str) or not isinstance(feeder_family, str):
        raise AnycubicTopologyError("Select an explicit printer and feeder family.")
    normalized_printer = " ".join(printer_model.casefold().split())
    normalized_feeder = " ".join(feeder_family.casefold().split())
    if normalized_printer in ("kobra x", "anycubic kobra x"):
        if normalized_feeder in ("ace pro", "ace 1 pro", "ace first generation"):
            return {"compatible": False, "physical_mapping_verified": False,
                    "reason": "Anycubic excludes first-generation ACE Pro on Kobra X."}
        if normalized_feeder in ("ace 2 pro", "ace gen2"):
            return {"compatible": True, "physical_mapping_verified": False,
                    "reason": "Vendor-family compatibility only; slot mapping remains unverified."}
    return {"compatible": None, "physical_mapping_verified": False,
            "reason": "No verified printer-feeder compatibility record."}



def documented_kobra_x_material_capacity(ace_2_pro_units):
    """Vendor-documented capacity, NOT permission to slice or submit G-code.

    Kobra X's three integrated material channels coexist with up to four
    four-slot ACE 2 Pro units. Physical configuration, addressing, and native
    tool indices must still be verified independently; see the qualified
    offline palette for the currently accepted 2.0.0.7 subset.
    """
    if type(ace_2_pro_units) is not int or not 0 <= ace_2_pro_units <= 4:
        raise AnycubicTopologyError("Kobra X supports zero to four ACE 2 Pro units.")
    return {
        "printer_model": "Anycubic Kobra X",
        "integrated_material_channels": 3,
        "external_feeder_units": ace_2_pro_units,
        "external_channels_per_unit": 4,
        "documented_maximum_materials": 3 + 4 * ace_2_pro_units,
        "native_slicer_capacity_verified": False,
        "physical_slot_mapping_verified": False,
        "printer_submission_verified": False,
    }


def qualified_kobra_x_offline_palette(machine, version, *, material_count=None,
                                     reviewed_schema=False, reviewed_expansion=False,
                                     reviewed_full_expansion=False):
    """Kobra X offline palette, expanded only with exact active-binary review.

    A vendor preset identifies the machine geometry but cannot identify a
    physical ACE bay or prove firmware changeovers. Return the shared
    single-nozzle logical slicer routing type, never printer-submission
    permission, a discovered connection or a hardware slot map.
    """
    import re
    if (version != "2.0.0.7" and reviewed_schema is not True) or not isinstance(machine, dict):
        raise AnycubicTopologyError("Anycubic offline tools require the qualified native runtime.")
    name = machine.get("name")
    if (not isinstance(name, str) or not re.fullmatch(
            r"(?:Anycubic\s+)?Kobra\s+X(?:\s+0\.4\s+nozzle)?",
            " ".join(name.split()), re.I)):
        raise AnycubicTopologyError("Only the Kobra X native offline tool palette is qualified.")
    inspect_native_topology(machine)
    maximum = (16 if reviewed_full_expansion is True else 8) if reviewed_expansion is True else 4
    if material_count is not None and (
            type(material_count) is not int or not 2 <= material_count <= maximum):
        raise AnycubicTopologyError("Kobra X offline validation permits two to " +
                                    {4: "four", 8: "eight", 16: "sixteen"}[maximum] + " logical tools.")
    return {
        "topology": "single_nozzle_changer",
        "maximum_virtual_tools": maximum,
        "physical_slot_mapping_verified": False,
        "printer_submission_verified": False,
    }
