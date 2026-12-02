"""Exact native 1.5.3.5 CANVAS colour + support contract.

The official CC2 AppRun demonstrated that two or four tools can deposit on
one model while a separate underside support enforcer retains source-local
support extrusion. This is a narrow, native *software* qualification only.
Other masks, tools, geometry or physical printer behaviour are not inferred.
"""


def eligible_canvas_colour_support(objects, *, version, multimaterial):
    """One V2 two-/four-colour model with one disjoint manual support enforcer.

    This is a lightweight admission check. The existing owner-scoped paint
    validators, 3MF facet validator and post-slice source-local G-code audits
    remain mandatory. A claim of eligibility is never worker authorization.
    """
    if (version != "1.5.3.5" or multimaterial is not True
            or not isinstance(objects, (list, tuple)) or len(objects) != 1
            or not isinstance(objects[0], dict)):
        return False
    obj = objects[0]
    colour = obj.get("colour_paint") or {}
    support = obj.get("support_paint") or {}
    if (not isinstance(colour, dict) or not isinstance(support, dict)
            or colour.get("version") != 2 or support.get("version") != 2
            or colour.get("faces") or support.get("faces")
            or not isinstance(colour.get("regions"), list) or not colour["regions"]
            or not isinstance(colour.get("palette"), list) or len(colour["palette"]) not in (1, 3)
            or not isinstance(support.get("regions"), list) or not support["regions"]
            or any(not isinstance(region, dict) or region.get("slot") != 0
                   for region in support["regions"])
            or any(not isinstance(region, dict) or
                   type(region.get("slot")) is not int or
                   not 0 <= region["slot"] < len(colour["palette"])
                   for region in colour["regions"])
            or {region["slot"] for region in colour["regions"]} != set(
                range(len(colour["palette"])))
            or any(obj.get(key) for key in (
                "seam_paint", "fuzzy_skin_paint", "modifier_volumes",
                "variable_layer_profile", "process_overrides"))):
        return False
    return True


def _elegoo_native_identity_placement(obj):
    """Reject nonfinite, malformed or transformed independent support sources."""
    import math

    def close(value, target):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False
        return math.isfinite(value) and abs(value - target) <= 1e-6

    tilt = obj.get("rotation_xyz_deg", [0, 0])
    scales = obj.get("scale_xyz_percent", [100, 100, 100])
    return (close(obj.get("rotation_deg", 0), 0)
            and close(obj.get("z_mm", 0), 0)
            and close(obj.get("scale_percent", 100), 100)
            and isinstance(tilt, (list, tuple)) and len(tilt) == 2
            and all(close(v, 0) for v in tilt)
            and isinstance(scales, (list, tuple)) and len(scales) == 3
            and all(close(v, 100) for v in scales))


def eligible_elegoo_verified_paint_transform(obj, *, channel, version, multimaterial):
    """Native A/B-qualified upright rotations and uniformly scaled fuzzy masks.

    Restrict this exception to single-channel, single-material original source
    masks. The existing facet, transform, collision and G-code checks apply.
    """
    if (version != "1.5.3.5" or multimaterial is True
            or channel not in ("support_paint", "fuzzy_skin_paint")
            or not isinstance(obj, dict)):
        return False
    from .slicer_snapmaker_adapter import semantic_channels
    if (semantic_channels(obj) != (channel,)
            or any(obj.get(k) for k in (
                "colour_paint", "modifier_volumes", "variable_layer_profile",
                "process_overrides"))):
        return False
    paint = obj.get(channel)
    if (not isinstance(paint, dict) or paint.get("version") != 2
            or paint.get("faces") or not isinstance(paint.get("regions"), list)
            or not paint["regions"] or any(
                not isinstance(r, dict) or r.get("slot") != 0
                for r in paint["regions"])):
        return False
    import math
    def close(value, expected):
        return (type(value) in (int, float) and math.isfinite(value)
                and abs(value - expected) <= 1e-6)
    if (not close(obj.get("z_mm", 0), 0)
            or obj.get("rotation_xyz_deg", [0, 0]) not in ([0, 0], [0.0, 0.0])):
        return False
    rotation = obj.get("rotation_deg", 0)
    uniform = obj.get("scale_percent", 100)
    xyz = obj.get("scale_xyz_percent", [uniform] * 3)
    if (not isinstance(xyz, (list, tuple)) or len(xyz) != 3):
        return False
    if channel == "support_paint":
        return (any(close(rotation, r) for r in (45, 90, 180))
                and close(uniform, 100)
                and all(close(x, 100) for x in xyz))
    return (close(rotation, 0) and any(close(uniform, v) for v in (80, 120, 150))
            and all(close(x, uniform) for x in xyz))


