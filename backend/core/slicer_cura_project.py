"""Portable Cura Workbench annotations, never executable configuration."""

from .slicer_cura_preview_contract import (
    CURA_EXTERIOR_SURFACE_OPTIONS, CURA_IRONING_MODES, CURA_PLATE_PROCESS_FIELDS, CURA_SEAM_POSITIONS,
    CURA_SPARSE_INFILL_PATTERNS, NOZZLE_PROFILE_FIELDS, NOZZLE_RECIPE_FIELDS, SHA256,
    cura_plate_process_settings, preview_nozzle_recipe, preview_selection, preview_tower_position, preview_tool_standby,
)


def project_bed_size(value):
    # This only tiles the editable scene in generic 3MF viewers. The queue
    # never reads it; job admission always reloads the signed placement.
    if (not isinstance(value, list) or len(value) != 2
            or any(type(dim) not in (int, float) or not 1 <= dim <= 1000 for dim in value)):
        raise ValueError("Invalid Cura project bed size.")
    return value


def project_recipe(value, plates):
    """Normalise a bounded, advisory recipe against the archive's instance IDs."""
    if value is None:
        return None
    fields = {"selection", "receipt", "plate_options"}
    if not isinstance(value, dict) or set(value) != fields:
        raise ValueError("Invalid Cura project recipe.")
    receipt, selection = value["receipt"], value["selection"]
    required = NOZZLE_PROFILE_FIELDS
    if (not isinstance(receipt, str) or not SHA256.fullmatch(receipt)
            or not isinstance(selection, dict)
            or set(selection) not in (required, required | {"material_2"}, NOZZLE_RECIPE_FIELDS)
            or ("material_2" in selection and selection["material_2"] is None)):
        raise ValueError("Invalid Cura project source.")
    selection = (preview_nozzle_recipe(selection) if "variant_path" in selection else
                 preview_selection(selection["version"], selection["machine"],
                                   selection["quality"], selection["material"],
                                   material_2=selection.get("material_2")))
    models = {plate["id"]: {row["instance_id"]: row for row in plate["objects"]}
              for plate in plates}
    all_ids = [instance for model_ids in models.values() for instance in model_ids]
    if len(set(all_ids)) != sum(len(plate["objects"]) for plate in plates):
        raise ValueError("Cura project model instance IDs must be unique across plates.")
    options = value["plate_options"]
    if not isinstance(options, dict) or not set(options) <= set(models):
        raise ValueError("Invalid Cura project plate options.")
    cleaned = {}
    for plate_id, entry in options.items():
        allowed = {
            "tools", "swatches", "auto_supports", "prime_tower", "tool_standby", "adhesion", "adaptive_layers", "spiral_vase",
            "support_structure", "support_placement", "ironing_type", "seam_position",
            "sparse_infill_pattern", *CURA_EXTERIOR_SURFACE_OPTIONS, *CURA_PLATE_PROCESS_FIELDS,
        }
        if not isinstance(entry, dict) or set(entry) - allowed:
            raise ValueError("Invalid Cura project plate options.")
        tools, swatches = entry.get("tools", {}), entry.get("swatches", {})
        if (not isinstance(tools, dict) or not set(tools) <= set(models[plate_id])
                or any(type(tool) is not int or tool not in (0, 1) for tool in tools.values())
                or not isinstance(swatches, dict) or not set(swatches) <= set(models[plate_id])
                or type(entry.get("auto_supports", False)) is not bool):
            raise ValueError("Invalid Cura project tool assignments.")
        for instance, mapping in swatches.items():
            paint = models[plate_id][instance].get("colour_paint", {})
            palette = paint.get("palette", []) if isinstance(paint, dict) else []
            if not isinstance(palette, list):
                raise ValueError("Invalid Cura project swatch palette.")
            if (not isinstance(mapping, dict) or not set(mapping) <= {str(i) for i in range(len(palette))}
                    or any(type(tool) is not int or tool not in (0, 1) for tool in mapping.values())):
                raise ValueError("Invalid Cura project swatch assignments.")
        if "tool_standby" in entry and "material_2" not in selection:
            raise ValueError("Saved Cura standby requires two tools.")
        standby = preview_tool_standby(entry["tool_standby"]) if "tool_standby" in entry else None
        tower = entry.get("prime_tower")
        if "adhesion" in entry and ("variant_path" not in selection or entry["adhesion"] not in ("brim", "none", "raft")):
            raise ValueError("Invalid signed Cura project adhesion.")
        if "spiral_vase" in entry and ("variant_path" not in selection or entry["spiral_vase"] is not True):
            raise ValueError("Invalid signed Cura project Spiral vase choice.")
        if "adaptive_layers" in entry and ("variant_path" not in selection or type(entry["adaptive_layers"]) is not bool):
            raise ValueError("Invalid signed Cura project adaptive layers.")
        if "support_structure" in entry and (
                "variant_path" not in selection or entry["support_structure"] not in ("normal", "tree")):
            raise ValueError("Invalid signed Cura project support structure.")
        placement = entry.get("support_placement")
        if "support_placement" in entry and ("variant_path" not in selection or placement not in ("everywhere", "buildplate")):
            raise ValueError("Invalid signed Cura project support placement.")
        process = cura_plate_process_settings(entry)
        if process and "variant_path" not in selection:
            raise ValueError("Cura plate process overrides need an explicit signed nozzle.")
        surface_patterns = {}
        for key, modes in CURA_EXTERIOR_SURFACE_OPTIONS.items():
            if key in entry:
                if "variant_path" not in selection or entry[key] not in modes:
                    raise ValueError("Invalid Cura project exterior surface pattern.")
                surface_patterns[key] = entry[key]
        pattern = entry.get("sparse_infill_pattern")
        if "sparse_infill_pattern" in entry and ("variant_path" not in selection or pattern not in CURA_SPARSE_INFILL_PATTERNS):
            raise ValueError("Invalid signed Cura project sparse infill pattern.")
        seam = entry.get("seam_position")
        if "seam_position" in entry and ("variant_path" not in selection or seam not in CURA_SEAM_POSITIONS):
            raise ValueError("Invalid signed Cura project seam position.")
        ironing = entry.get("ironing_type")
        if "ironing_type" in entry and ("variant_path" not in selection or ironing not in CURA_IRONING_MODES):
            raise ValueError("Invalid signed Cura project ironing.")
        cleaned[plate_id] = {"tools": tools, "swatches": swatches,
                             **({"sparse_infill_pattern": pattern} if "sparse_infill_pattern" in entry else {}),
                             **surface_patterns, **process,
                             **({"seam_position": seam} if "seam_position" in entry else {}),
                             **({"ironing_type": ironing} if "ironing_type" in entry else {}),
                             **({"support_placement": placement} if "support_placement" in entry else {}),
                             **({"support_structure": entry["support_structure"]} if "support_structure" in entry else {}),
                             **({"spiral_vase": True} if "spiral_vase" in entry else {}),
                             **({"adaptive_layers": entry["adaptive_layers"]} if "adaptive_layers" in entry else {}),
                             "auto_supports": entry.get("auto_supports", False),
                             **({"tool_standby": standby} if standby is not None else {}),
                             **({"adhesion": entry["adhesion"]} if "adhesion" in entry else {}),
                             **({"prime_tower": preview_tower_position(tower)} if tower is not None else {})}
    return {"selection": selection, "receipt": receipt, "plate_options": cleaned}


def portable_colours(row):
    """Retain display colours and labels, not local printer identifiers."""
    row.pop("material_slot", None)
    paint = row.get("colour_paint")
    if "colour_paint" in row:
        from .slicer_colour_painting import validate_colour_paint
        paint = validate_colour_paint(paint)
        paint["palette"] = [{"color": entry["color"], "label": entry["label"]}
                            for entry in paint["palette"]]
        row["colour_paint"] = paint
