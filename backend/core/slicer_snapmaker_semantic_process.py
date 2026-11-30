"""Apply plate-wide native process settings for the supplied U1 facet channels."""


def apply_semantic_modes(mapped, plate_objects, modes):
    if "support_paint" in modes:
        mapped["enable_support"] = "1"
        regions = [region for obj in plate_objects for region in
                   (obj.get("support_paint") or {}).get("regions", [])]
        if len({r["slot"] for r in regions}) != 1:
            raise ValueError("The U1 plate must use one native support generation mode.")
        blocker = all(region["slot"] == 1 for region in regions)
        mapped["support_type"] = "normal(auto)" if blocker else "normal(manual)"
    if "seam_paint" in modes:
        mapped["seam_position"] = "random"
    if "fuzzy_skin_paint" in modes:
        mapped["fuzzy_skin"] = "none"
        mapped["fuzzy_skin_point_distance"] = "0.5"
        mapped["fuzzy_skin_thickness"] = "0.25"