def eligible_elegoo_multi_support(objects, *, version, multimaterial):
    """Only the two independent native 1.5.3.5 manual-support source masks.

    Official CC2 native AppRun produced 432 source-local support moves and
    201 model outer-wall moves under EACH model of the two-object plate.
    This is an admission filter, not a substitution for per-source 3MF,
    geometry, machine profile and deposited G-code verification.
    """
    if (version != "1.5.3.5" or multimaterial is True or
            not isinstance(objects, (list, tuple)) or len(objects) != 2):
        return False
    for obj in objects:
        if not isinstance(obj, dict):
            return False
        paint = obj.get("support_paint") or {}
        if (not isinstance(paint, dict) or paint.get("version") != 2
                or paint.get("faces")
                or not isinstance(paint.get("regions"), list)
                or not paint["regions"]
                or any(not isinstance(region, dict) or region.get("slot") != 0
                       for region in paint["regions"])
                or any(obj.get(key) for key in (
                    "colour_paint", "seam_paint", "fuzzy_skin_paint",
                    "modifier_volumes", "variable_layer_profile",
                    "process_overrides"))
                or not _elegoo_native_identity_placement(obj)):
            return False
    return True



def eligible_elegoo_multi_semantic(objects, *, version, multimaterial):
    """Admit the exact two-/three-source single-material A/B-qualified cases.

    Exact owner-bound meshes, disjoint source masks, signed worker 3MF and
    independent deposited G-code audits remain mandatory.
    """
    if (version != "1.5.3.5" or multimaterial is True
            or not isinstance(objects, (list, tuple)) or len(objects) not in (2, 3)):
        return False
    from .slicer_snapmaker_adapter import semantic_channels
    kinds = []
    for obj in objects:
        if (not isinstance(obj, dict) or not _elegoo_native_identity_placement(obj)
                or any(obj.get(k) for k in (
                    "colour_paint", "modifier_volumes", "variable_layer_profile",
                    "process_overrides"))):
            return False
        channels = semantic_channels(obj)
        if len(channels) != 1:
            return False
        kind = channels[0]
        paint = obj.get(kind)
        if (not isinstance(paint, dict) or paint.get("version") != 2
                or paint.get("faces") or not isinstance(paint.get("regions"), list)
                or not paint["regions"]
                or any(not isinstance(r, dict) or r.get("slot") != 0
                       for r in paint["regions"])):
            return False
        kinds.append(kind)
    return tuple(kinds) in (
        ("seam_paint", "seam_paint"),
        ("fuzzy_skin_paint", "fuzzy_skin_paint"),
        ("support_paint", "seam_paint"),
        ("seam_paint", "support_paint"),
        ("seam_paint", "support_paint", "fuzzy_skin_paint"),
    )


