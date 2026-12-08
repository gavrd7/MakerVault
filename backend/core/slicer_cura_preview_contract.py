"""Small shared wire contract for Cura's staging-only STL preview."""
import re

MAX_MODEL_BYTES = 8 * 1024 * 1024
MAX_GCODE_BYTES = 4 * 1024 * 1024
MAX_PLATE_MODELS = 12
MAX_REQUEST_BYTES = 4 * ((MAX_MODEL_BYTES + 2) // 3) + 4096
MAX_RESPONSE_BYTES = 4 * ((MAX_GCODE_BYTES + 2) // 3) + 4096
PREVIEW_PATH = "/v1/cura-preview"
PREVIEW_SCOPE = "cura-preview-v1"
PLACED_SCOPE = "cura-placed-preview-v1"
PREVIEW_OPT_IN = "MAKERVAULT_CURA_PREVIEW_SLICING"
SHA256 = re.compile(r"[0-9a-f]{64}")
_VERSION = re.compile(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}")
_MACHINE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,119}")
_QUALITY = re.compile(r"quality/(?:[A-Za-z0-9_.-]+/){0,3}[A-Za-z0-9_.-]+\.inst\.cfg")
_MATERIAL = re.compile(r"materials/(?:[A-Za-z0-9_.-]+/){0,2}[A-Za-z0-9_.-]+\.xml\.fdm_material")


def preview_machine(version, machine):
    if (not isinstance(version, str) or not _VERSION.fullmatch(version)
            or not isinstance(machine, str) or not _MACHINE.fullmatch(machine)):
        raise ValueError("Invalid Cura preview printer selection.")
    return {"version": version, "machine": machine}


def preview_selection(version, machine, quality, material):
    identity = preview_machine(version, machine)
    if any(not isinstance(value, str) or len(value) > 240 or not expression.fullmatch(value)
           for value, expression in ((quality, _QUALITY), (material, _MATERIAL))):
        raise ValueError("Invalid Cura preview profile selection.")
    if any(part in (".", "..") for path in (quality, material) for part in path.split("/")):
        raise ValueError("Invalid Cura preview profile selector path.")
    return {**identity, "quality": quality, "material": material}
