"""Staging-only Cura toolpath preview for an administrator's existing STL."""
import base64
import hashlib
import json
import os
import math
import uuid
from dataclasses import dataclass

import requests
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from .models import FileAsset
from .slicer_cura_preview_contract import (
    CURA_JOB_HEADER, CURA_JOB_WIRE_OVERHEAD, MAX_GCODE_BYTES, MAX_MODEL_BYTES, MAX_PLATE_MODELS, MAX_RESPONSE_BYTES,
    BRUSH_PLACED_SCOPE, COLOUR_INFILL_UNQUALIFIED, COLOUR_PLACED_SCOPE, COLOUR_PAIR_PLACED_SCOPE, CUTTER_PLACED_SCOPE, DUAL_PLACED_SCOPE, INFILL_PLACED_SCOPE,
    CURA_INFILL_MODIFIER_SHAPES, CURA_NEGATIVE_CUTTER_SHAPES, MAX_CURA_BRUSH_FACES, MAX_CURA_BRUSH_PNG, MAX_CURA_BRUSH_UV, MAX_CURA_CUTTERS, NOZZLE_PLACED_SCOPE, NOZZLE_BRUSH_SCOPES, PLACED_SCOPE,
    OBJECT_WALL_SCOPE, NOZZLE_OBJECT_WALL_SCOPE, NOZZLE_OBJECT_INFILL_SCOPE, NOZZLE_OBJECT_SUPPORT_SCOPE, NOZZLE_OBJECT_FUZZY_SCOPE,
    object_process_settings, validate_object_shells, validate_object_walls, validate_object_infill, validate_object_support, validate_object_fuzzy,
    INFILL_BRUSH_SCOPES, MIXED_VOLUME_PLACED_SCOPE, SEAM_CUTTER_PLACED_SCOPE, SEAM_MIXED_PLACED_SCOPE, SUPPORT_CUTTER_WIRE_SCOPES,
    PREVIEW_OPT_IN, cura_workbench_enabled, PREVIEW_PATH, PREVIEW_SCOPE, SHA256, MULTI_MODEL_BRUSH_SCOPE,
    CURA_TOWER_FOOTPRINT_MM, dual_model_tools, infill_brush_qualified, preview_machine, preview_selection, preview_tower_position, preview_tool_standby,
    MAX_CURA_NOZZLE_MODELS, MAX_NOZZLE_OPTIONS, NOZZLE_PROFILE_FIELDS, NOZZLE_RECIPE_FIELDS,
    NOZZLE_CONTROLS_SCOPE, NOZZLE_BRUSH_ADHESION_SCOPES, checked_cura_process_defaults, preview_nozzle_provenance, preview_nozzle_recipe, preview_nozzle_selection,
    validate_nozzle_brush_intent, nozzle_manual_support_scope, validate_nozzle_plate_controls, validate_nozzle_brush_adhesion,
)
from .slicer_engine_installer_client import installer_request
from .slicer_execution import _read_owned_file, approved_worker_image
from .slicer_preview import generated_preview
from .slicer_cura_gcode_metadata import validated_cura_material_estimates
from .slicer_worker_client import _session, worker_settings


@dataclass(frozen=True)
class CuraQueuedGcode:
    raw: bytes
    offsets: list | None
    material_estimates: dict


def _approved_receipt(version):
    report = installer_request("POST", "/cura-profiles", {"action": "versions", "engine": "cura"})
    if (report.get("engine") != "cura" or report.get("status") != "preview_only"
            or not isinstance(report.get("versions"), list) or len(report["versions"]) > 100):
        raise ValueError("Invalid Cura preview version inventory.")
    matches = [row for row in report["versions"]
               if isinstance(row, dict) and row.get("version") == version]
    if (len(matches) != 1 or matches[0].get("candidate_only") is not True
            or matches[0].get("status") != "baseline_qualified"
            or not isinstance(matches[0].get("source_receipt_sha256"), str)
            or not SHA256.fullmatch(matches[0]["source_receipt_sha256"])):
        raise ValueError("Cura preview version is not qualified.")
    return matches[0]["source_receipt_sha256"]


def _approved_nozzle(selection, receipt):
    recipe = preview_nozzle_recipe(selection)
    report = installer_request("POST", "/cura-profiles",
                               {"action": "nozzle-recipe", "engine": "cura", "receipt": receipt, **recipe})
    if (report.get("engine") != "cura" or report.get("status") != "preview_only"
            or report.get("source_receipt_sha256") != receipt or report.get("selection") != recipe):
        raise ValueError("The signed Cura nozzle recipe is no longer available.")
    return preview_nozzle_provenance(recipe, report.get("nozzle"))


def _valid_bed_exclusions(rectangles, size):
    if not isinstance(rectangles, list) or len(rectangles) > 32:
        return False
    width, depth = size
    return all(isinstance(box, list) and len(box) == 4
               and all(type(value) in (int, float) and math.isfinite(value) for value in box)
               and 0 <= box[0] < box[2] <= width and 0 <= box[1] < box[3] <= depth
               for box in rectangles)