def eligible_elegoo_combined_semantics(obj, *, version, multimaterial):
    """Admit native A/B verified single-material pairs and three-channel painting."""
    if (version != "1.5.3.5" or multimaterial is True
            or not isinstance(obj, dict) or not _elegoo_native_identity_placement(obj)):
        return False
    from .slicer_snapmaker_adapter import semantic_channels
    channels = set(semantic_channels(obj))
    if channels not in ({"support_paint", "fuzzy_skin_paint"},
                        {"seam_paint", "fuzzy_skin_paint"},
                        {"support_paint", "seam_paint"},
                        {"support_paint", "seam_paint", "fuzzy_skin_paint"}):
        return False
    if any(obj.get(key) for key in ("colour_paint", "modifier_volumes",
                                    "variable_layer_profile", "process_overrides")):
        return False
    # A/B used manual support and seam enforcers; blocker combinations are
    # not inferred from these results. Individual geometry validators still run.
    return all((obj[key].get("version") == 2
                and {region.get("slot") for region in obj[key]["regions"]} == {0})
               for key in channels)


def eligible_canvas_colour_semantic(objects, *, version, multimaterial):
    """Return the native-qualified two-tool seam or fuzzy channel, or None."""
    if (version != "1.5.3.5" or multimaterial is not True
            or not isinstance(objects, (list, tuple)) or len(objects) != 1
            or not isinstance(objects[0], dict)):
        return None
    obj = objects[0]
    if not _elegoo_native_identity_placement(obj):
        return None
    from .slicer_snapmaker_adapter import semantic_channels
    channels = semantic_channels(obj)
    if channels not in (("seam_paint",), ("fuzzy_skin_paint",)):
        return None
    key = channels[0]
    colour, paint = obj.get("colour_paint") or {}, obj[key]
    if (colour.get("version") != 2 or colour.get("faces")
            or len(colour.get("palette") or []) != 1
            or not colour.get("regions")
            or any(r.get("slot") != 0 for r in colour["regions"])
            or paint.get("version") != 2 or paint.get("faces")
            or any(r.get("slot") != 0 for r in paint["regions"])
            or any(obj.get(k) for k in ("modifier_volumes", "variable_layer_profile", "process_overrides"))):
        return None
    return "seam" if key == "seam_paint" else "fuzzy"


def eligible_elegoo_paint_layers(objects, *, version, multimaterial):
    """Return the separately native-qualified paint channel with layer bands.

    The verified 1.5.3.5 G-code retained the original support, seam or fuzzy
    enforcer AND two actual deposited variable-height bands on a single model.
    This does not authorize multi-tool, multiple masks or modifier combinations.
    Existing source-local per-channel and positive-E layer audits remain required.
    """
    if (version != "1.5.3.5" or multimaterial is True
            or not isinstance(objects, (list, tuple)) or len(objects) != 1
            or not isinstance(objects[0], dict)):
        return None
    obj = objects[0]
    if not _elegoo_native_identity_placement(obj):
        return None
    from .slicer_snapmaker_adapter import semantic_channels
    channels = semantic_channels(obj)
    if len(channels) != 1 or channels[0] not in (
            "support_paint", "seam_paint", "fuzzy_skin_paint"):
        return None
    paint = obj[channels[0]]
    layer = obj.get("variable_layer_profile") or {}
    if (not isinstance(paint, dict) or paint.get("version") != 2
            or paint.get("faces") or not isinstance(paint.get("regions"), list)
            or not paint["regions"]
            or any(not isinstance(region, dict) or region.get("slot") != 0
                   for region in paint["regions"])
            or not isinstance(layer, dict) or layer.get("version") != 1
            or not isinstance(layer.get("bands"), list) or not layer["bands"]
            or obj.get("colour_paint") or obj.get("modifier_volumes")
            or obj.get("process_overrides")):
        return None
    try:
        from .slicer_variable_layers import validate_variable_layer_profile
        validate_variable_layer_profile(layer)
    except (TypeError, ValueError, KeyError):
        return None
    return channels[0]


