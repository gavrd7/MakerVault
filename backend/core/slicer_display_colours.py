"""Job-local display palette, independent of native material physics.

Use explicit logical tool bindings, never infer a tool from a bay or RGB.
Unknown or conflicting swatches leave the corresponding native default intact.
"""
import json
import re

HEX = re.compile(r"#[0-9a-fA-F]{6}\Z")


def resolve_job_colours(objects, bindings=None, count=1):
    colours = [set() for _ in range(count)]
    def add(tool, value):
        if (type(tool) is int and 0 <= tool < count
                and isinstance(value, str) and HEX.fullmatch(value)):
            colours[tool].add(value.upper())
    for item in objects or []:
        if not isinstance(item, dict):
            continue
        if bindings is None:
            if count == 1:
                add(0, item.get("color"))
            continue
        slot = item.get("material_slot") or {}
        add(bindings.get(slot.get("slot_id")), item.get("color"))
        paint = item.get("colour_paint") or {}
        palette = paint.get("palette") or []
        for region in paint.get("regions") or []:
            index = region.get("slot")
            if type(index) is int and 0 <= index < len(palette):
                swatch = palette[index]
                add(bindings.get(swatch.get("slot_id")), swatch.get("color"))
    return tuple(next(iter(values)) if len(values) == 1 else None for values in colours)


def apply_native_display_colour(raw, colour):
    """Map a resolved colour onto a job-local native preset, never stored bytes."""
    if not colour or not HEX.fullmatch(colour):
        return raw
    try:
        profile = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        # Flattened INI (Prusa and compatible engines).
        text = raw.decode("utf-8")
        if not re.search(r"(?m)^\s*filament_diameter\s*=", text):
            return raw
        line = "filament_colour = " + colour
        text, count = re.subn(r"(?m)^\s*filament_colour\s*=[^\r\n]*", line, text)
        return (text if count else text.rstrip() + "\n" + line + "\n").encode("utf-8")
    if not isinstance(profile, dict):
        return raw
    # The JSON family exposes default_filament_colour as a filament option.
    # Preserve its native scalar/vector shape; do not invent printer options.
    key = "default_filament_colour"
    profile[key] = colour if isinstance(profile.get(key), str) else [colour]
    if "filament_colour" in profile:
        profile["filament_colour"] = (colour if isinstance(profile["filament_colour"], str)
                                      else [colour])
    return json.dumps(profile, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def apply_job_palette(first, palette, colours):
    if palette is None:
        return apply_native_display_colour(first, colours[0]), None
    updated = tuple(apply_native_display_colour(raw, colour)
                    for raw, colour in zip(palette, colours))
    if len(updated) != len(palette):
        raise ValueError("Incomplete native display palette")
    # First preset may contain separate job-local plate overrides.
    first = apply_native_display_colour(first, colours[0])
    return first, (first,) + updated[1:]