def _approved_plate(identity):
    report = installer_request("POST", "/cura-profiles", {"action": "placement", "engine": "cura", **identity})
    receipt = report.get("source_receipt_sha256")
    bed = report.get("bed")
    if (report.get("engine") != "cura" or report.get("status") != "preview_only"
            or any(report.get(key) != value for key, value in identity.items())
            or not isinstance(receipt, str) or not SHA256.fullmatch(receipt)
            or not isinstance(bed, dict)
            or not {"size_mm", "height_mm", "center_origin"} <= set(bed)
            or set(bed) - {"size_mm", "height_mm", "center_origin", "exclusion_rects_mm"} - (
                {"tools", "tower_width_mm", "colour_brush", "colour_tower", "colour_support", "colour_pair", "colour_pair_tower",
                 "multi_model_colour_limit", "colour_pair_support", "colour_support_tower",
                 "colour_pair_support_tower", "multi_model_colour_support_limit",
                 "mixed_model_colour_support", "colour_plain_companions", "colour_support_companions", "tool_standby"} if "tools" in bed
                else {"negative_cutter_limit", "negative_cutter_shapes", "rounded_cutters_infill", "rounded_seam_cutters", "rounded_seam_cutters_infill", "infill_modifier", "infill_modifier_shapes", "object_walls", "brush_modes", "seam_infill", "support_infill", "seam_support_infill", "seam_cutters", "seam_cutters_infill", "manual_support_cutter", "auto_blocker_cutter", "auto_enforcer_cutter", "two_model_brush", "multi_model_brush_limit"}
            )
            or ("tool_standby" in bed and bed["tool_standby"] is not True)
            or ("multi_model_brush_limit" in bed and (
                    type(bed["multi_model_brush_limit"]) is not int
                    or not 2 <= bed["multi_model_brush_limit"] <= MAX_PLATE_MODELS
                    or bed.get("two_model_brush") is not True
                    or bed.get("brush_modes") != ["seam", "support"]))
            or ("two_model_brush" in bed and (bed["two_model_brush"] is not True
                    or "seam" not in bed.get("brush_modes", ())))
            or ("object_walls" in bed and bed["object_walls"] is not True)
            or ("brush_modes" in bed and bed["brush_modes"] != ["seam", "support"])
            or ("seam_infill" in bed and (bed["seam_infill"] is not True
                    or bed.get("infill_modifier") is not True or "seam" not in bed.get("brush_modes", ())))
            or any(key in bed and (
                bed[key] is not True or "support" not in bed.get("brush_modes", ())
                or bed.get("negative_cutter_limit") != MAX_CURA_CUTTERS)
                for key in ("manual_support_cutter", "auto_blocker_cutter", "auto_enforcer_cutter"))
            or ("seam_cutters" in bed and (bed["seam_cutters"] is not True
                    or bed.get("negative_cutter_limit") != MAX_CURA_CUTTERS
                    or "seam" not in bed.get("brush_modes", ())))
            or ("seam_cutters_infill" in bed and (bed["seam_cutters_infill"] is not True
                    or bed.get("seam_cutters") is not True or bed.get("seam_infill") is not True))
            or ("support_infill" in bed and (bed["support_infill"] is not True
                    or bed.get("infill_modifier") is not True or "support" not in bed.get("brush_modes", ())))
            or ("seam_support_infill" in bed and (bed["seam_support_infill"] is not True
                    or bed.get("seam_infill") is not True or bed.get("support_infill") is not True))
            or ("colour_brush" in bed and bed["colour_brush"] is not True)
            or ("colour_pair" in bed and (bed["colour_pair"] is not True
                                              or bed.get("colour_brush") is not True
                                              or bed.get("tools") != 2))
            or ("multi_model_colour_limit" in bed and (
                    type(bed["multi_model_colour_limit"]) is not int
                    or not 3 <= bed["multi_model_colour_limit"] <= MAX_PLATE_MODELS
                    or bed.get("colour_pair") is not True))
            or ("colour_pair_tower" in bed and (bed["colour_pair_tower"] is not True
                    or bed.get("colour_pair") is not True or bed.get("colour_tower") is not True))
            or ("colour_pair_support" in bed and (bed["colour_pair_support"] is not True
                    or bed.get("colour_pair") is not True or bed.get("colour_support") is not True))
            or ("multi_model_colour_support_limit" in bed and (
                    type(bed["multi_model_colour_support_limit"]) is not int
                    or type(bed.get("multi_model_colour_limit")) is not int
                    or not 3 <= bed["multi_model_colour_support_limit"] <= bed["multi_model_colour_limit"]
                    or bed.get("colour_pair_support") is not True))
            or ("mixed_model_colour_support" in bed and (bed["mixed_model_colour_support"] is not True
                    or bed.get("colour_pair_support") is not True or "multi_model_colour_support_limit" not in bed))
            or ("colour_plain_companions" in bed and (bed["colour_plain_companions"] is not True
                    or bed.get("mixed_model_colour_support") is not True))
            or ("colour_support_companions" in bed and (bed["colour_support_companions"] is not True
                    or bed.get("colour_plain_companions") is not True))
            or ("colour_support_tower" in bed and (bed["colour_support_tower"] is not True
                    or bed.get("colour_support") is not True or bed.get("colour_tower") is not True))
            or ("colour_pair_support_tower" in bed and (bed["colour_pair_support_tower"] is not True
                    or bed.get("colour_pair_support") is not True or bed.get("colour_pair_tower") is not True
                    or bed.get("colour_support_tower") is not True))
            or ("colour_support" in bed and (bed["colour_support"] is not True
                                              or bed.get("colour_brush") is not True))
            or ("colour_tower" in bed and (bed["colour_tower"] is not True
                                          or bed.get("colour_brush") is not True or "tower_width_mm" not in bed))
            or ("tower_width_mm" in bed and (bed["tower_width_mm"] != CURA_TOWER_FOOTPRINT_MM
                                             or bed["center_origin"] is not False))
            or ("tools" in bed and (type(bed["tools"]) is not int or bed["tools"] != 2))
            or ("negative_cutter_limit" in bed and (type(bed["negative_cutter_limit"]) is not int
                                                    or bed["negative_cutter_limit"] != MAX_CURA_CUTTERS))
            or ("negative_cutter_shapes" in bed and (
                    bed.get("negative_cutter_limit") != MAX_CURA_CUTTERS
                    or bed["negative_cutter_shapes"] != list(CURA_NEGATIVE_CUTTER_SHAPES)))
            or ("rounded_cutters_infill" in bed and (
                    bed["rounded_cutters_infill"] is not True or bed.get("infill_modifier") is not True
                    or bed.get("negative_cutter_shapes") != list(CURA_NEGATIVE_CUTTER_SHAPES)))
            or ("rounded_seam_cutters" in bed and (
                    bed["rounded_seam_cutters"] is not True or bed.get("seam_cutters") is not True
                    or bed.get("negative_cutter_shapes") != list(CURA_NEGATIVE_CUTTER_SHAPES)))
            or ("rounded_seam_cutters_infill" in bed and (
                    bed["rounded_seam_cutters_infill"] is not True or bed.get("seam_cutters_infill") is not True
                    or bed.get("rounded_seam_cutters") is not True or bed.get("rounded_cutters_infill") is not True))
            or ("infill_modifier" in bed and bed["infill_modifier"] is not True)
            or ("infill_modifier_shapes" in bed and (
                    bed.get("infill_modifier") is not True
                    or bed["infill_modifier_shapes"] != list(CURA_INFILL_MODIFIER_SHAPES)))
            or not isinstance(bed["size_mm"], list) or len(bed["size_mm"]) != 2
            or type(bed["center_origin"]) is not bool
            or any(type(dim) not in (int, float) or not math.isfinite(dim) or not 1 <= dim <= 1000
                   for dim in (*bed["size_mm"], bed["height_mm"]))
            or not _valid_bed_exclusions(bed.get("exclusion_rects_mm", []), bed["size_mm"])):
        raise ValueError("Invalid signed Cura build plate.")
    target = {name: report[name] for name in ("machine_name", "machine_manufacturer")
              if isinstance(report.get(name), str) and 0 < len(report[name]) <= 200 and report[name].isprintable()}
    return receipt, {**bed, **target} if target else bed


