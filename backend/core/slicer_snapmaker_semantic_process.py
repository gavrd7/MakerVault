"""Apply plate-wide native process settings for the supplied U1 facet channels."""


def apply_semantic_modes(mapped, plate_objects, modes, *, seam_preference="random"):
    if seam_preference not in ("random", "aligned"):
        raise ValueError("Unsupported native seam preference.")
    if "support_paint" in modes:
        mapped["enable_support"] = "1"
        regions = [region for obj in plate_objects for region in
                   (obj.get("support_paint") or {}).get("regions", [])]
        has_blocker = any(region["slot"] == 1 for region in regions)
        mapped["support_type"] = "normal(auto)" if has_blocker else "normal(manual)"
    if "seam_paint" in modes:
        mapped["seam_position"] = seam_preference
    if "fuzzy_skin_paint" in modes:
        mapped["fuzzy_skin"] = "none"
        mapped["fuzzy_skin_point_distance"] = "0.5"
        mapped["fuzzy_skin_thickness"] = "0.25"
