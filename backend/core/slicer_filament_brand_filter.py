"""Shared *search* filter for upstream generic filament presets.

"Generic" is a user-facing filter, not a fabricated native manufacturer,
catalogue path or import provenance. Preserve the original source vendor
for every resulting profile.
"""
import re

GENERIC_FILAMENT_BRAND = "Generic"
_GENERIC_NAME = re.compile(r"(?<![a-z0-9])generic(?![a-z0-9])", re.IGNORECASE)


def is_generic_filament_preset(name):
    """Match an explicit Generic token in an upstream native preset name."""
    return isinstance(name, str) and _GENERIC_NAME.search(name) is not None
