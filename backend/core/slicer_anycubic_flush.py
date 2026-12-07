"""Explicit alternate Anycubic native tower purge, gated by exact evidence."""

from .slicer_flush_settings import validate_flush_settings


def validate_anycubic_flush_overrides(engine, flush_settings, *, version=None, objects=None):
    if engine != "anycubicslicernext" or flush_settings is None:
        return
    from .slicer_native_version_qualification import anycubic_tower_flush_qualified
    if not version or not anycubic_tower_flush_qualified(version):
        raise ValueError(
            "Anycubic native CLI has not verified manual directional flushing "
            "or flush multipliers. Clear custom flushing settings and use "
            "the original native process until exact G-code effect auditing passes."
        )
    settings = validate_flush_settings(flush_settings)
    if (not isinstance(objects, list) or len(objects) != 2
            or any(not isinstance(item, dict) or item.get("process_overrides")
                   or item.get("modifier_volumes") or item.get("negative_volumes")
                   or (item.get("variable_layer_profile") or {}).get("bands")
                   or any((item.get(key) or {}).get("regions") or (item.get(key) or {}).get("faces")
                          for key in ("colour_paint", "seam_paint", "support_paint", "fuzzy_skin_paint"))
                   for item in objects)):
        raise ValueError("Anycubic manual tower purge requires two independently assigned plain models.")
    if settings["prime_tower"] != "enabled" or settings["multiplier"] is None:
        raise ValueError("Choose Enabled prime tower and an explicit flush multiplier for Anycubic manual purge.")
    slots = [(item.get("material_slot") or {}).get("slot_id") for item in objects]
    if any(not isinstance(slot, str) for slot in slots) or len(set(slots)) != 2:
        raise ValueError("Anycubic manual tower purge requires two separately assigned materials.")
    return native_tower_request(settings, {slot: index for index, slot in enumerate(slots)})


def native_tower_request(settings, bindings):
    """Translate physical slot IDs to the authoritative zero-based palette."""
    settings = validate_flush_settings(settings)
    if (settings is None or settings["prime_tower"] != "enabled"
            or settings["multiplier"] is None or not isinstance(bindings, dict)
            or len(bindings) != 2 or set(bindings.values()) != {0, 1}):
        raise ValueError("Invalid Anycubic manual tower purge bindings.")
    by_pair = {(row["from_slot_id"], row["to_slot_id"]): row["volume_mm3"]
               for row in settings["transitions"]}
    slots = {tool: slot for slot, tool in bindings.items()}
    if set(by_pair) != {(slots[0], slots[1]), (slots[1], slots[0])}:
        raise ValueError("Provide both Anycubic directional flushing volumes explicitly.")
    forward, reverse = by_pair[slots[0], slots[1]], by_pair[slots[1], slots[0]]
    multiplier = settings["multiplier"]
    if any(not 80 <= value * multiplier <= 260 for value in (forward, reverse)):
        raise ValueError("Anycubic tower purge effective directional volume must be 80–260 mm³.")
    return {"forward": forward, "reverse": reverse, "multiplier": multiplier}