def _prepared_models(user, items, bed, *, queued=False, dual=False, object_walls=None, object_infill=None, object_support=None, object_fuzzy=None, object_shells=None):
    from .slicer_api import _draft_plate_settings, _uuid
    from .slicer_mesh import inspect_stl
    from .slicer_placed_stl import build_placed_stl
    from .slicer_plate_validation import validate_plate_collisions

    # Reject external brush references before draft normalisation opens them.
    # A plain plate must not silently discard anything that affects slicing.
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_PLATE_MODELS:
        raise ValueError("Cura preview supports 1–12 STL models on the active plate.")
    fields = object_process_settings(items, walls=not dual and bed.get("object_walls") is True,
                                     infill=not dual and bed.get("object_walls") is True and object_infill is not None,
                                     support=not dual and bed.get("object_walls") is True and object_support is not None,
                                     fuzzy=not dual and bed.get("object_walls") is True and object_fuzzy is not None,
                                     shells=not dual and bed.get("object_walls") is True and object_shells is not None)
    if fields != {key: val for key, val in (("object_walls", object_walls), ("object_infill", object_infill),
                                           ("object_support", object_support), ("object_fuzzy", object_fuzzy), ("object_shells", object_shells)) if val is not None}:
        raise ValueError("The Cura whole-object settings changed; create a new slice.")
    slots = set()
    for row in items:
        if (not isinstance(row, dict) or any(row.get(key) for key in (
            "paint_asset_id", "modifier_volumes", "z_mm",
        ))):
            raise ValueError("Cura preview cannot slice painting, modifiers, object settings, or elevated models.")
        for key in ("colour_paint", "support_paint", "seam_paint",
                    "fuzzy_skin_paint", "variable_layer_profile"):
            annotation = row.get(key)
            if annotation and (not isinstance(annotation, dict) or any(
                    annotation.get(name) for name in ("regions", "faces", "bands"))):
                raise ValueError("Cura preview cannot slice painted or variable-layer models.")
        slot = row.get("material_slot")
        if slot is not None:
            if not isinstance(slot, dict) or not isinstance(slot.get("slot_id"), str):
                raise ValueError("Invalid Cura preview material assignment.")
            slots.add(slot["slot_id"])
    if not dual and len(slots) > 1:
        raise ValueError("Cura preview supports only one material across the plate.")

    ids = [_uuid(row.get("asset_id")) for row in items]
    assets = {asset.pk: asset for asset in FileAsset.objects.filter(
        pk__in=ids, owner=user, category="mesh", name__iendswith=".stl")}
    if len(assets) != len(set(ids)):
        raise ValueError("All models must be your own saved STL files.")
    checked = _draft_plate_settings(user, assets[ids[0]], {"plate_objects": items})["plate_objects"]
    if queued:
        from .slicer_resource_budget import input_model_budget, plate_triangle_budget, source_input_budget
        model_budget = input_model_budget()
        source_limit = source_input_budget(upper_cap=model_budget) if model_budget else 0
        face_limit = min(plate_triangle_budget(), max(0, model_budget - 84 * len(items)) // 50)
    else:
        source_limit, face_limit = MAX_MODEL_BYTES, 100_000
    originals, sources, source_remaining, triangles = {}, [], source_limit, 0
    for row, asset_id in zip(checked, ids):
        if asset_id not in originals:
            asset = assets[asset_id]
            if not asset.file or not 0 < asset.file.size <= source_remaining:
                raise ValueError("The active plate exceeds the current slicing memory budget." if queued
                                 else "The Cura preview plate exceeds its 8 MiB source limit.")
            raw = _read_owned_file(asset, user.id, source_remaining, "Cura preview STL")
            source_remaining -= len(raw)
            originals[asset_id] = (raw, inspect_stl(raw)["triangles"])
        raw, count = originals[asset_id]
        triangles += count
        if triangles > face_limit:
            raise ValueError("The active plate exceeds the current slicing geometry budget." if queued
                             else "The Cura preview plate exceeds 100,000 triangles.")
        # Geometry has no settings channel. Accepted per-model overrides
        # go separately to Cura, in exactly this same order.
        if fields:
            row = {key: value for key, value in row.items() if key != "process_overrides"}
        sources.append((row, raw))
    validate_plate_collisions(sources)
    width, depth = bed["size_mm"]
    return tuple(build_placed_stl([source], bed_width=width, bed_depth=depth) for source in sources)


def _brush_swatch_tools(entries, paint):
    used = {region["slot"] for region in paint["regions"]}
    if not isinstance(entries, list) or len(entries) != len(used) or len(entries) > 64:
        raise ValueError("Assign every painted swatch to an explicit Cura tool.")
    result = {}
    for row in entries:
        if (not isinstance(row, dict) or set(row) != {"slot", "tool"}
                or type(row["slot"]) is not int or row["slot"] not in used or row["slot"] in result
                or type(row["tool"]) is not int or row["tool"] not in (0, 1)):
            raise ValueError("Assign each used Cura swatch once, to T0 or T1.")
        result[row["slot"]] = row["tool"]
    if 1 not in result.values():
        raise ValueError("Paint a region assigned to Cura T1. T0 prints the unpainted base.")
    return result


def _prepared_brush(user, items, bed, intent, *, colour=False, _allow_colour_only=False,
                    _support_companion=False, _seam_auto_supports=False):
    from .slicer_api import _draft_plate_settings, _uuid
    from .slicer_cura_brush_regions import prepare_cura_brush_model
    from .slicer_paint_assets import PAINT_FIELDS, expand_painted_item
    from .slicer_plate_3mf import MAX_SOURCE_TOTAL
    from .slicer_resource_budget import input_model_budget, source_input_budget

    if colour and isinstance(items, list) and len(items) > 1:
        if (len(items) > _colour_model_limit(bed) or not isinstance(intent, dict)
                or set(intent) != {"mode", "auto_supports", "swatches"}
                or intent["mode"] not in ("colour", "colour+support") or type(intent["auto_supports"]) is not bool
                or (intent["mode"] == "colour" and intent["auto_supports"])
                or (intent["mode"] == "colour+support"
                    and len(items) > _colour_support_model_limit(bed))
                or not isinstance(intent["swatches"], list) or len(intent["swatches"]) != len(items)
                or any(not isinstance(item, dict) for item in items)):
            raise ValueError("This Cura printer needs a qualified colour-painted plate with explicit swatch routing.")
        ids = [_uuid(row.get("instance_id")) for row in items]
        routes = {}
        for row in intent["swatches"]:
            if not isinstance(row, dict) or set(row) != {"instance_id", "swatches"}:
                raise ValueError("Choose a swatch assignment for each colour-painted model.")
            route_id = _uuid(row["instance_id"])
            if route_id in routes:
                raise ValueError("Assign each colour-painted instance once.")
            routes[route_id] = row["swatches"]
        if len(set(ids)) != len(items) or set(ids) != set(routes):
            raise ValueError("Cura swatches must match the colour-painted instances.")
        prepared = []
        allow_colour_only = intent["mode"] == "colour+support" and bed.get("mixed_model_colour_support") is True
        allow_support_companion = (intent["mode"] == "colour+support"
                                   and bed.get("colour_support_companions") is True)
        remaining_bytes, remaining_faces = input_model_budget(), MAX_CURA_BRUSH_FACES
        for item, ident in zip(items, ids, strict=True):
            if routes[ident] == [] and bed.get("colour_plain_companions") is True:
                # An empty swatch route never grants permission to discard paint.
                expanded = expand_painted_item(user, item) if allow_support_companion else item
                support = expanded.get("support_paint")
                if allow_support_companion and isinstance(support, dict) and support.get("regions"):
                    (mesh,), (uv, png, mode, _) = _prepared_brush(user, [expanded], bed, {
                        "mode": "support", "auto_supports": intent["auto_supports"],
                    }, _support_companion=True)
                else:
                    mesh, = _prepared_models(user, [item], bed, dual=True)
                    uv, png, mode = None, None, None
            else:
                (mesh,), (uv, png, mode, _) = _prepared_brush(user, [item], bed, {
                    "mode": intent["mode"], "auto_supports": intent["auto_supports"], "swatches": routes[ident],
                }, colour=True, _allow_colour_only=allow_colour_only)
            remaining_bytes -= len(mesh) + len(uv or b"") + len(png or b"")
            remaining_faces -= (len(mesh) - 84) // 50  # Canonical baked binary STL.
            if remaining_bytes < 0 or remaining_faces < 0:
                raise ValueError("The prepared Cura colour plate exceeds its shared geometry budget.")
            prepared.append((mesh, uv, png, mode))
        if not any(mode and mode.startswith("extruder") for _, _, _, mode in prepared):
            raise ValueError("Choose at least one model with a Cura colour paint mask.")
        if intent["mode"] == "colour+support" and not any(
                mode in ("support", "extruder+support") for _, _, _, mode in prepared):
            raise ValueError("Choose at least one model with a support paint mask.")
        return (tuple(mesh for mesh, _, _, _ in prepared),
                (tuple(uv for _, uv, _, _ in prepared), tuple(png for _, _, png, _ in prepared),
                 intent["mode"].replace("colour", "extruder"), intent["auto_supports"],
                 tuple(bool(mode and mode.startswith("extruder")) for _, _, _, mode in prepared)))

    if not colour and isinstance(items, list) and len(items) > 1:
        limit = bed.get("multi_model_brush_limit", 0)
        legacy = limit == 0 and bed.get("two_model_brush") is True
        if (not isinstance(intent, dict) or set(intent) != {"mode", "auto_supports"}
                or intent["mode"] not in ("seam", "support", "seam+support")
                or type(intent["auto_supports"]) is not bool
                or (intent["mode"] == "seam" and intent["auto_supports"])
                or not 2 <= len(items) <= (2 if legacy else limit)):
            raise ValueError("This Cura printer only accepts qualified seam and support model plates.")
        if any(not isinstance(row, dict) for row in items) or len({
                _uuid(row.get("instance_id")) for row in items}) != len(items):
            raise ValueError("Cura brushes must refer to distinct model instances.")
        prepared, modes, slots = [], set(), set()
        remaining = input_model_budget()
        for row in items:
            expanded = expand_painted_item(user, row)
            if expanded.get("material_slot"):
                slot = expanded["material_slot"]
                if not isinstance(slot, dict) or not isinstance(slot.get("slot_id"), str):
                    raise ValueError("Invalid Cura preview material assignment.")
                slots.add(slot["slot_id"])
                if len(slots) > 1:
                    raise ValueError("Cura preview supports only one material across the plate.")
            active = [mode for mode in ("seam", "support")
                      if isinstance(expanded.get(mode + "_paint"), dict)
                      and expanded[mode + "_paint"].get("regions")]
            if legacy and len(active) != 1:
                raise ValueError("Use one seam or support brush on each of the two models.")
            if not active:
                mesh, = _prepared_models(user, [expanded], bed)
                prepared.append((mesh, None, None))
                remaining -= len(mesh)
            else:
                modes.update(active)
                (mesh,), (uv, png, _, _) = _prepared_brush(user, [expanded], bed, {
                    "mode": "+".join(active),
                    "auto_supports": "support" in active and intent["auto_supports"],
                })
                prepared.append((mesh, uv, png))
                remaining -= len(mesh) + len(uv) + len(png)
            if remaining < 0:
                raise ValueError("The prepared Cura painted plate exceeds its shared geometry budget.")
        if "+".join(sorted(modes)) != intent["mode"]:
            raise ValueError("Cura brush selection does not match the painted models.")
        # A null atlas keeps unpainted companions in model order; it never
        # causes another object's sidecar to shift onto that mesh.
        return (tuple(mesh for mesh, _, _ in prepared),
                (tuple(uv for _, uv, _ in prepared), tuple(png for _, _, png in prepared),
                 intent["mode"], intent["auto_supports"]))

    fields = {"mode", "auto_supports", "swatches"} if colour else {"mode", "auto_supports"}
    if (not isinstance(intent, dict) or set(intent) != fields
            or type(intent["auto_supports"]) is not bool or not isinstance(items, list)
            or len(items) != 1 or not isinstance(items[0], dict)):
        raise ValueError("Cura painting requires one model and a qualified brush.")
    mode = intent["mode"]
    if colour:
        if (mode not in ("colour", "colour+support") or bed.get("colour_brush") is not True
                or (intent["auto_supports"] and mode != "colour+support")
                or (mode == "colour+support" and bed.get("colour_support") is not True)):
            raise ValueError("This combination of Cura brushes is not qualified on the selected printer.")
    else:
        qualified_modes = (("support",) if _support_companion and bed.get("colour_support_companions") is True
                           else bed.get("brush_modes", ()))
        if (mode not in ("seam", "support", "seam+support")
                or any(part not in qualified_modes for part in mode.split("+"))
                or (intent["auto_supports"] and mode == "seam" and not _seam_auto_supports)):
            raise ValueError("Cura preview needs qualified seam and/or support painting.")
    row = items[0]
    asset = FileAsset.objects.filter(pk=_uuid(row.get("asset_id")), owner=user,
                                     category="mesh", name__iendswith=".stl").first()
    if not asset or not asset.file:
        raise ValueError("Select an STL saved in your MakerVault Files for Cura support, seam or colour painting.")
    try:
        source_size = asset.file.size
    except FileNotFoundError:
        raise ValueError("MakerVault cannot find the saved STL. Add the original STL again before slicing.") from None
    if not source_size:
        raise ValueError("The saved STL is empty. Add the original STL again before slicing.")
    # The original STL is never sent to Cura's painted wire endpoint. Limit
    # the source like other engines, then keep the existing bounded baked mesh
    # and sidecar checks after decoding, clipping and placement.
    if source_size > MAX_SOURCE_TOTAL:
        raise ValueError("The original STL exceeds MakerVault’s 128 MiB source file limit.")
    source_limit = min(input_model_budget(), source_input_budget(upper_cap=MAX_SOURCE_TOTAL))
    if source_size > source_limit:
        raise ValueError("The original STL exceeds the current slicing memory budget.")
    row = expand_painted_item(user, row)
    if _allow_colour_only:
        # Classify the owned paint data, not a client-provided per-model mode.
        # A legacy or malformed support annotation still fails validation.
        support = row.get("support_paint")
        if support is None or (isinstance(support, dict)
                               and not any(support.get(key) for key in ("regions", "faces", "bands"))):
            mode = "colour"
    if any(row.get(key) for key in ("process_overrides", "modifier_volumes", "z_mm")):
        raise ValueError("Cura brush preview does not mix painted models with modifiers or object overrides.")
    paint_fields = {part + "_paint" for part in mode.split("+")}
    row = dict(row)
    for name in PAINT_FIELDS:
        annotation = row.get(name)
        if annotation is not None and not isinstance(annotation, dict):
            raise ValueError("Invalid Cura brush annotation.")
        active = annotation and any(annotation.get(key) for key in ("regions", "faces", "bands"))
        if name not in paint_fields:
            if active:
                raise ValueError("Cura preview does not combine different brush modes.")
            row.pop(name, None)
        elif not active or not annotation.get("regions"):
            raise ValueError("Cura needs saved surface brush regions, not a legacy face mask.")
    checked, = _draft_plate_settings(user, asset, {"plate_objects": [row]})["plate_objects"]
    width, depth = bed["size_mm"]
    source = _read_owned_file(asset, user.id, source_limit, "Cura painted STL")
    route = _brush_swatch_tools(intent["swatches"], checked["colour_paint"]) if colour else None
    prepared = prepare_cura_brush_model(checked, source, bed_width=width, bed_depth=depth,
                                        tool_count=2 if colour or _support_companion else 1, base_tool=0, colour_tool_indices=route)
    return ((prepared.stl,), (prepared.uv, prepared.png, mode.replace("colour", "extruder") if colour else mode,
                             intent["auto_supports"] if mode != "colour" else False))


def _colour_model_limit(bed):
    if bed.get("colour_pair") is not True:
        return 1
    return bed.get("multi_model_colour_limit", 2)


def _colour_support_model_limit(bed):
    if bed.get("colour_pair_support") is not True:
        return 1
    return bed.get("multi_model_colour_support_limit", 2)


def _check_cura_colour_brush_options(selection, bed, mode, *, model_count=1):
    if model_count > 1 and (model_count > _colour_model_limit(bed) or mode not in ("colour", "colour+support")
                             or selection["material"] != selection["material_2"]):
        raise ValueError("Multiple Cura colour-painted models need the same signed material on both tools.")
    if mode == "colour+support":
        tower_cap = "colour_pair_support_tower" if model_count > 1 else "colour_support_tower"
    else:
        tower_cap = "colour_pair_tower" if model_count > 1 else "colour_tower"
    if "prime_tower" in selection and (
            bed.get("tower_width_mm") != CURA_TOWER_FOOTPRINT_MM or bed.get(tower_cap) is not True):
        raise ValueError("This Cura colour brush configuration does not qualify for a prime tower.")
    if mode == "colour+support" and model_count > 1 and (
            model_count > _colour_support_model_limit(bed)):
        raise ValueError("This signed Cura printer does not qualify for this many models with colour and support paint.")
    if mode == "colour+support" and selection["material"] != selection["material_2"]:
        raise ValueError("Cura colour and support paint need the same signed material on both tools.")


def _ordered_tool_assignments(items, assignments, *, require_both=False, standby=False):
    if (not isinstance(items, list) or not 1 <= len(items) <= MAX_PLATE_MODELS or not isinstance(assignments, list)
            or len(assignments) != len(items) or any(not isinstance(row, dict)
                                           or set(row) != {"instance_id", "tool"} for row in assignments)):
        raise ValueError("Choose 1–12 models and give each a Cura tool assignment.")
    try:
        ids = [str(uuid.UUID(row["instance_id"])) for row in items]
        mapped = {str(uuid.UUID(row["instance_id"])): row["tool"] for row in assignments}
        if len(set(ids)) != len(items) or set(ids) != set(mapped):
            raise ValueError("Tool assignments no longer match the active Cura plate.")
        return dual_model_tools([mapped[model] for model in ids], require_both=require_both, standby=standby)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("Invalid Cura model tool assignment.") from exc


def _apply_dual_preview_evidence(preview, data, tools):
    evidence = data.get("placed_tool_evidence")
    offsets = data.get("placed_tool_offsets")
    if (not isinstance(evidence, list) or len(evidence) != len(tools)
            or not isinstance(offsets, list) or len(offsets) != 2
            or any(not isinstance(row, dict) or row.get("tool") != tools[i]
                   or type(row.get("tool")) is not int
                   or type(row.get("outer_wall_moves")) is not int or row["outer_wall_moves"] < 3
                   for i, row in enumerate(evidence))):
        raise ValueError("Cura preview lacks independently checked tool routing.")
    _normalize_cura_tool_offsets(preview, offsets)
    preview["cura_tool_evidence"] = evidence


def _normalize_cura_tool_offsets(preview, offsets):
    from .slicer_cura_library_preview import orient_layer, validate_tool_offsets

    # The same transform serves an immediate preview and a later Library
    # reopen. Native carriage-coordinate G-code is never modified.
    oriented = orient_layer(preview, validate_tool_offsets(offsets))
    preview["segments"] = oriented["segments"]


class CuraPlateRejected(ValueError):
    pass


def _preview_on_worker(selection, receipt, raw, *, cutters=(), infill=None, brush=None,
                       expected_nozzle=None, plate_controls=None, model_adhesion=None, object_walls=None, object_infill=None, object_support=None, object_fuzzy=None, object_shells=None, support_cutter_mode=None, _return_gcode=False):
    # Require the exact paired worker image, the same configuration boundary
    # as native production jobs. The preview is not an active engine approval.
    image, digest = approved_worker_image()
    if (not isinstance(digest, str) or not digest.startswith("sha256:")
            or not SHA256.fullmatch(digest[7:])
            or not (image == digest or (image.endswith("@" + digest) and image.count("@") == 1))):
        raise ValueError("The Cura preview worker lacks an image approval.")
    url, token = worker_settings()
    placed = isinstance(raw, tuple)
    nozzle = "variant_path" in selection or "variant_quality_path" in selection
    nozzle_support_cutter = (nozzle and bool(cutters) and brush is not None and brush[2] == "support" and type(brush[3]) is bool
                             and len(cutters) == 1 and infill is None and plate_controls is None
                             and model_adhesion is None)
    if nozzle:
        selection = preview_nozzle_recipe(selection)
        if not placed or not 1 <= len(raw) <= MAX_CURA_NOZZLE_MODELS or (cutters and not nozzle_support_cutter) or infill is not None:
            raise ValueError("Choose up to two plain models or one with seam or support paint for the signed Cura nozzle.")
        if brush is not None:
            validate_nozzle_brush_intent({"mode": brush[2], "auto_supports": brush[3]}, len(raw))
        preview_nozzle_provenance(selection, expected_nozzle)
        if expected_nozzle.get("plain_only") and (brush is not None or plate_controls is not None or model_adhesion is not None
                                                  or any(v is not None for v in (object_walls, object_infill, object_support, object_fuzzy, object_shells))):
            raise ValueError("This signed Cura nozzle qualifies for plain slicing with default native adhesion.")
    elif expected_nozzle is not None:
        raise ValueError("Missing signed Cura nozzle recipe.")
    manual_support_scope = None
    if plate_controls is not None:
        if not nozzle:
            raise ValueError("Cura plate controls require one signed nozzle model.")
        if brush is not None:
            if (model_adhesion is not None or cutters or infill is not None or any(v is not None for v in
                    (object_walls, object_infill, object_support, object_fuzzy, object_shells))):
                raise ValueError("Cura manual support paint does not mix with other plate edits.")
            from .slicer_cura_brush_sidecars import validate_manual_support_atlas

            try:
                manual_support_scope = nozzle_manual_support_scope(
                    plate_controls, len(raw), mode=brush[2], automatic=brush[3])
                validate_manual_support_atlas(raw[0], *brush[:2])
            except ValueError as exc:
                raise CuraPlateRejected(str(exc)) from exc
        else:
            plate_controls = validate_nozzle_plate_controls(plate_controls, len(raw))
    if model_adhesion is not None:
        if not nozzle or brush is None:
            raise ValueError("Cura model adhesion requires an exact signed nozzle and qualified paint.")
        model_adhesion = validate_nozzle_brush_adhesion(model_adhesion)
    dual = "tools" in selection
    if dual and not placed:
        raise ValueError("Dual-tool Cura preview requires prepared models.")
    if any(v is not None for v in (object_walls, object_infill, object_support, object_fuzzy, object_shells)):
        if not placed or dual or brush is not None or cutters or infill is not None:
            raise ValueError("Cura whole-object controls require an otherwise plain single-tool plate.")
        if object_walls is not None:
            object_walls = validate_object_walls(object_walls, len(raw))
        if object_infill is not None:
            if not nozzle:
                raise ValueError("Cura object infill requires a qualified explicit signed nozzle.")
            object_infill = validate_object_infill(object_infill, len(raw))
    if object_shells is not None:
        if not nozzle:
            raise ValueError("Cura object shells require a qualified explicit signed nozzle.")
        object_shells = validate_object_shells(object_shells, len(raw))
    if object_fuzzy is not None:
        if not nozzle:
            raise ValueError("Cura object fuzzy skin requires a qualified explicit signed nozzle.")
        object_fuzzy = validate_object_fuzzy(object_fuzzy, len(raw))
    if object_support is not None:
        if not nozzle:
            raise ValueError("Cura object supports require a qualified explicit signed nozzle.")
        object_support = validate_object_support(object_support, len(raw))
    if cutters and (not placed or dual or len(raw) != 1 or not 1 <= len(cutters) <= MAX_CURA_CUTTERS):
        raise ValueError("Cura negative cutters require one model in the prepared preview.")
    if infill is not None and (not placed or dual or len(raw) != 1):
        raise ValueError("Cura infill modifiers require one prepared single-tool model.")
    colour = brush is not None and brush[2].startswith("extruder")
    brush_infill = brush is not None and infill is not None
    multi_brush = brush is not None and isinstance(brush[0], tuple)
    colour_pair = multi_brush and colour
    if colour_pair and (not placed or not 2 <= len(raw) <= MAX_PLATE_MODELS
                        or not (brush[2:4] == ("extruder", False) or (
                            brush[2] == "extruder+support" and type(brush[3]) is bool))
                        or selection.get("material") != selection.get("material_2")):
        raise ValueError("This multi-model Cura colour configuration is not qualified.")
    if multi_brush and (not placed or not 2 <= len(raw) <= MAX_PLATE_MODELS
                     or len(brush[0]) != len(raw) or len(brush[1]) != len(raw)
                     or not (colour_pair or brush[2] in ("seam", "support", "seam+support"))
                     or (brush[2] == "seam" and brush[3]) or cutters or infill is not None
                     or ("prime_tower" in selection and not colour_pair) or dual
                     or ("material_2" in selection and not colour_pair)):
        raise ValueError("This Cura multi-model painting combination is not qualified.")
    if brush is not None and (not placed or dual or (len(raw) != 1 and not multi_brush)
                              or (cutters and not (
                                  (brush[2] == "seam" and not brush[3] and not nozzle)
                                  or (brush[2] == "support" and len(cutters) == 1 and infill is None
                                      and (not nozzle or nozzle_support_cutter))))
                              or colour != ("material_2" in selection)
                              or (brush_infill and (brush[2] not in INFILL_BRUSH_SCOPES
                                                    or (brush[2] == "seam" and brush[3])))):
        raise ValueError("This Cura brush and modifier combination is not qualified.")
    support_cut = bool(brush is not None and brush[2] == "support" and cutters)
    if support_cut:
        if (support_cutter_mode not in SUPPORT_CUTTER_WIRE_SCOPES
                or brush[3] != (support_cutter_mode != "support")):
            raise ValueError("The Cura support cutter has no validated atlas scope.")
    elif support_cutter_mode is not None:
        raise ValueError("Missing Cura support paint and cutter.")
    scope = (SUPPORT_CUTTER_WIRE_SCOPES[support_cutter_mode][nozzle] if support_cut else
             NOZZLE_OBJECT_FUZZY_SCOPE if object_fuzzy is not None else
             NOZZLE_OBJECT_SUPPORT_SCOPE if object_support is not None else
             manual_support_scope if manual_support_scope is not None else
             NOZZLE_CONTROLS_SCOPE if plate_controls is not None else
             NOZZLE_OBJECT_INFILL_SCOPE if object_infill is not None else
             (NOZZLE_OBJECT_WALL_SCOPE if nozzle else OBJECT_WALL_SCOPE) if object_walls is not None else
             NOZZLE_BRUSH_ADHESION_SCOPES[brush[2]] if model_adhesion is not None else NOZZLE_BRUSH_SCOPES[brush[2]] if nozzle and brush is not None else NOZZLE_PLACED_SCOPE if nozzle else COLOUR_PAIR_PLACED_SCOPE if colour_pair else MULTI_MODEL_BRUSH_SCOPE if multi_brush else SEAM_MIXED_PLACED_SCOPE if brush_infill and cutters
             else SEAM_CUTTER_PLACED_SCOPE if brush is not None and cutters
             else INFILL_BRUSH_SCOPES[brush[2]] if brush_infill
             else COLOUR_PLACED_SCOPE if colour else BRUSH_PLACED_SCOPE if brush is not None
             else MIXED_VOLUME_PLACED_SCOPE if cutters and infill is not None
             else CUTTER_PLACED_SCOPE if cutters
             else INFILL_PLACED_SCOPE if infill is not None
             else DUAL_PLACED_SCOPE if dual else PLACED_SCOPE if placed else PREVIEW_SCOPE)
    extra = tuple(cutters)
    if infill is not None:
        extra += (infill[0],)
    pairs = tuple(zip(brush[0], brush[1], strict=True)) if multi_brush else (brush[:2],) if brush else ()
    for uv, png in pairs:
        if multi_brush and uv is None and png is None:
            continue
        if not 0 < len(uv) <= MAX_CURA_BRUSH_UV or not 0 < len(png) <= MAX_CURA_BRUSH_PNG:
            raise ValueError("The Cura brush preview exceeds its sidecar budget.")
        extra += (uv, png)
    model_budget, output_budget, response_budget = MAX_MODEL_BYTES, MAX_GCODE_BYTES, MAX_RESPONSE_BYTES
    if _return_gcode:
        if not placed:
            raise ValueError("A queued slice requires a prepared plate.")
        from .slicer_resource_budget import gcode_transport_budget, input_model_budget
        model_budget = input_model_budget()
        output_budget = gcode_transport_budget()
        response_budget = 4 * ((output_budget + 2) // 3) + CURA_JOB_WIRE_OVERHEAD
    if placed and (not 1 <= len(raw) <= MAX_PLATE_MODELS or sum(map(len, (*raw, *extra))) > model_budget):
        raise ValueError("The prepared plate exceeds the current slicing geometry budget.")
    files = ({"models": [base64.b64encode(item).decode("ascii") for item in raw]}
             if placed else {"model": base64.b64encode(raw).decode("ascii")})
    if cutters:
        files["cutters"] = [base64.b64encode(cutter).decode("ascii") for cutter in cutters]
    if infill is not None:
        files["infill"] = {"model": base64.b64encode(infill[0]).decode("ascii"), "density": infill[1]}
    if multi_brush:
        files["model_brushes"] = [{"uv": base64.b64encode(uv).decode("ascii"),
                                 "png": base64.b64encode(png).decode("ascii")} if uv is not None else None
                                for uv, png in pairs]
        files["auto_supports"] = brush[3]
    elif brush is not None:
        files["brush"] = {"uv": base64.b64encode(brush[0]).decode("ascii"),
                          "png": base64.b64encode(brush[1]).decode("ascii"),
                          **({"auto_supports": brush[3]} if "support" in brush[2] or not colour else {})}
    payload = dict(selection, scope=scope, receipt=receipt, **files)
    if object_shells is not None:
        payload["object_shells"] = object_shells
    if object_fuzzy is not None:
        payload["object_fuzzy"] = object_fuzzy
    if object_support is not None:
        payload["object_support"] = object_support
    if object_infill is not None:
        payload["object_infill"] = object_infill
    if object_walls is not None:
        payload["object_walls"] = object_walls
    if plate_controls is not None:
        payload["plate_controls"] = plate_controls
    if model_adhesion is not None:
        payload["model_adhesion"] = model_adhesion
    with _session() as session, session.post(
            url + PREVIEW_PATH, json=payload, headers={
                "Authorization": "Bearer " + token, **({CURA_JOB_HEADER: "1"} if _return_gcode else {}),
            }, timeout=(3, 360 if _return_gcode else 85), allow_redirects=False, stream=True) as response:
        if _return_gcode and response.status_code == 413:
            raise ValueError("The active plate exceeds the slicer worker’s current input budget.")
        if response.status_code not in (200, 422):
            raise ValueError("The worker could not build this Cura preview.")
        response_limit = response_budget if response.status_code == 200 else 4096
        result = bytearray()
        for chunk in response.iter_content(65536):
            if len(result) + len(chunk) > response_limit:
                raise ValueError("Oversized Cura preview response.")
            result.extend(chunk)
    data = json.loads(result)
    if response.status_code == 422:
        if isinstance(data, dict) and data.get("reason") == "cura-filament-diameter":
            raise CuraPlateRejected("Choose a Cura filament profile with the diameter required by the selected printer. This is separate from the nozzle size.")
        if isinstance(data, dict) and data.get("reason") == "cura-plate-process-profile":
            raise CuraPlateRejected("This signed Cura profile has not qualified for custom plate process settings. Use the profile defaults or another signed recipe.")
        if isinstance(data, dict) and data.get("reason") == "cura-exterior-surface-profile":
            raise CuraPlateRejected("This signed Cura profile has not qualified for exterior surface patterns. Choose Profile default or another signed recipe.")
        if isinstance(data, dict) and data.get("reason") == "cura-infill-pattern-profile":
            raise CuraPlateRejected("This signed Cura profile has not qualified for sparse infill patterns. Choose Profile default or another signed recipe.")
        if isinstance(data, dict) and data.get("reason") == "cura-seam-profile":
            raise CuraPlateRejected("This signed Cura profile has not qualified for seam position. Choose Profile default or another signed recipe.")
        if isinstance(data, dict) and data.get("reason") == "cura-ironing-profile":
            raise CuraPlateRejected("This signed Cura profile has not qualified for top-surface ironing. Turn off ironing or choose another signed recipe.")
        if isinstance(data, dict) and data.get("reason") == "cura-tree-profile":
            raise CuraPlateRejected("This signed Cura profile has not qualified for tree supports. Choose Normal supports or another signed recipe.")
        if isinstance(data, dict) and data.get("reason") == "cura-adaptive-profile":
            raise CuraPlateRejected("Automatic adaptive layers need a qualified Cura profile with room to vary its layer height. Choose another signed quality or turn adaptive layers off.")
        if isinstance(data, dict) and data.get("reason") == "cura-spiral-path":
            raise CuraPlateRejected("Cura could not make one continuous vase wall. Try a model with one contour per layer or turn Spiral vase off.")
        if isinstance(data, dict) and data.get("reason") == "cura-output-budget":
            raise CuraPlateRejected("This Cura slice exceeds the output size limit. Try fewer models per plate.")
        if cutters and infill is not None and isinstance(data, dict) and data.get("reason") == "cura-volume-placement":
            raise CuraPlateRejected(
                "Keep every Cura cutter and infill modifier inside the bed and overlapping the model. "
                "The cutters must leave printable geometry."
            )
        if cutters and isinstance(data, dict) and data.get("reason") == "cura-volume-placement":
            raise CuraPlateRejected("Keep each negative cutter inside the bed, overlapping but not covering the whole model.")
        if infill is not None and isinstance(data, dict) and data.get("reason") == "cura-volume-placement":
            raise CuraPlateRejected("Keep the infill modifier inside the bed and overlapping the model.")
        if placed and isinstance(data, dict) and data.get("reason") == "cura-standby-profile":
            raise CuraPlateRejected("Cura standby requires independently heated tools and cannot exceed either selected tool's signed print temperature.")
        if placed and isinstance(data, dict) and data.get("reason") == "cura-tower-deposition":
            raise CuraPlateRejected("Cura could not deposit the prime tower with both tools. "
                                    "Try a lower minimum volume or change the tool assignments.")
        if placed and isinstance(data, dict) and data.get("reason") == "cura-tower-placement":
            raise CuraPlateRejected("Move the Cura prime tower clear of models and excluded bed edges.")
        if placed and isinstance(data, dict) and data.get("reason") == "cura-plate-placement":
            if nozzle:
                raise CuraPlateRejected("Keep the model, Cura adhesion and any supports inside the build volume and clear of exclusion zones.")
            raise CuraPlateRejected("Move the models within Cura’s signed build volume and away from excluded bed edges.")
        raise ValueError("The worker could not build this Cura preview.")
    if (not isinstance(data, dict) or data.get("scope") != scope
            or data.get("preview_only") is not True or data.get("engine") != "cura"
            or data.get("receipt") != receipt
            or any(data.get(key) != value for key, value in selection.items())
            or not isinstance(data.get("gcode"), str)
            or len(data["gcode"]) > 4 * ((output_budget + 2) // 3)):
        raise ValueError("Invalid Cura preview result.")
    if nozzle and preview_nozzle_provenance(selection, data.get("nozzle")) != expected_nozzle:
        raise ValueError("The Cura worker returned a different signed nozzle recipe.")
    if object_shells is not None and validate_object_shells(data.get("object_shells"), len(raw)) != object_shells:
        raise ValueError("The Cura worker returned different whole-object shell counts.")
    if object_fuzzy is not None and validate_object_fuzzy(data.get("object_fuzzy"), len(raw)) != object_fuzzy:
        raise ValueError("The Cura worker returned a different object texture configuration.")
    if object_support is not None and validate_object_support(data.get("object_support"), len(raw)) != object_support:
        raise ValueError("The Cura worker returned a different object support configuration.")
    if object_infill is not None and validate_object_infill(data.get("object_infill"), len(raw)) != object_infill:
        raise ValueError("The Cura worker returned a different object infill configuration.")
    if object_walls is not None and validate_object_walls(data.get("object_walls"), len(raw)) != object_walls:
        raise ValueError("The Cura worker returned a different object wall configuration.")
    if (plate_controls is not None and validate_nozzle_plate_controls(data.get("plate_controls"), len(raw))
            != plate_controls):
        raise ValueError("The Cura worker did not confirm the requested plate controls.")
    if model_adhesion is not None and data.get("model_adhesion") != model_adhesion:
        raise ValueError("The Cura worker did not confirm the requested model adhesion.")
    gcode = base64.b64decode(data["gcode"], validate=True)
    if (not 0 < len(gcode) <= output_budget or b"\0" in gcode
            or hashlib.sha256(gcode).hexdigest() != data.get("gcode_sha256")):
        raise ValueError("Cura preview output integrity check failed.")
    preview = generated_preview(gcode.decode("utf-8", errors="strict"))
    material_estimates = validated_cura_material_estimates(data.get("material_estimates"))
    preview.update({key: value for key, value in material_estimates.items() if preview[key] is None})
    if "tool_standby" in selection:
        preview["cura_tool_standby"] = preview_tool_standby(data["tool_standby"])
    if object_shells is not None:
        preview["cura_object_shells"] = object_shells
    if object_fuzzy is not None:
        preview["cura_object_fuzzy"] = object_fuzzy
    if object_support is not None:
        preview["cura_object_support"] = object_support
    if object_infill is not None:
        preview["cura_object_infill"] = object_infill
    if object_walls is not None:
        preview["cura_object_walls"] = object_walls
    if plate_controls is not None:
        preview["cura_plate_controls"] = plate_controls
    if model_adhesion is not None:
        preview["cura_model_adhesion"] = model_adhesion
    if nozzle:
        preview["cura_nozzle"] = data["nozzle"]
        if len(raw) > 1:
            walls = data.get("nozzle_model_wall_moves")
            if (not isinstance(walls, list) or len(walls) != len(raw) or any(
                    type(count) is not int or not 3 <= count <= output_budget for count in walls)):
                raise ValueError("Cura did not confirm wall deposition on every prepared nozzle model.")
            preview["cura_nozzle_model_wall_moves"] = walls
    if cutters:
        count = data.get("negative_cutter_count")
        if type(count) is not int or count != len(cutters):
            raise ValueError("Cura preview did not confirm all of the requested cutters.")
        preview["cura_negative_cutter_count"] = count
    if infill is not None:
        density = data.get("infill_modifier_density")
        if type(density) not in (int, float) or density != infill[1]:
            raise ValueError("Cura preview did not confirm the requested infill modifier.")
        preview["cura_infill_modifier_density"] = density
    if brush is not None:
        modes = brush[2].split("+")
        if data.get("brush_modes") != modes:
            raise ValueError("Cura preview did not confirm all selected brushes.")
        preview["cura_brush_modes"] = modes
    if multi_brush:
        counts = data.get("painted_model_wall_moves")
        if not isinstance(counts, list) or len(counts) != len(raw) or any(
                type(count) is not int or not 3 <= count <= output_budget for count in counts):
            raise ValueError("Cura did not confirm wall deposition on every model of the painted plate.")
        preview["cura_painted_model_wall_moves"] = counts
    if colour_pair:
        per_model = data.get("painted_model_tool_wall_moves")
        expects_t1 = brush[4] if len(brush) > 4 else tuple(uv is not None for uv, _ in pairs)
        if (not isinstance(per_model, list) or len(per_model) != len(raw)
                or any(not isinstance(row, list) or len(row) != 2
                       or type(row[0]) is not int or not 3 <= row[0] <= output_budget
                       or type(row[1]) is not int
                       or not (3 <= row[1] <= output_budget if t1 else row[1] == 0)
                       for row, t1 in zip(per_model, expects_t1, strict=True))
                or [sum(row) for row in per_model] != counts
                or [sum(row[t] for row in per_model) for t in (0, 1)] != data.get("painted_tool_wall_moves")):
            raise ValueError("Cura did not verify the expected colour tools on every model.")
        preview["cura_painted_model_tool_wall_moves"] = per_model
    if colour:
        counts = data.get("painted_tool_wall_moves")
        if not isinstance(counts, list) or len(counts) != 2 or any(
                type(count) is not int or not 3 <= count <= output_budget for count in counts):
            raise ValueError("Cura preview did not verify model deposition on both tools.")
        _normalize_cura_tool_offsets(preview, data.get("placed_tool_offsets"))
        preview["cura_painted_tool_walls"] = counts
    if dual:
        _apply_dual_preview_evidence(preview, data, selection["tools"])
    if "prime_tower" in selection:
        counts = data.get("prime_tower_evidence")
        if (not isinstance(counts, list) or len(counts) != 2 or any(
                type(count) is not int or not 3 <= count <= output_budget for count in counts)):
            raise ValueError("Cura preview lacks verified prime tower deposition.")
        preview["cura_prime_tower_evidence"] = counts
    if _return_gcode:
        if not preview["segment_count"]:
            raise ValueError("Cura returned no printable paths.")
        return CuraQueuedGcode(gcode, data["placed_tool_offsets"] if dual or colour else None, material_estimates)
    return preview


@login_required
@require_POST
def cura_preview_placement(request):
    if not request.user.has_perm("core.add_fileasset"):
        return JsonResponse({"error": "You do not have permission to prepare slicing jobs."}, status=403)
    if not cura_workbench_enabled():
        return JsonResponse({"error": "Cura slicing is disabled."}, status=404)
    try:
        if request.content_type != "application/json" or len(request.body) > 2048:
            raise ValueError("Invalid Cura preview printer selection.")
        values = json.loads(request.body)
        if not isinstance(values, dict) or set(values) != {"version", "machine"}:
            raise ValueError("Invalid Cura preview printer selection.")
        identity = preview_machine(values["version"], values["machine"])
        receipt, bed = _approved_plate(identity)
    except (ValueError, OSError, TypeError, RecursionError):
        return JsonResponse({"error": "This signed Cura printer is not qualified for prepared-plate preview."}, status=422)
    from .slicer_cura_jobs import cura_queue_available

    if cura_queue_available(request.user, identity):
        bed = {**bed, "offline_queue_available": True}
    response = JsonResponse({"preview_only": True, "engine": "cura", **identity,
                             "source_receipt": receipt, "bed": bed})
    response["Cache-Control"] = "no-store"
    return response


@login_required
@require_POST
def cura_preview_nozzle_options(request):
    """Separate recognised catalogue matches from executable choices for the same signed receipt."""
    from .slicer_cura_jobs import cura_jobs_enabled

    if not request.user.has_perm("core.add_fileasset"):
        return JsonResponse({"error": "You do not have permission to prepare slicing jobs."}, status=403)
    if not cura_jobs_enabled():
        return JsonResponse({"error": "Cura nozzle selection is not enabled."}, status=404)
    try:
        if request.content_type != "application/json" or len(request.body) > 2048:
            raise ValueError("Invalid Cura nozzle option request.")
        value = json.loads(request.body)
        if (not isinstance(value, dict) or set(value) != NOZZLE_PROFILE_FIELDS | {"source_receipt"}
                or not isinstance(value["source_receipt"], str) or not SHA256.fullmatch(value["source_receipt"])):
            raise ValueError("Choose exact signed Cura profiles and their source.")
        recipe = preview_selection(*(value[key] for key in ("version", "machine", "quality", "material")))
        receipt = value["source_receipt"]
    except (ValueError, TypeError, RecursionError):
        return JsonResponse({"error": "Choose exact signed Cura profiles and their source."}, status=400)
    try:
        reply = installer_request("POST", "/cura-profiles",
                                  {"action": "nozzle-options", "engine": "cura", "receipt": receipt, **recipe})
        choices = reply.get("options")
        recognized = reply.get("catalogue_options", [])
        if (reply.get("engine") != "cura" or reply.get("status") != "preview_only"
                or reply.get("selection") != recipe or reply.get("source_receipt_sha256") != receipt
                or not isinstance(choices, list) or not isinstance(recognized, list)
                or len(choices) + len(recognized) > MAX_NOZZLE_OPTIONS):
            raise ValueError("Invalid installed Cura nozzle options.")
        seen = set()
        for choice in choices + recognized:
            required = {"variant_path", "variant_quality_path", "nozzle"}
            if (not isinstance(choice, dict) or not required.issubset(choice)
                    or choice.keys() - required - {"variant_name", "process_defaults"}):
                raise ValueError("Invalid installed Cura nozzle option.")
            if "process_defaults" in choice:
                if choice in recognized:
                    raise ValueError("Unverified Cura nozzle has process defaults.")
                checked_cura_process_defaults(choice["process_defaults"])
            if "variant_name" in choice and (not isinstance(choice["variant_name"], str)
                    or not 0 < len(choice["variant_name"]) <= 100 or not choice["variant_name"].isprintable()):
                raise ValueError("Invalid installed Cura nozzle option.")
            selection = preview_nozzle_selection(choice["variant_path"], choice["variant_quality_path"])
            preview_nozzle_provenance(selection, choice["nozzle"])
            if choice["variant_path"] in seen:
                raise ValueError("Duplicate installed Cura nozzle option.")
            seen.add(choice["variant_path"])
    except (ValueError, OSError, TypeError, RecursionError):
        response = JsonResponse({"error": "Could not verify nozzle options for the selected Cura source. "
                                           "Check the installed version and choose the profiles again."}, status=422)
    else:
        response = JsonResponse({"engine": "cura", "preview_only": True, "source_receipt": receipt,
                                 "selection": recipe, "nozzle_options": choices, "catalogue_nozzle_options": recognized})
    response["Cache-Control"] = "no-store"
    return response


@login_required
@require_POST
def cura_slice_preview(request):
    if not request.user.is_superuser:
        return JsonResponse({"error": "Administrator access required."}, status=403)
    if os.environ.get(PREVIEW_OPT_IN) != "1":
        return JsonResponse({"error": "Cura preview slicing is not enabled."}, status=404)
    try:
        if request.content_type != "application/json" or len(request.body) > 16 * 1024:
            raise ValueError("Invalid Cura preview input.")
        values = json.loads(request.body)
        fields = {"version", "machine", "quality", "material"}
        standby = isinstance(values, dict) and "tool_standby" in values
        if standby and ("material_2" not in values or "variant_path" in values
                        or not {"plate_objects", "source_receipt"} <= set(values)
                        or not isinstance(values["source_receipt"], str) or not SHA256.fullmatch(values["source_receipt"])):
            raise ValueError("Cura standby requires a prepared dual-tool plate and exact source receipt.")
        if not isinstance(values, dict) or (set(values) - ({"tool_standby", "source_receipt"} if standby else set())) not in (
                NOZZLE_RECIPE_FIELDS | {"plate_objects", "source_receipt"},
                NOZZLE_RECIPE_FIELDS | {"plate_objects", "source_receipt", "brush"},
                NOZZLE_RECIPE_FIELDS | {"plate_objects", "source_receipt", "brush", "negative_volumes"},
                NOZZLE_RECIPE_FIELDS | {"plate_objects", "source_receipt", "brush", "model_adhesion"},
                NOZZLE_RECIPE_FIELDS | {"plate_objects", "source_receipt", "plate_controls"},
                NOZZLE_RECIPE_FIELDS | {"plate_objects", "source_receipt", "brush", "plate_controls"},
                fields | {"asset_id"}, fields | {"plate_objects"},
                fields | {"plate_objects", "negative_volumes", "infill_volume"},
                fields | {"plate_objects", "negative_volumes"},
                fields | {"plate_objects", "infill_volume"}, fields | {"plate_objects", "brush"},
                fields | {"plate_objects", "brush", "infill_volume"},
                fields | {"plate_objects", "brush", "negative_volumes"},
                fields | {"plate_objects", "brush", "negative_volumes", "infill_volume"},
                fields | {"plate_objects", "brush", "material_2"},
                fields | {"plate_objects", "brush", "material_2", "prime_tower"},
                fields | {"plate_objects", "brush", "material_2", "infill_volume"},
                fields | {"plate_objects", "brush", "material_2", "prime_tower", "infill_volume"},
                fields | {"plate_objects", "material_2", "tool_assignments"},
                fields | {"plate_objects", "material_2", "tool_assignments", "prime_tower"}):
            raise ValueError("Invalid Cura preview input.")
        nozzle = "variant_path" in values
        if nozzle:
            if (not isinstance(values["source_receipt"], str) or not SHA256.fullmatch(values["source_receipt"])
                    or not isinstance(values["plate_objects"], list)
                    or not 1 <= len(values["plate_objects"]) <= MAX_CURA_NOZZLE_MODELS):
                raise ValueError("The signed Cura nozzle preview requires up to two prepared models and its exact source.")
            if "brush" in values:
                validate_nozzle_brush_intent(values["brush"], len(values["plate_objects"]))
            if "model_adhesion" in values:
                validate_nozzle_brush_adhesion(values["model_adhesion"])
            selection = preview_nozzle_recipe({key: values[key] for key in NOZZLE_RECIPE_FIELDS})
        asset_id = uuid.UUID(values["asset_id"]) if "asset_id" in values else None
        colour = "material_2" in values and "brush" in values
        dual = "material_2" in values and not colour
        if (dual or colour) and values["material_2"] is None:
            raise ValueError("Choose a second signed Cura material.")
        if not nozzle:
            selection = preview_selection(*(values[key] for key in ("version", "machine", "quality", "material")),
                                          material_2=values.get("material_2"))
    except (ValueError, TypeError, AttributeError, RecursionError):
        return JsonResponse({"error": "Select a saved STL and exact official Cura profiles."}, status=400)
    bed, modifiers, brush = None, {}, None
    try:
        if asset_id is None:
            receipt, bed = _approved_plate({key: selection[key] for key in ("version", "machine")})
            try:
                if bed.get("tools", 1) != (2 if dual or colour else 1):
                    raise ValueError("Choose the material count supported by the signed Cura configuration.")
                if nozzle:
                    if receipt != values["source_receipt"]:
                        raise ValueError("The signed Cura source changed. Choose the version and profiles again.")
                    approved = _approved_nozzle(selection, receipt)
                    if approved.get("plain_only") and {"brush", "plate_controls", "model_adhesion"}.intersection(values):
                        raise ValueError("This signed Cura nozzle qualifies for plain slicing with default native adhesion.")
                    modifiers["expected_nozzle"] = approved
                    if "plate_controls" in values:
                        modifiers["plate_controls"] = validate_nozzle_plate_controls(
                            values["plate_controls"], len(values["plate_objects"]),
                        )
                if "model_adhesion" in values:
                    modifiers["model_adhesion"] = values["model_adhesion"]
                if standby:
                    if values["source_receipt"] != receipt or bed.get("tool_standby") is not True:
                        raise ValueError("This selection does not qualify for signed Cura standby.")
                    selection["tool_standby"] = preview_tool_standby(values["tool_standby"])
                if dual:
                    selection["tools"] = _ordered_tool_assignments(
                        values["plate_objects"], values["tool_assignments"], require_both="prime_tower" in values, standby=standby,
                    )
                if "prime_tower" in values:
                    if bed.get("tower_width_mm") != CURA_TOWER_FOOTPRINT_MM:
                        raise ValueError("This Cura printer or brush combination does not qualify for a prime tower.")
                    selection["prime_tower"] = preview_tower_position(values["prime_tower"])
                if "brush" in values:
                    if colour and "infill_volume" in values:
                        raise ValueError(COLOUR_INFILL_UNQUALIFIED)
                    if "negative_volumes" in values:
                        paint = values["brush"]
                        mode = paint.get("mode") if isinstance(paint, dict) else None
                        mixed = "infill_volume" in values
                        if not ((mode == "seam" and not nozzle and bed.get(
                                "seam_cutters_infill" if mixed else "seam_cutters") is True) or (
                                mode == "support" and not mixed
                                and ((paint.get("auto_supports") is False and bed.get("manual_support_cutter") is True)
                                     or (paint.get("auto_supports") is True
                                         and any(bed.get(key) is True for key in (
                                             "auto_blocker_cutter", "auto_enforcer_cutter")))))):
                            raise ValueError("This Cura profile does not qualify the paint and negative cutter combination.")
                    if "infill_volume" in values and (
                            not isinstance(values["brush"], dict)
                            or not infill_brush_qualified(bed, values["brush"].get("mode"))):
                        raise ValueError("This Cura profile does not qualify this brush with an infill modifier.")
                    raw, brush = _prepared_brush(
                        request.user, values["plate_objects"], bed, values["brush"], colour=colour,
                        _seam_auto_supports=nozzle,
                    )
                    if colour:
                        _check_cura_colour_brush_options(selection, bed, values["brush"]["mode"],
                                                       model_count=len(values["plate_objects"]))
                else:
                    object_controls = (bed.get("object_walls") is True and not dual
                                       and not {"negative_volumes", "infill_volume"} & values.keys()
                                       and not (modifiers.get("expected_nozzle") or {}).get("plain_only"))
                    process_settings = object_process_settings(values["plate_objects"], walls=object_controls,
                                                               infill=object_controls and nozzle,
                                                               support=object_controls and nozzle,
                                                               fuzzy=object_controls and nozzle, shells=object_controls and nozzle)
                    if (modifiers.get("plate_controls") or {}).get("spiral_vase") and process_settings:
                        raise ValueError("Cura Spiral vase cannot override explicit whole-object process choices.")
                    raw = _prepared_models(request.user, values["plate_objects"], bed, dual=dual, **process_settings)
                    modifiers.update(process_settings)
                if "negative_volumes" in values or "infill_volume" in values:
                    from .slicer_cura_negative import prepare_cura_volumes, qualify_support_cutter
                    negative = values.get("negative_volumes", [])
                    if not isinstance(negative, list) or ("negative_volumes" in values and not negative):
                        raise ValueError("Select one or two Cura negative cutters.")
                    if any(not isinstance(row, dict) or row.get("kind") != "negative" for row in negative):
                        raise ValueError("Cura negative cutters must be negative volumes.")
                    region = values.get("infill_volume")
                    if "infill_volume" in values and (
                            not isinstance(region, dict) or region.get("kind") != "modifier"):
                        raise ValueError("Cura sparse infill requires a modifier volume.")
                    ids = [str(uuid.UUID(item["instance_id"])) for item in values["plate_objects"]]
                    _, native_volumes = prepare_cura_volumes(
                        [*negative, *([region] if region is not None else [])], ids, bed,
                        brush_mode=brush[2] if brush is not None else None,
                        automatic=brush[3] if brush is not None else False,
                    )
                    modifiers.update(native_volumes)
                    if brush and brush[2] == "support" and negative:
                        modifiers["support_cutter_mode"] = qualify_support_cutter(bed, raw, brush, modifiers["cutters"])
            except ValueError as exc:
                return JsonResponse({"error": str(exc)}, status=422)
        else:
            asset = FileAsset.objects.filter(
                pk=asset_id, owner=request.user, category="mesh", name__iendswith=".stl",
            ).first()
            if asset is None:
                return JsonResponse({"error": "The source STL is unavailable."}, status=404)
            receipt = _approved_receipt(selection["version"])
            raw = _read_owned_file(asset, request.user.id, MAX_MODEL_BYTES, "Cura preview STL")
        if brush is not None:
            modifiers["brush"] = brush
        preview = _preview_on_worker(selection, receipt, raw, **modifiers)
    except CuraPlateRejected as exc:
        return JsonResponse({"error": str(exc)}, status=422)
    except (ValueError, OSError, requests.RequestException, KeyError, TypeError, RecursionError):
        return JsonResponse({"error": "Could not make the Cura preview. Check that this version is staged "
                                      "for preview slicing and the profiles match the printer."}, status=422)
    if not preview["segment_count"]:
        return JsonResponse({"error": "No printable paths were found in the Cura preview."}, status=422)
    # Only a read-only visualisation leaves the app. Do not create FileAsset,
    # SliceJob or Library records and do not return a printable G-code file.
    response = JsonResponse({"preview_only": True, "engine": "cura", "preview": preview,
                             **({"bed": bed} if bed is not None else {}),
                             **({"source_receipt": receipt} if nozzle or standby else {})})
    response["Cache-Control"] = "no-store"
    return response
