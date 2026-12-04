"""Map MakerVault semantic paint controls to official Anycubic Orca-family CLI presets.

All semantic facets are authored in the shared 3MF builder; this adapter
sets only the corresponding native process switches. It never rewrites
source geometry, user filament presets, printer macros or physical ACE
addresses. The caller separately verifies exact engine/version qualification.
"""
import json

from .slicer_snapmaker_adapter import semantic_channels
from .slicer_snapmaker_semantic_process import apply_semantic_modes


def map_anycubic_native_semantics(process_bytes, plate_objects):
    """Return a process copy with native paint controls only when requested.

    The verified path currently permits a single source object, including a
    2–4-colour palette, but not multi-model semantic masks, unsupported source
    transforms or untested per-object overrides. These restrictions are
    independently enforced by the caller's source and plate validators.
    """
    if not isinstance(plate_objects, list) or len(plate_objects) > 1 or any(
            not isinstance(row, dict) for row in plate_objects):
        raise ValueError("Anycubic semantic mapping requires one native source model.")
    channels = set()
    for row in plate_objects:
        channels.update(semantic_channels(row))
    if not channels:
        return process_bytes
    try:
        native = json.loads(process_bytes)
    except (TypeError, ValueError, UnicodeError) as exc:
        raise ValueError("Invalid native Anycubic process profile.") from exc
    if not isinstance(native, dict):
        raise ValueError("Invalid native Anycubic process profile.")
    if not channels.issubset({"support_paint", "seam_paint", "fuzzy_skin_paint"}):
        raise ValueError("Unknown native Anycubic semantic channel.")
    # Keep the same tested Orca-family process values and selection criteria
    # used for the existing Snapmaker/Orca and Elegoo integrations.
    apply_semantic_modes(native, plate_objects, channels)
    return json.dumps(native, separators=(",", ":")).encode("utf-8")