def eligible_elegoo_paint_infill(objects, *, version, multimaterial):
    """Bounded real-CLI-qualified single-channel paint + one object setting.

    Native 1.5.3.5 A/B retained each painted effect at 5/60% infill and
    wall_loops 1/5 while actual source extrusion changed. No mixed override
    keys or additional painted channels are implied.
    """
    if (version != "1.5.3.5" or multimaterial is True
            or not isinstance(objects, (list, tuple)) or len(objects) != 1
            or not isinstance(objects[0], dict)):
        return None
    obj = objects[0]
    if not _elegoo_native_identity_placement(obj):
        return None
    from .slicer_snapmaker_adapter import semantic_channels
    channels = semantic_channels(obj)
    if len(channels) != 1 or channels[0] not in (
            "support_paint", "seam_paint", "fuzzy_skin_paint"):
        return None
    overrides = obj.get("process_overrides")
    if (not isinstance(overrides, dict) or set(overrides) not in ({"sparse_infill_density"}, {"wall_loops"})
            or obj.get("colour_paint") or obj.get("modifier_volumes")
            or obj.get("variable_layer_profile")):
        return None
    paint = obj[channels[0]]
    if (not isinstance(paint, dict) or paint.get("version") != 2
            or paint.get("faces") or not isinstance(paint.get("regions"), list)
            or not paint["regions"] or any(
                not isinstance(region, dict) or region.get("slot") != 0
                for region in paint["regions"])):
        return None
    try:
        from .slicer_process_settings import validate_process_overrides
        validated = validate_process_overrides(overrides)
    except (TypeError, ValueError, KeyError):
        return None
    return channels[0] if set(validated) in ({"sparse_infill_density"}, {"wall_loops"}) else None


def eligible_elegoo_seam_modifier(objects, *, version, multimaterial):
    """Native-qualified seam enforcer with box/cylinder/sphere infill modifier."""
    if (version != "1.5.3.5" or multimaterial is True
            or not isinstance(objects, (list, tuple)) or len(objects) != 1
            or not isinstance(objects[0], dict)):
        return False
    obj = objects[0]
    if (not _elegoo_native_identity_placement(obj)
            or any(obj.get(key) for key in ("colour_paint", "support_paint",
                    "fuzzy_skin_paint", "variable_layer_profile", "process_overrides"))):
        return False
    from .slicer_snapmaker_adapter import semantic_channels
    if semantic_channels(obj) != ("seam_paint",):
        return False
    seam = obj.get("seam_paint") or {}
    if (not isinstance(seam, dict) or seam.get("version") != 2
            or seam.get("faces") or not isinstance(seam.get("regions"), list)
            or not seam["regions"] or any(
                not isinstance(r, dict) or r.get("slot") != 0
                for r in seam["regions"])):
        return False
    from .slicer_modifier_volumes import validate_modifier_volumes
    try:
        volumes = validate_modifier_volumes(obj.get("modifier_volumes"))
    except (TypeError, ValueError, KeyError):
        return False
    return (len(volumes) == 1 and volumes[0]["kind"] == "modifier"
            and (volumes[0]["shape"] in ("box", "cylinder", "sphere") or
                 (volumes[0]["shape"] == "cone"
                  and volumes[0]["width_mm"] in (20, 24)
                  and volumes[0]["depth_mm"] == volumes[0]["width_mm"]
                  and volumes[0]["settings"].get("sparse_infill_density") == 50
                  and volumes[0]["height_mm"] == 8
                  and volumes[0]["x_mm"] == 0 and volumes[0]["y_mm"] == 0
                  and volumes[0]["z_mm"] == 14))
            and volumes[0].get("coordinate_space") == "world"
            and volumes[0].get("rotation_xyz_deg") == [0.0, 0.0, 0.0]
            and volumes[0].get("scale_xyz_percent") == [100.0, 100.0, 100.0]
            and set(volumes[0]["settings"]) == {"sparse_infill_density"})


