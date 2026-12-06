"""Owner-bound facet-colour tool mappings independent of Django and worker runtime.

Native CLI acceptance fixtures and production preflight must validate the
same slot-to-logical-tool mapping without needing a configured database.
"""
from .slicer_material_routing import MaterialRoutingError


def native_colour_tool_maps(objects, *, printer_id, tool_bindings, maximum_tools=16):
    """Bind logical paint palette entries to explicit, verified slot→tool IDs.

    Swatch colours and physical slot indices must never imply tool IDs. A
    saved paint entry must reference the selected printer and an assigned,
    available slot; no fallback to a similarly coloured filament is safe.
    """
    from .slicer_colour_painting import validate_colour_paint
    if type(maximum_tools) is not int or not 2 <= maximum_tools <= 64:
        raise MaterialRoutingError("Invalid qualified painted tool limit.")
    maps = []
    for item in objects:
        painting = item.get("colour_paint")
        if not painting or not (painting.get("regions") or painting.get("faces")):
            maps.append({})
            continue
        data = validate_colour_paint(painting)
        if data["version"] != 2:
            raise MaterialRoutingError(
                "Convert legacy face colour painting to surface-region painting before native slicing.")
        used = {region["slot"] for region in data["regions"]}
        if not used:
            maps.append({})
            continue
        mapping = {}
        for index in used:
            swatch = data["palette"][index]
            if str(swatch.get("printer_id")) != str(printer_id):
                raise MaterialRoutingError("Assign every painted colour to a filament on this printer.")
            slot_id = swatch.get("slot_id")
            tool = tool_bindings.get(slot_id)
            if tool is None:
                raise MaterialRoutingError(
                    "Painted colour slot has no verified native filament/tool binding.")
            if isinstance(tool, bool) or not isinstance(tool, int) or not 0 <= tool < maximum_tools:
                raise MaterialRoutingError("Painted colour references an invalid native tool.")
            mapping[index] = tool
        maps.append(mapping)
    return tuple(maps)

