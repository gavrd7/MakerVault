"""Job-local native Elegoo CANVAS preset mapping; no changes to stored presets."""
import json
import math
import re

from .slicer_profiles import SlicerProfileError

_HEX = re.compile(r"#[0-9a-fA-F]{6}\Z")


def _document(raw):
    try:
        doc = json.loads(raw)
    except (ValueError, TypeError, UnicodeDecodeError) as exc:
        raise SlicerProfileError("Invalid Elegoo native preset.") from exc
    if not isinstance(doc, dict):
        raise SlicerProfileError("Invalid Elegoo native preset object.")
    return doc


def _one(value, key):
    if isinstance(value, list):
        if len(value) != 1:
            raise SlicerProfileError("Invalid single-nozzle Elegoo " + key + ".")
        value = value[0]
    return value


def native_canvas_topology(printer):
    machine = _document(printer)
    nozzle = _one(machine.get("nozzle_diameter"), "nozzle diameter")
    try:
        valid = not isinstance(nozzle, bool) and math.isfinite(float(nozzle)) and 0 < float(nozzle) <= 5
    except (TypeError, ValueError, OverflowError):
        valid = False
    if not valid or str(machine.get("support_mms")) != "1":
        raise SlicerProfileError("The selected native Elegoo machine does not declare single-nozzle MMS.")
    return "single_nozzle_changer"


def prepare_canvas_process(printer, process, filaments, colours):
    """Seed native logical vectors before CLI merges selected filament presets.

    Official 1.5.3.5 CC2 CLI crashed with a bare multi-tool project; adding
    self indices, variants, diameters and colours yielded 3116 actual moving
    positive-E paths per tool and retained the native M6211 change macro.
    No nozzle geometry, firmware macro or stored material setting is changed.
    """
    native_canvas_topology(printer)
    machine = _document(printer)
    mapped = _document(process)
    if not isinstance(filaments, (tuple, list)) or not 2 <= len(filaments) <= 16:
        raise SlicerProfileError("Invalid Elegoo logical material palette.")
    # CC2 CANVAS has four physical feeder lanes. The Orca-family schema can
    # express more logical tools, but that cannot authorize a fifth CC2 lane.
    # Do not infer a limit for other, future Elegoo machine families.
    if machine.get("name") == "Elegoo Centauri Carbon 2 0.4 nozzle" and len(filaments) > 4:
        raise SlicerProfileError("Centauri Carbon 2 CANVAS supports up to four filament lanes.")
    if not isinstance(colours, (tuple, list)) or len(colours) != len(filaments):
        raise SlicerProfileError("Incomplete Elegoo logical colour palette.")
    diameters, variants, swatches = [], [], []
    for raw, colour in zip(filaments, colours):
        material = _document(raw)
        allowed = material.get("compatible_printers") or []
        if not isinstance(allowed, list) or (allowed and machine.get("name") not in allowed):
            raise SlicerProfileError("Elegoo filament is incompatible with the selected native printer.")
        diameter = _one(material.get("filament_diameter"), "filament diameter")
        try:
            valid = not isinstance(diameter, bool) and math.isfinite(float(diameter)) and 1 <= float(diameter) <= 3.5
        except (TypeError, ValueError, OverflowError):
            valid = False
        if not valid:
            raise SlicerProfileError("Invalid native Elegoo filament diameter.")
        variant = _one(material.get("filament_extruder_variant", ["Direct Drive Standard"]), "filament variant")
        if not isinstance(variant, str) or not re.fullmatch(r"[A-Za-z0-9 -]{1,64}", variant):
            raise SlicerProfileError("Invalid Elegoo native filament extruder variant.")
        if colour is None:
            native_colour = material.get("default_filament_colour", material.get("filament_colour"))
            colour = _one(native_colour, "filament colour") if native_colour is not None else None
        if not isinstance(colour, str) or not _HEX.fullmatch(colour):
            raise SlicerProfileError("Invalid native Elegoo filament colour.")
        diameters.append(str(diameter))
        variants.append(variant)
        swatches.append(colour.upper())
    mapped.update({
        "filament_self_index": [str(i + 1) for i in range(len(filaments))],
        "filament_extruder_variant": variants,
        "filament_diameter": diameters,
        "filament_colour": swatches,
    })
    result = json.dumps(mapped, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(result) > 1024 * 1024:
        raise SlicerProfileError("Elegoo native process exceeds the profile budget.")
    return result
