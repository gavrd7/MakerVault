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
