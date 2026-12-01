"""Bounded official Elegoo carriage-to-nozzle translation for modifier G-code."""
import json
import math
import re
from .runner import WorkerError

_POINT = re.compile(r"([-+]?(?:\d+(?:\.\d*)?|\.\d+))x([-+]?(?:\d+(?:\.\d*)?|\.\d+))")


def nozzle_to_modifier_translation(printer_profile):
    """Modifier audit subtracts translation; seam audit adds nozzle offset."""
    try:
        if not isinstance(printer_profile, bytes) or len(printer_profile) > 1048576:
            raise ValueError
        machine = json.loads(printer_profile)
        offsets = machine["extruder_offset"]
        native = offsets[0] if isinstance(offsets, list) else offsets
        found = _POINT.fullmatch(native)
        if not found:
            raise ValueError
        values = tuple(float(v) for v in found.groups())
        if any(not math.isfinite(v) or abs(v) > 25 for v in values):
            raise ValueError
        return tuple(-v for v in values)
    except (ValueError, TypeError, KeyError, IndexError, AttributeError):
        raise WorkerError("Invalid Elegoo modifier nozzle offset.") from None
