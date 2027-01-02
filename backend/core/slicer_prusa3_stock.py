"""Version-bound inert Prusa 3 stock preset references, never native JSON scripts.

The app stores exact named stock references rather than editable native config.
Each selection must be revalidated against the installed worker catalogue.
"""
import base64
import hashlib
import json
import math

VERSION = "3.0.0-beta1"
ENGINE = "prusaslicer"
VENDOR = "PrusaResearch"
BINARY_SHA256 = "c5fbf870c5f3d2af5d395681ad0344eacc2b366b521a646474852104e460205e"
SOURCE = "Prusa3-stock@" + BINARY_SHA256


def _name(value):
    if (not isinstance(value, str) or not 1 <= len(value) <= 200
            or value.startswith("-") or "," in value
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in value)):
        raise ValueError("Invalid Prusa 3 stock preset name.")
    return value


def descriptor(kind, name, printer, tool=None):
    if kind not in {"printer", "process", "filament"}:
        raise ValueError("Invalid Prusa 3 stock preset kind.")
    name, printer = _name(name), _name(printer)
    if kind == "printer" and name != printer:
        raise ValueError("Prusa 3 printer reference does not match.")
    if kind == "process":
        tool = _name(tool)
    elif tool is not None:
        raise ValueError("Unexpected Prusa 3 stock tool.")
    return {"format": "makervault-prusa3-stock-v1", "version": VERSION,
            "binary_sha256": BINARY_SHA256, "kind": kind, "name": name,
            "printer": printer, "tool": tool}


def encode_descriptor(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def decode_descriptor(raw):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= 4096:
        raise ValueError("Invalid Prusa 3 stock reference.")
    value = json.loads(raw)
    if (not isinstance(value, dict)
            or set(value) != {"format", "version", "binary_sha256", "kind", "name", "printer", "tool"}
            or descriptor(value.get("kind"), value.get("name"), value.get("printer"), value.get("tool")) != value
            or encode_descriptor(value) != raw):
        raise ValueError("Invalid Prusa 3 stock reference.")
    return value


def reference_token(value):
    return "stock:" + base64.urlsafe_b64encode(encode_descriptor(value)).decode("ascii")


def parse_reference(token):
    if not isinstance(token, str) or len(token) > 4096 or not token.startswith("stock:"):
        raise ValueError("Invalid Prusa 3 stock profile selection.")
    try:
        raw = base64.b64decode(token[6:], altchars=b"-_", validate=True)
        value = decode_descriptor(raw)
        if reference_token(value) != token:
            raise ValueError
        return value
    except (ValueError, UnicodeError):
        raise ValueError("Invalid Prusa 3 stock profile selection.") from None


def source_scope(value):
    return SOURCE + "/" + hashlib.sha256(value["printer"].encode()).hexdigest()


def stock_choices(catalogue, kind, printer=None):
    """Derive selectable named references from the exact native catalogue."""
    if catalogue.get("version") != VERSION:
        raise ValueError("Prusa 3 catalogue version mismatch.")
    names = catalogue["printers"]
    if kind == "printer":
        return [descriptor(kind, name, name) for name in names if len(name) <= 200 and (not printer or name == printer)]
    if kind not in {"process", "filament"} or printer not in names or catalogue.get("printer") != printer:
        raise ValueError("Choose an exact stock Prusa 3 printer before its process or filament.")
    rows = catalogue["processes"]
    result = []
    for row in rows:
        tools = row["tools"]
        tool = "no tool" if "no tool" in tools else tools[0] if len(tools) == 1 else None
        if not tool:
            continue  # ambiguous tool settings are not silently chosen
        if kind == "process" and len(row["name"]) <= 200 and len(tool) <= 200:
            result.append(descriptor(kind, row["name"], printer, tool))
        elif kind == "filament":
            result.extend(descriptor(kind, name, printer) for name in row["materials"] if len(name) <= 200)
    return list({reference_token(value): value for value in result}.values())


def stock_job_request(printer, filament, process, overrides):
    """Map the existing MakerVault controls to the tested stock JSON route."""
    if (printer["kind"], filament["kind"], process["kind"]) != ("printer", "filament", "process"):
        raise ValueError("Invalid stock profile combination.")
    if not printer["printer"] == filament["printer"] == process["printer"]:
        raise ValueError("Prusa 3 stock profiles must match the same printer.")
    mapping = {"layer_height": ("layer_height", 0.05, 1.0, False),
               "wall_loops": ("perimeters", 1, 12, True),
               "sparse_infill_density": ("fill_density", 0, 100, False)}
    if not isinstance(overrides, dict) or set(overrides) - set(mapping):
        raise ValueError("This Prusa 3 beta supports only layer height, wall loops and infill density changes.")
    controls = {}
    for key, value in overrides.items():
        native, low, high, integral = mapping[key]
        if (type(value) not in ((int,) if integral else (int,float))
                or not math.isfinite(value) or not low <= value <= high):
            raise ValueError("Invalid Prusa 3 stock process control.")
        controls[native] = value
    return {"version": VERSION, "printer": printer["name"], "process": process["name"],
            "tool": process["tool"], "material": filament["name"], "controls": controls}
