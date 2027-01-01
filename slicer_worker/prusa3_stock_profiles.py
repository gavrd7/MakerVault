"""Prusa 3 named stock preset command contract, isolated from the 2.x INI path.

This is a candidate adapter, not engine admission. The caller must provide an
already verified, version-isolated native runtime and an empty private job
directory. No user JSON, arbitrary CLI switches or post-processing scripts
are accepted: the official runtime itself generates the complete JSON.
"""
from dataclasses import dataclass
import json
import math
from pathlib import Path

MAX_JSON_BYTES = 20 * 1024 * 1024
MAX_NAME = 299


class Prusa3ProfileError(ValueError):
    pass


def _name(value):
    if (not isinstance(value, str) or not 1 <= len(value) <= MAX_NAME
            or value.startswith("-") or "," in value
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in value)):
        raise Prusa3ProfileError("Invalid Prusa 3 stock preset name.")
    return value


def _choices(values):
    if not isinstance(values, list):
        raise Prusa3ProfileError("Malformed native profile catalogue.")
    return tuple(_name(value) for value in values)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise Prusa3ProfileError("Duplicate native JSON key.")
        result[key] = value
    return result


def _bad_constant(value):
    raise Prusa3ProfileError("Nonfinite native JSON number.")


def read_native_json(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise Prusa3ProfileError("Native JSON file missing.")
    with path.open("rb") as fh:
        raw = fh.read(MAX_JSON_BYTES + 1)
    if not raw or len(raw) > MAX_JSON_BYTES:
        raise Prusa3ProfileError("Native JSON exceeds limits.")
    try:
        return json.loads(raw, object_pairs_hook=_unique_object, parse_constant=_bad_constant)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise Prusa3ProfileError("Malformed native JSON.") from exc


@dataclass(frozen=True)
class StockSelection:
    printer: str
    process: str
    tool: str
    material: str


def stock_selection(model_document, option_document, selection):
    """Accept exact compatible stock names from native CLI queries only."""
    if not isinstance(selection, StockSelection):
        raise Prusa3ProfileError("Stock preset selection required.")
    printer, process, tool, material = map(_name, (
        selection.printer, selection.process, selection.tool, selection.material))
    try:
        printers = [p["name"] for model in model_document["printer_models"]
                    if model["technology"] == "FFF"
                    for variant in model["variants"]
                    for p in variant["printer_profiles"]
                    if type(p["extruders_cnt"]) is int and p["extruders_cnt"] == 1]
        matching = [p for p in option_document["print_profiles"] if p["name"] == process]
        if printer not in printers or len(matching) != 1:
            raise Prusa3ProfileError("Unknown or ambiguous stock printer/process.")
        if (tool not in _choices(matching[0]["tool_print_profiles"])
                or material not in _choices(matching[0]["filament_profiles"])):
            raise Prusa3ProfileError("Incompatible stock tool/material.")
    except (KeyError, TypeError) as exc:
        raise Prusa3ProfileError("Malformed native profile catalogue.") from exc
    return selection


def controlled_cli_options(*, layer_height=None, perimeters=None, fill_density=None):
    """Allow only typed, bounded native slicer controls; no string arguments."""
    result = []
    for value, flag, low, high, integral in (
        (layer_height, "--layer-height", 0.05, 1.0, False),
        (perimeters, "--perimeters", 1, 15, True),
        (fill_density, "--fill-density", 0, 100, False),
    ):
        if value is None:
            continue
        if (type(value) not in ((int,) if integral else (int, float))
                or not math.isfinite(value) or not low <= value <= high):
            raise Prusa3ProfileError("Unsupported Prusa 3 control value.")
        result.extend((flag, str(value) + ("%" if flag == "--fill-density" else "")))
    return tuple(result)


def make_stock_json(run, data, incoming, saved, models, options, selection, **controls):
    """Generate canonical JSON via exact stock profiles, then check its shape."""
    selection = stock_selection(models, options, selection)
    if Path(saved).exists() or Path(saved).is_symlink():
        raise Prusa3ProfileError("Native JSON destination already exists.")
    run("--datadir", data, "--printer-profile", selection.printer,
        "--print-profile", selection.process, "--tool-print-profile", selection.tool,
        "--material-profile", selection.material, *controlled_cli_options(**controls),
        "--no-binary-gcode", "--save", saved, incoming)
    document = read_native_json(saved)
    if (not isinstance(document, dict) or set(document) != {"configuration", "preset"}
            or not isinstance(document["configuration"], dict)
            or not isinstance(document["preset"], dict)):
        raise Prusa3ProfileError("Unexpected Prusa 3 native JSON format.")
    try:
        config = document["configuration"]
        if config["printer_settings"]["binary_gcode"] is not False:
            raise Prusa3ProfileError("Native JSON did not disable binary G-code.")
        print_settings = config["print_settings"]
        for key in ("layer_height", "perimeters"):
            if key in controls and controls[key] is not None and print_settings[key] != controls[key]:
                raise Prusa3ProfileError("Native JSON did not retain requested control.")
        if controls.get("fill_density") is not None:
            density = print_settings["fill_density"]
            if density != {"value": controls["fill_density"], "is_percent": True}:
                raise Prusa3ProfileError("Native JSON did not retain requested fill density.")
    except (TypeError, KeyError) as exc:
        raise Prusa3ProfileError("Incomplete Prusa 3 native JSON.") from exc
    return document
