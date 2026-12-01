"""Native Elegoo G-code toolhead XY offset for audited seam locations.

Official v1.5.3.5 CC2 machine JSON declares extruder_offset=["0x1.5"].
Its CLI emits tool coordinates offset from the printed model by (-0,-1.5)
while SeamPlacer operates on nozzle/model coordinates. Only the trusted,
already resolved machine preset may provide this offset: never derive one
from failed seam output or tune a tolerance to make a failure disappear.
"""
import json
import math
import re

from .slicer_material_gcode_audit import MaterialGcodeAuditError

_OFFSET = re.compile(r"([-+]?(?:\d+(?:\.\d*)?|\.\d+))x([-+]?(?:\d+(?:\.\d*)?|\.\d+))")


def elegoo_seam_tool_offset(printer_profile, *, tool=0):
    """Return XY nozzle offset to *add to G-code XY* before locality audit."""
    if isinstance(printer_profile, (bytes, bytearray)):
        if len(printer_profile) > 1024 * 1024:
            raise MaterialGcodeAuditError("Oversized native Elegoo printer profile.")
        try:
            printer_profile = json.loads(printer_profile.decode("utf-8"))
        except (UnicodeError, ValueError):
            raise MaterialGcodeAuditError("Invalid native Elegoo printer JSON.") from None
    if (not isinstance(printer_profile, dict) or type(tool) is not int
            or tool < 0 or tool > 15):
        raise MaterialGcodeAuditError("Invalid native Elegoo extruder offset request.")
    offsets = printer_profile.get("extruder_offset")
    # Official third-party presets (e.g. Creality K1) may use a scalar
    # point string for a single nozzle instead of a one-element vector.
    if isinstance(offsets, str):
        offsets = [offsets]
    if (not isinstance(offsets, list) or tool >= len(offsets)
            or len(offsets) > 16 or not isinstance(offsets[tool], str)):
        raise MaterialGcodeAuditError("Unresolved native Elegoo nozzle offset.")
    match = _OFFSET.fullmatch(offsets[tool])
    if not match:
        raise MaterialGcodeAuditError("Malformed native Elegoo nozzle offset.")
    result = tuple(float(value) for value in match.groups())
    if any(not math.isfinite(value) or abs(value) > 25.0 for value in result):
        raise MaterialGcodeAuditError("Unsafe native Elegoo nozzle offset.")
    return result