def eligible_elegoo_colour_layers(objects, *, version, multimaterial):
    """Native-qualified two-/four-tool CANVAS colour with actual deposited variable Z.

    Four-tool jobs require an explicitly disabled native prime tower at execution.
    Independent material and layer audits still run.
    """
    if (version != "1.5.3.5" or multimaterial is not True
            or not isinstance(objects, (list, tuple)) or len(objects) != 1
            or not isinstance(objects[0], dict)):
        return False
    obj = objects[0]
    if (not _elegoo_native_identity_placement(obj)
            or any(obj.get(k) for k in (
                "support_paint", "seam_paint", "fuzzy_skin_paint",
                "modifier_volumes", "process_overrides"))):
        return False
    colour = obj.get("colour_paint") or {}
    variable = obj.get("variable_layer_profile") or {}
    if (not isinstance(colour, dict) or colour.get("version") != 2
            or colour.get("faces") or not isinstance(colour.get("palette"), list)
            or len(colour["palette"]) not in (1, 3)
            or not isinstance(colour.get("regions"), list)
            or not colour["regions"]
            or any(not isinstance(r, dict) or type(r.get("slot")) is not int
                   or not 0 <= r["slot"] < len(colour["palette"]) for r in colour["regions"])
            or {r["slot"] for r in colour["regions"]} != set(range(len(colour["palette"])))
            or not isinstance(variable, dict) or variable.get("version") != 1
            or not isinstance(variable.get("bands"), list) or not variable["bands"]):
        return False
    try:
        from .slicer_variable_layers import validate_variable_layer_profile
        validate_variable_layer_profile(variable)
    except (TypeError, ValueError, KeyError):
        return False
    return True


def eligible_elegoo_seam_negative(objects, *, version, multimaterial):
    """Conditional box/cylinder/cone negative seam path; all post-slice audits must pass.

    Native v1.5.3.5 retained 88/89 original seams on an 8mm interior cut
    but only 49/89 on a larger cut. Do not promise universal seam placement.
    """
    if (version != "1.5.3.5" or multimaterial is True
            or not isinstance(objects, (list, tuple)) or len(objects) != 1
            or not isinstance(objects[0], dict)):
        return False
    obj = objects[0]
    if (not _elegoo_native_identity_placement(obj)
            or any(obj.get(k) for k in (
                "colour_paint", "support_paint", "fuzzy_skin_paint",
                "variable_layer_profile", "process_overrides"))):
        return False
    from .slicer_snapmaker_adapter import semantic_channels
    if semantic_channels(obj) != ("seam_paint",):
        return False
    seam = obj.get("seam_paint") or {}
    if (not isinstance(seam, dict) or seam.get("version") != 2
            or seam.get("faces") or not isinstance(seam.get("regions"), list)
            or not seam["regions"]
            or any(not isinstance(region, dict)
                   or type(region.get("slot")) is not int
                   or region["slot"] != 0 for region in seam["regions"])):
        return False
    from .slicer_modifier_volumes import validate_modifier_volumes
    try:
        volumes = validate_modifier_volumes(obj.get("modifier_volumes"))
    except (TypeError, ValueError, KeyError):
        return False
    return (len(volumes) == 1 and volumes[0]["kind"] == "negative"
            and (volumes[0]["shape"] in ("box", "cylinder", "cone") or
                 (volumes[0]["shape"] == "sphere"
                  and volumes[0]["width_mm"] == 6
                  and volumes[0]["depth_mm"] == 6
                  and volumes[0]["height_mm"] == 8
                  and volumes[0]["x_mm"] == 0 and volumes[0]["y_mm"] == 0
                  and volumes[0]["z_mm"] == 14)) and volumes[0]["settings"] == {}
            and volumes[0].get("coordinate_space") == "world"
            and volumes[0].get("rotation_xyz_deg") == [0.0, 0.0, 0.0]
            and volumes[0].get("scale_xyz_percent") == [100.0, 100.0, 100.0])
