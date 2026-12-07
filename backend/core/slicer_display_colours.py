"""Job-local display palette, independent of native material physics.

Use explicit logical tool bindings, never infer a tool from a bay or RGB.
Unknown or conflicting swatches leave the corresponding native default intact.
"""
import json
import re

HEX = re.compile(r"#[0-9a-fA-F]{6}\Z")


def resolve_job_colours(objects, bindings=None, count=1, slot_colours=None,
                        model_tools=None, paint_tools=None, spool_colour=None,
                        physical=False):
    """Resolve *logical* T0..Tn colours, never derive tools from RGB or bays.

    Per-tool precedence: explicit override, loaded printer filament, linked
    spool, saved swatch. Equal-priority conflicts are left unresolved so the
    native profile retains its default. Physical mode skips cosmetic overrides.
    No native profiles are mutated.
    """
    if type(count) is not int or not 1 <= count <= 200:
        raise ValueError("Invalid logical native colour palette size.")
    slot_colours = slot_colours or {}
    candidates = [[set() for _ in range(4)] for _ in range(count)]

    def add(tool, value, priority):
        if (type(tool) is int and 0 <= tool < count and
                isinstance(value, str) and HEX.fullmatch(value)):
            candidates[tool][priority].add(value.upper())

    for index, item in enumerate(objects or []):
        if not isinstance(item, dict):
            continue
        slot = item.get("material_slot") or {}
        slot_id = slot.get("slot_id") if isinstance(slot, dict) else None
        tool = (model_tools[index] if isinstance(model_tools, (tuple, list)) and
                index < len(model_tools) else
                bindings.get(slot_id) if isinstance(bindings, dict) else
                0 if count == 1 else None)
        add(tool, None if physical else item.get("display_color_override") or
            item.get("colour_override") or item.get("color_override"), 0)
        add(tool, slot_colours.get(slot_id), 1)
        if tool == 0:
            add(0, spool_colour, 2)
        add(tool, item.get("color"), 3)
        paint = item.get("colour_paint") or {}
        if not isinstance(paint, dict):
            continue
        palette = paint.get("palette") or []
        if not isinstance(palette, list):
            continue
        for region in paint.get("regions") or []:
            if not isinstance(region, dict):
                continue
            swatch_index = region.get("slot")
            if type(swatch_index) is not int or not 0 <= swatch_index < len(palette):
                continue
            swatch = palette[swatch_index]
            if not isinstance(swatch, dict):
                continue
            swatch_slot = swatch.get("slot_id")
            painted_tool = (paint_tools.get(swatch_index)
                            if isinstance(paint_tools, dict)
                            else bindings.get(swatch_slot)
                            if isinstance(bindings, dict) else None)
            add(painted_tool, None if physical else swatch.get("colour_override") or
                swatch.get("color_override"), 0)
            add(painted_tool, slot_colours.get(swatch_slot), 1)
            add(painted_tool, swatch.get("color"), 3)

    result = []
    for priorities in candidates:
        selected = next((values for values in priorities if values), None)
        result.append(next(iter(selected)) if selected and len(selected) == 1 else None)
    return tuple(result)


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
    if key in profile:
        profile[key] = colour if isinstance(profile[key], str) else [colour]
    elif "filament_diameter" in profile and "filament_type" in profile:
        # Resolved native filament presets may omit the optional colour.
        # Use the native filament option, not a project-level tool vector.
        profile[key] = [colour]
    if "filament_colour" in profile:
        profile["filament_colour"] = (colour if isinstance(profile["filament_colour"], str)
                                      else [colour])
    return json.dumps(profile, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def apply_job_palette(first, palette, colours):
    expected = 1 if palette is None else len(palette)
    if not expected or len(colours) != expected:
        raise ValueError("Incomplete native display palette")
    if palette is None:
        return apply_native_display_colour(first, colours[0]), None
    updated = tuple(apply_native_display_colour(raw, colour)
                    for raw, colour in zip(palette, colours))
    # First preset may contain separate job-local plate overrides.
    first = apply_native_display_colour(first, colours[0])
    return first, (first,) + updated[1:]


def loaded_slot_colours(job):
    """Use only loaded slots on the job's owner-scoped printer."""
    from .models import PrinterFilamentSlot
    if not job.printer_id:
        return {}
    result = {}
    for slot in PrinterFilamentSlot.objects.filter(
            printer_id=job.printer_id, printer__owner_id=job.owner_id,
            is_loaded=True).select_related("spool__filament"):
        linked = slot.spool.filament if slot.spool_id else None
        for value in (slot.color_hex, getattr(linked, "color_hex", None)):
            if isinstance(value, str) and HEX.fullmatch(value):
                result[str(slot.pk)] = value.upper()
                break
    return result


def selected_slot_colour(saved, slot_id, slot_colours):
    """Prefer a valid loaded colour for exactly the bound slot, never a neighbour."""
    loaded = (slot_colours or {}).get(slot_id)
    return loaded if isinstance(loaded, str) and HEX.fullmatch(loaded) else saved


def _job_spool_colour(job):
    # The explicitly linked job spool describes the base T0 only.
    spool = getattr(job, "spool", None)
    filament = getattr(spool, "filament", None) if spool else None
    return getattr(filament, "color_hex", None)


def resolve_loaded_job_colours(job, objects, bindings=None, count=1,
                               model_tools=None, paint_tools=None, physical=False):
    return resolve_job_colours(
        objects, bindings, count, loaded_slot_colours(job),
        model_tools=model_tools, paint_tools=paint_tools,
        spool_colour=_job_spool_colour(job), physical=physical)


def resolve_loaded_job_palettes(job, objects, bindings=None, count=1, *, slot_colours=None):
    """Return (display, physical) palettes from one snapshot of loaded slots."""
    slots = loaded_slot_colours(job) if slot_colours is None else slot_colours
    spool_colour = _job_spool_colour(job)
    return (
        resolve_job_colours(objects, bindings, count, slots, spool_colour=spool_colour),
        resolve_job_colours(objects, bindings, count, slots,
                            spool_colour=spool_colour, physical=True),
    )


def preserve_generated_filament_colours(output, colours):
    """Correct existing native colour declarations only, in logical tool order.

    Do not invent tool declarations, change unused native palette positions,
    or touch commands. Only apply to newly generated, owner-scoped slices.
    """
    if not colours or not any(colours):
        return output
    pattern = re.compile(
        rb"(?im)^([ \t]*;[ \t]*(?:filament_|material[ _])colou?r"
        rb"[ \t]*[:=][ \t]*)([^\r\n]*)")
    def replace(match):
        raw = match.group(2)
        separator = b";" if b";" in raw else b","
        parts = raw.split(separator)
        if len(parts) < len(colours) or len(parts) > 200:
            return match.group(0)
        for index, colour in enumerate(colours):
            if not colour or not HEX.fullmatch(colour):
                continue
            part = parts[index]
            stripped = part.strip(b" \t")
            if not re.fullmatch(rb'(?:#[0-9a-fA-F]{6}|"#[0-9a-fA-F]{6}"|"")?', stripped):
                continue
            value = colour.upper().encode("ascii")
            if stripped.startswith(b'"') and stripped.endswith(b'"'):
                value = b'"' + value + b'"'
            prefix_len = len(part) - len(part.lstrip(b" \t"))
            suffix_start = max(prefix_len, len(part.rstrip(b" \t")))
            parts[index] = part[:prefix_len] + value + part[suffix_start:]
        return match.group(1) + separator.join(parts)
    return pattern.sub(replace, output)
