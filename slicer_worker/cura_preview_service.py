"""Authenticated, non-persistent Cura preview on the existing slice worker."""
import base64
import binascii
import hashlib
import hmac
import json
import os
from pathlib import Path
import tempfile

from backend.core.slicer_cura_preview_contract import (
    CURA_JOB_HEADER, CURA_JOB_WIRE_OVERHEAD, MAX_GCODE_BYTES, MAX_MODEL_BYTES, MAX_PLATE_MODELS, MAX_REQUEST_BYTES,
    BRUSH_PLACED_SCOPE, COLOUR_PLACED_SCOPE, COLOUR_PAIR_PLACED_SCOPE, CUTTER_PLACED_SCOPE, DUAL_PLACED_SCOPE, INFILL_PLACED_SCOPE,
    MAX_CURA_BRUSH_PNG, MAX_CURA_BRUSH_UV, MAX_CURA_CUTTERS, MAX_CURA_CUTTER_FACES, MAX_CURA_ROUNDED_CUTTER_FACES, MAX_CURA_INFILL_MODIFIER_FACES,
    OBJECT_WALL_SCOPE, NOZZLE_OBJECT_WALL_SCOPE, NOZZLE_OBJECT_INFILL_SCOPE, NOZZLE_OBJECT_SUPPORT_SCOPE, NOZZLE_OBJECT_FUZZY_SCOPE, validate_object_support, validate_object_fuzzy, validate_object_shells, validate_object_infill, validate_object_walls,
    INFILL_BRUSH_SCOPES, MIXED_VOLUME_PLACED_SCOPE, SEAM_CUTTER_PLACED_SCOPE, SEAM_MIXED_PLACED_SCOPE, SUPPORT_CUTTER_PLACED_SCOPE, NOZZLE_SUPPORT_CUTTER_SCOPE, AUTO_BLOCKER_CUTTER_SCOPE, NOZZLE_AUTO_BLOCKER_CUTTER_SCOPE, SUPPORT_CUTTER_WIRE_SCOPES,
    MAX_CURA_NOZZLE_MODELS, NOZZLE_PLACED_SCOPE, NOZZLE_SEAM_SCOPE, NOZZLE_SUPPORT_SCOPE, NOZZLE_BRUSH_SCOPES, PLACED_SCOPE, PREVIEW_OPT_IN, PREVIEW_SCOPE, SHA256, TWO_MODEL_BRUSH_SCOPE, MULTI_MODEL_BRUSH_SCOPE,
    NOZZLE_CONTROLS_SCOPE, NOZZLE_MANUAL_SUPPORT_SCOPES, NOZZLE_MANUAL_TREE_SCOPE, NOZZLE_MANUAL_RAFT_SCOPE, nozzle_manual_support_scope, NOZZLE_BRUSH_ADHESION_SCOPES, validate_nozzle_plate_controls, validate_nozzle_brush_adhesion,
    dual_model_tools, preview_infill_density, preview_nozzle_provenance, preview_nozzle_selection, preview_selection, preview_tower_position, preview_tool_standby,
)

from .cura_toolpath_audit import CuraSpiralPathError
from .combined_service import WORKER_UID
from .cura_placed_plate import CuraVolumePlacementError, CuraPlacementError, CuraTowerPlacementError
from .cura_toolpath_audit import CuraTowerDepositionError
from .cura_profile_binding import (
    CuraExteriorSurfaceProfileError, CuraInfillPatternProfileError, CuraIroningProfileError,
    CuraPlateProcessProfileError, CuraSeamProfileError, CuraTreeProfileError,
)
from .cura_profile_binding import CuraStandbyProfileError
from .cura_qualified_runner import CuraAdaptiveProfileError, run_qualified_cura_offline
from .engine_registry import ENGINE_STORE
from .resource_budget import gcode_output_budget, model_input_budget
from .runner import WorkerError
from .stl_validation import stl_triangle_budget, validate_stl

_INFILL_SCOPES = {scope: mode for mode, scope in INFILL_BRUSH_SCOPES.items()}
_NOZZLE_BRUSH_MODES = {scope: mode for mode, scope in NOZZLE_BRUSH_SCOPES.items()}
_NOZZLE_BRUSH_ADHESION_MODES = {scope: mode for mode, scope in NOZZLE_BRUSH_ADHESION_SCOPES.items()}


class CuraPreviewOutputLimitError(WorkerError):
    """Native output cannot fit the bounded preview transport."""


def _json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate Cura preview request field.")
        result[key] = value
    return result


def _decode(raw, model_limit):
    request = json.loads(raw, object_pairs_hook=_json_object)
    common = {"scope", "version", "machine", "quality", "material", "receipt"}
    if not isinstance(request, dict) or not isinstance(request.get("scope"), str):
        raise ValueError("Invalid Cura preview request.")
    scope = request.get("scope")
    nozzle_brush_adhesion = scope in _NOZZLE_BRUSH_ADHESION_MODES
    cutter_brush = next((mode for mode, scopes in SUPPORT_CUTTER_WIRE_SCOPES.items()
                         if scope in scopes), None)
    nozzle_support_cutter = cutter_brush is not None and scope == SUPPORT_CUTTER_WIRE_SCOPES[cutter_brush][1]
    manual_support = scope in NOZZLE_MANUAL_SUPPORT_SCOPES
    nozzle_brush = "support" if nozzle_support_cutter or manual_support else _NOZZLE_BRUSH_ADHESION_MODES.get(scope, _NOZZLE_BRUSH_MODES.get(scope))
    object_fuzzy = scope == NOZZLE_OBJECT_FUZZY_SCOPE
    object_support = scope == NOZZLE_OBJECT_SUPPORT_SCOPE or (object_fuzzy and "object_support" in request)
    nozzle_controls = scope == NOZZLE_CONTROLS_SCOPE or ((object_fuzzy or object_support) and "plate_controls" in request)
    object_infill = scope == NOZZLE_OBJECT_INFILL_SCOPE or ((object_fuzzy or object_support or nozzle_controls) and "object_infill" in request)
    object_walls = scope in (OBJECT_WALL_SCOPE, NOZZLE_OBJECT_WALL_SCOPE) or (
        (object_fuzzy or object_infill or object_support or nozzle_controls) and "object_walls" in request)
    nozzle = object_fuzzy or object_support or object_infill or scope in (NOZZLE_PLACED_SCOPE, NOZZLE_OBJECT_WALL_SCOPE) or nozzle_brush is not None or nozzle_controls
    object_shells = (nozzle and nozzle_brush is None and "object_shells" in request)
    dual = scope == DUAL_PLACED_SCOPE
    multi_brush = scope == MULTI_MODEL_BRUSH_SCOPE
    colour_pair = scope == COLOUR_PAIR_PLACED_SCOPE
    model_brushes = multi_brush or colour_pair or scope == TWO_MODEL_BRUSH_SCOPE
    seam_cutters = scope in (SEAM_CUTTER_PLACED_SCOPE, SEAM_MIXED_PLACED_SCOPE)
    support_cutter = cutter_brush is not None
    automatic_cutter = support_cutter and cutter_brush != "support"
    painted_cutter = seam_cutters or support_cutter
    negative = painted_cutter or scope in (CUTTER_PLACED_SCOPE, MIXED_VOLUME_PLACED_SCOPE)
    infill_brush = scope in _INFILL_SCOPES
    infill = infill_brush or scope in (INFILL_PLACED_SCOPE, MIXED_VOLUME_PLACED_SCOPE, SEAM_MIXED_PLACED_SCOPE)
    colour = scope == COLOUR_PLACED_SCOPE
    brush = nozzle_brush is not None or infill_brush or painted_cutter or colour or scope == BRUSH_PLACED_SCOPE
    placed = object_fuzzy or object_support or object_infill or object_walls or nozzle_controls or nozzle_brush is not None or model_brushes or infill_brush or painted_cutter or scope in (
        PLACED_SCOPE, NOZZLE_PLACED_SCOPE, DUAL_PLACED_SCOPE, CUTTER_PLACED_SCOPE, INFILL_PLACED_SCOPE,
        BRUSH_PLACED_SCOPE, COLOUR_PLACED_SCOPE, MIXED_VOLUME_PLACED_SCOPE,
    )
    fields = {"models", "material_2", "tools"} if dual else {"models"} if placed else {"model"}
    if nozzle:
        fields.update(("variant_path", "variant_quality_path"))
    if object_shells:
        fields.add("object_shells")
    if object_fuzzy:
        fields.add("object_fuzzy")
    if object_support:
        fields.add("object_support")
    if object_infill:
        fields.add("object_infill")
    if object_walls:
        fields.add("object_walls")
    if nozzle_controls or manual_support:
        fields.add("plate_controls")
    if nozzle_brush_adhesion:
        fields.add("model_adhesion")
    if negative:
        fields.add("cutters")
    if infill:
        fields.add("infill")
    if brush:
        fields.add("brush")
    if model_brushes:
        fields.update(("model_brushes", "auto_supports"))
    if colour or colour_pair:
        fields.add("material_2")
    if (dual or colour or colour_pair) and "prime_tower" in request:
        fields.add("prime_tower")
    if (dual or colour or colour_pair) and "tool_standby" in request:
        fields.add("tool_standby")
    if ((not placed and scope != PREVIEW_SCOPE)
            or set(request) != common | fields or ((dual or colour or colour_pair) and request["material_2"] is None)):
        raise ValueError("Invalid Cura preview request scope.")
    selection = preview_selection(*(request[key] for key in ("version", "machine", "quality", "material")),
                                  material_2=request.get("material_2"))
    if colour_pair and selection["material"] != selection["material_2"]:
        raise ValueError("Multi-model Cura colour painting uses the same signed material on both tools.")
    receipt = request["receipt"]
    if not isinstance(receipt, str) or not SHA256.fullmatch(receipt):
        raise ValueError("Invalid Cura preview receipt.")
    models = request["models"] if placed else [request["model"]]
    if not isinstance(models, list) or not 1 <= len(models) <= MAX_PLATE_MODELS:
        raise ValueError("Invalid Cura preview model count.")
    if nozzle:
        if len(models) > MAX_CURA_NOZZLE_MODELS:
            raise ValueError("The signed Cura nozzle scope supports up to two prepared models.")
        selection.update(preview_nozzle_selection(request["variant_path"], request["variant_quality_path"]))
    if object_shells:
        selection["_object_shells"] = validate_object_shells(request["object_shells"], len(models))
    if object_fuzzy:
        selection["_object_fuzzy"] = validate_object_fuzzy(request["object_fuzzy"], len(models))
    if object_support:
        selection["_object_support"] = validate_object_support(request["object_support"], len(models))
    if object_infill:
        selection["_object_infill"] = validate_object_infill(request["object_infill"], len(models))
    if object_walls:
        selection["_object_walls"] = validate_object_walls(request["object_walls"], len(models))
    if nozzle_controls or manual_support:
        selection["_nozzle_plate_controls"] = validate_nozzle_plate_controls(request["plate_controls"], len(models))
    if nozzle_brush_adhesion:
        selection["_nozzle_brush_adhesion"] = validate_nozzle_brush_adhesion(request["model_adhesion"])
    if dual:
        selection["tools"] = dual_model_tools(
            request["tools"], model_count=len(models), require_both="prime_tower" in request, standby="tool_standby" in request,
        )
    if "tool_standby" in request:
        selection["tool_standby"] = preview_tool_standby(request["tool_standby"])
    if (dual or colour or colour_pair) and "prime_tower" in request:
        selection["prime_tower"] = preview_tower_position(request["prime_tower"])
    volumes = request["cutters"] if negative else []
    if negative and (len(models) != 1 or not isinstance(volumes, list)
                     or not 1 <= len(volumes) <= (1 if support_cutter else MAX_CURA_CUTTERS)):
        raise ValueError("Cura negative preview requires one model and a bounded cutter list.")
    if infill:
        region = request["infill"]
        if len(models) != 1 or not isinstance(region, dict) or set(region) != {"model", "density"}:
            raise ValueError("Cura infill preview requires one model and one modifier.")
        density = preview_infill_density(region["density"])
        volumes = [*volumes, region["model"]]
    decoded = []
    remaining = model_limit
    wide_cutter_budget = scope in (
        CUTTER_PLACED_SCOPE, MIXED_VOLUME_PLACED_SCOPE, SEAM_CUTTER_PLACED_SCOPE, SEAM_MIXED_PLACED_SCOPE,
    )
    for index, model in enumerate([*models, *volumes]):
        is_cutter = negative and len(models) <= index < len(models) + len(request["cutters"])
        is_infill = infill and index == len(models) + len(volumes) - 1
        face_limit = (MAX_CURA_INFILL_MODIFIER_FACES if is_infill else
                      MAX_CURA_ROUNDED_CUTTER_FACES if is_cutter and wide_cutter_budget else MAX_CURA_CUTTER_FACES)
        limit = min(remaining, 84 + 50 * face_limit) if index >= len(models) else remaining
        if not isinstance(model, str) or not 0 < len(model) <= 4 * ((limit + 2) // 3):
            raise ValueError("Invalid or oversized Cura preview model.")
        try:
            stl = base64.b64decode(model, validate=True)
        except binascii.Error:
            raise ValueError("Invalid Cura preview model encoding.") from None
        if not 0 < len(stl) <= limit:
            raise ValueError("Invalid or oversized Cura preview model.")
        remaining -= len(stl)
        decoded.append(stl)
    if negative:
        selection["_cutters"] = tuple(decoded[len(models):len(models) + len(request["cutters"])])
    if infill:
        selection["_infill"] = (decoded[-1], density)
    if brush:
        paint = request["brush"]
        if (len(models) != 1 or not isinstance(paint, dict)
                or set(paint) not in ({"uv", "png"}, {"uv", "png", "auto_supports"})
                or type(paint.get("auto_supports", False)) is not bool
                or (automatic_cutter and paint.get("auto_supports") is not True)
                or (((painted_cutter and not automatic_cutter) or scope == INFILL_BRUSH_SCOPES["seam"])
                    and paint.get("auto_supports"))
                or (colour and "auto_supports" in paint
                    and selection["material"] != selection["material_2"])):
            raise ValueError("Cura brush preview needs one model with a UV and PNG pair.")
        if manual_support and nozzle_manual_support_scope(request["plate_controls"], len(models),
                mode=nozzle_brush, automatic=paint.get("auto_supports", False)) != scope:
            raise ValueError("Cura manual support controls do not match the requested scope.")
        pair, remaining = _decode_brush_pair(paint, remaining)
        selection["_brush"] = (*pair, paint.get("auto_supports", False))
        if painted_cutter:
            selection["_cutter_brush"] = cutter_brush or "seam"
        if nozzle_brush is not None:
            selection["_nozzle_brush"] = nozzle_brush
        if infill_brush:
            selection["_infill_brush"] = _INFILL_SCOPES[scope]
    if model_brushes:
        pairs = request["model_brushes"]
        if (not 2 <= len(models) <= (MAX_PLATE_MODELS if (multi_brush or colour_pair) else 2)
                or not isinstance(pairs, list) or len(pairs) != len(models)
                or type(request["auto_supports"]) is not bool
                or not any(pair is not None for pair in pairs)
                or any((pair is not None or not (multi_brush or colour_pair)) and
                       (not isinstance(pair, dict) or set(pair) != {"uv", "png"}) for pair in pairs)):
            raise ValueError("Cura requires one brush atlas or plain marker per prepared model.")
        decoded_pairs = []
        for pair in pairs:
            if pair is None:
                decoded_pairs.append(None)
            else:
                result, remaining = _decode_brush_pair(pair, remaining)
                decoded_pairs.append(result)
        key = "_colour_pair" if colour_pair else "_multi_brushes" if multi_brush else "_two_brushes"
        selection[key] = (tuple(decoded_pairs), request["auto_supports"])
    return selection, receipt, tuple(decoded[:len(models)]) if placed else decoded[0]


def _decode_brush_pair(paint, remaining):
    pair = []
    for name, maximum in (("uv", MAX_CURA_BRUSH_UV), ("png", MAX_CURA_BRUSH_PNG)):
        limit = min(remaining, maximum)
        value = paint[name]
        if not isinstance(value, str) or not 0 < len(value) <= 4 * ((limit + 2) // 3):
            raise ValueError("Cura brush sidecar exceeds its byte budget.")
        try:
            payload = base64.b64decode(value, validate=True)
        except binascii.Error:
            raise ValueError("Invalid Cura brush sidecar encoding.") from None
        if not 0 < len(payload) <= limit:
            raise ValueError("Cura brush sidecar exceeds its byte budget.")
        pair.append(payload)
        remaining -= len(payload)
    return tuple(pair), remaining


def _slice(selection, receipt, stl, *, queued=False):
    # This is a staging-only preview, not an admission path for massive or
    # remote-world CAD coordinates. Refuse them before launching the engine.
    placed = isinstance(stl, tuple)
    nozzle = "variant_path" in selection or "variant_quality_path" in selection
    nozzle_selection = (preview_nozzle_selection(selection.get("variant_path"), selection.get("variant_quality_path"))
                        if nozzle else {})
    if nozzle and (not placed or not 1 <= len(stl) <= MAX_CURA_NOZZLE_MODELS):
        raise WorkerError("The signed Cura nozzle scope supports up to two prepared models.")
    dual = "tools" in selection
    cutters = selection.get("_cutters", ())
    infill = selection.get("_infill")
    brush = selection.get("_brush")
    nozzle_brush = selection.get("_nozzle_brush")
    object_shells = selection.get("_object_shells")
    object_fuzzy = selection.get("_object_fuzzy")
    object_support = selection.get("_object_support")
    object_infill = selection.get("_object_infill")
    object_walls = selection.get("_object_walls")
    nozzle_controls = selection.get("_nozzle_plate_controls")
    nozzle_brush_adhesion = selection.get("_nozzle_brush_adhesion")
    multi_brush = "_multi_brushes" in selection
    colour_pair = "_colour_pair" in selection
    model_brushes = selection.get("_colour_pair", selection.get("_multi_brushes", selection.get("_two_brushes")))
    infill_brush = selection.get("_infill_brush")
    cutter_brush = selection.get("_cutter_brush")
    colour = colour_pair or (brush is not None and "material_2" in selection)
    selection = {key: value for key, value in selection.items() if key not in ("_object_shells", "_object_fuzzy", "_object_support", "_object_infill", "_object_walls", "_cutters", "_infill", "_brush", "_infill_brush", "_cutter_brush", "_two_brushes", "_multi_brushes", "_colour_pair", "_nozzle_brush", "_nozzle_plate_controls", "_nozzle_brush_adhesion")}
    if dual and not placed:
        raise WorkerError("Dual-tool Cura preview requires a prepared plate.")
    materials = {0: selection["material"]}
    if colour:
        materials[1] = selection["material_2"]
    if dual:
        choices = {0: selection["material"], 1: selection["material_2"]}
        materials = {tool: choices[tool] for tool in set(selection["tools"])}
    if queued and not placed:
        raise WorkerError("A queued slice requires a prepared plate.")
    if not placed:
        validate_stl(stl, max_triangles=100_000, max_coordinate_mm=1000)
    with tempfile.TemporaryDirectory(prefix="makervault-cura-preview-") as tmp:
        workdir = Path(tmp)
        if not placed:
            (workdir / "input.stl").write_bytes(stl)
        report = run_qualified_cura_offline(
            ENGINE_STORE / "cura-versions", selection["version"], workdir,
            machine_id=selection["machine"], quality_path=selection["quality"],
            material_paths=materials, timeout_seconds=300 if queued else 45,
            **({"_queued_face_limit": stl_triangle_budget()} if queued and not brush and not model_brushes else {}),
            **({"extruder_count": 2, "_placed_tools": tuple(selection["tools"]), "prime_tower": False}
               if dual else {}),
            _preview_receipt=receipt,
            **({"_object_shells": object_shells} if object_shells is not None else {}),
            **({"_object_fuzzy": object_fuzzy} if object_fuzzy is not None else {}),
            **({"_object_support": object_support} if object_support is not None else {}),
            **({"_object_infill": object_infill} if object_infill is not None else {}),
            **({"_object_walls": object_walls} if object_walls is not None else {}),
            **({"_prepared_nozzle": True, **nozzle_selection} if nozzle else {}),
            **({"_prepared_nozzle_brush": nozzle_brush} if nozzle_brush is not None else {}),
            **({"_nozzle_plate_controls": nozzle_controls} if nozzle_controls is not None else {}),
            **({"_nozzle_brush_adhesion": nozzle_brush_adhesion} if nozzle_brush_adhesion is not None else {}),
            **({"_tool_standby": selection["tool_standby"]} if "tool_standby" in selection else {}),
            **({"_placed_tower": selection["prime_tower"]} if "prime_tower" in selection else {}),
            **({"_placed_models": stl} if placed else {}),
            **({"_placed_cutters": cutters} if cutters else {}),
            **({"_placed_infill": infill} if infill is not None else {}),
            **({"_placed_model_brushes": model_brushes, "_expanded_model_brushes": multi_brush}
               if model_brushes is not None else {}),
            **({"_placed_brush": brush} if brush is not None else {}),
            **({"_expected_cutter_brush": cutter_brush} if cutter_brush else {}),
            **({"_expected_infill_brush": infill_brush} if infill_brush else {}),
            **({"extruder_count": 2, "_placed_colour": True} if colour else {}),
        )
        path = workdir / "output.gcode"
        if path.is_symlink() or not path.is_file():
            raise WorkerError("Cura preview output is unavailable.")
        limit = gcode_output_budget()
        if not queued:
            limit = min(MAX_GCODE_BYTES, limit)
        with path.open("rb") as stream:
            gcode = stream.read(limit + 1)
        if len(gcode) > limit:
            raise CuraPreviewOutputLimitError("Cura native output exceeded its preview size budget.")
        if (not gcode or len(gcode) != report["bytes"]
                or report["source_receipt_sha256"] != receipt or report["candidate_only"] is not True):
            raise WorkerError("Cura preview output lost source provenance.")
        nozzle_provenance = {}
        if nozzle:
            source = preview_nozzle_provenance(selection, report.get("profile_sources", {}).get("nozzle"))
            nozzle_provenance = {"nozzle": source}
            if len(stl) > 1:
                nozzle_provenance["nozzle_model_wall_moves"] = report["nozzle_model_wall_moves"]
        from backend.core.slicer_cura_gcode_metadata import native_cura_material_estimates
        material_estimates = native_cura_material_estimates(
            gcode, report.get("profile_sources", {}).get("materials", {}),
        )
        return {
            "scope": (SUPPORT_CUTTER_WIRE_SCOPES[cutter_brush][bool(nozzle)] if cutter_brush in SUPPORT_CUTTER_WIRE_SCOPES
                      else NOZZLE_OBJECT_FUZZY_SCOPE if object_fuzzy is not None
                      else NOZZLE_OBJECT_SUPPORT_SCOPE if object_support is not None
                      else (NOZZLE_MANUAL_RAFT_SCOPE if nozzle_controls["adhesion"] == "raft" else NOZZLE_MANUAL_TREE_SCOPE)
                      if nozzle_controls is not None and nozzle_brush == "support"
                      else NOZZLE_CONTROLS_SCOPE if nozzle_controls is not None
                      else NOZZLE_OBJECT_INFILL_SCOPE if object_infill is not None
                      else (NOZZLE_OBJECT_WALL_SCOPE if nozzle else OBJECT_WALL_SCOPE) if object_walls is not None
                      else NOZZLE_BRUSH_ADHESION_SCOPES[nozzle_brush] if nozzle_brush_adhesion is not None else NOZZLE_BRUSH_SCOPES[nozzle_brush] if nozzle_brush is not None else NOZZLE_PLACED_SCOPE if nozzle
                      else COLOUR_PAIR_PLACED_SCOPE if colour_pair
                      else MULTI_MODEL_BRUSH_SCOPE if multi_brush
                      else TWO_MODEL_BRUSH_SCOPE if model_brushes is not None
                      else SEAM_MIXED_PLACED_SCOPE if cutters and brush is not None and infill is not None
                      else SEAM_CUTTER_PLACED_SCOPE if cutters and brush is not None
                      else INFILL_BRUSH_SCOPES[infill_brush] if infill_brush
                      else COLOUR_PLACED_SCOPE if colour else BRUSH_PLACED_SCOPE if brush is not None
                      else MIXED_VOLUME_PLACED_SCOPE if cutters and infill is not None
                      else CUTTER_PLACED_SCOPE if cutters
                      else INFILL_PLACED_SCOPE if infill is not None
                      else DUAL_PLACED_SCOPE if dual else PLACED_SCOPE if placed else PREVIEW_SCOPE),
            **({"negative_cutter_count": report["negative_cutter_count"]} if cutters else {}),
            **({"infill_modifier_density": report["infill_modifier_density"]} if infill is not None else {}),
            **({"brush_modes": report["brush_modes"]} if brush is not None or model_brushes is not None else {}),
            **({"painted_model_wall_moves": report["painted_model_wall_moves"]} if model_brushes is not None else {}),
            **({"painted_model_tool_wall_moves": report["painted_model_tool_wall_moves"]} if colour_pair else {}),
            **({key: report[key] for key in ("placed_tool_evidence", "placed_tool_offsets")} if dual else {}),
            **({key: report[key] for key in ("painted_tool_wall_moves", "placed_tool_offsets")} if colour else {}),
            **({"prime_tower_evidence": report["prime_tower_evidence"]} if "prime_tower" in selection else {}),
            "preview_only": True, "engine": "cura",
            **({"object_shells": object_shells} if object_shells is not None else {}),
            **({"object_fuzzy": report["object_fuzzy"]} if object_fuzzy is not None else {}),
            **({"object_support": report["object_support"]} if object_support is not None else {}),
            **({"object_infill": object_infill} if object_infill is not None else {}),
            **({"object_walls": object_walls} if object_walls is not None else {}),
            **({"plate_controls": report["nozzle_plate_controls"]} if nozzle_controls is not None else {}),
            **({"model_adhesion": report["nozzle_brush_adhesion"]} if nozzle_brush_adhesion is not None else {}),
            **nozzle_provenance, **selection, "receipt": receipt,
            **({"tool_standby": report["tool_standby"]} if "tool_standby" in selection else {}),
            "material_estimates": material_estimates,
            "gcode_sha256": hashlib.sha256(gcode).hexdigest(),
            "gcode": base64.b64encode(gcode).decode("ascii"),
        }


def serve_cura_preview(handler, slot):
    """Use the shared single-slice lock and accept only the app's worker token."""
    # Require the same unprivileged UID as the combined service, never the
    # installer or a legacy container running a different service identity.
    if os.environ.get(PREVIEW_OPT_IN) != "1" or os.geteuid() != WORKER_UID:
        return handler._json(404, {"error": "Cura preview is not enabled."})
    token = os.environ.get("SLICER_WORKER_TOKEN", "")
    if len(token) < 32 or not hmac.compare_digest(
            handler.headers.get("Authorization", ""), "Bearer " + token):
        return handler._json(403, {"error": "Worker request is unauthorized."})
    if handler.headers.get("Transfer-Encoding"):
        return handler._json(400, {"error": "Invalid Cura preview request framing."})
    try:
        length = int(handler.headers.get("Content-Length", "0"))
    except ValueError:
        length = 0
    mode = handler.headers.get(CURA_JOB_HEADER, "")
    if mode not in ("", "1"):
        return handler._json(400, {"error": "Invalid Cura request mode."})
    queued = mode == "1"
    model_limit = model_input_budget()
    if queued:
        request_limit = 4 * ((model_limit + 2) // 3) + CURA_JOB_WIRE_OVERHEAD
    else:
        model_limit = min(MAX_MODEL_BYTES, model_limit)
        request_limit = min(MAX_REQUEST_BYTES, 4 * ((model_limit + 2) // 3) + 4096)
    if not 0 < length <= request_limit:
        return handler._json(413, {"error": "Invalid or oversized Cura preview request."})
    if not slot.acquire(blocking=False):
        return handler._json(429, {"error": "Worker is already processing a slice."})
    try:
        handler.connection.settimeout(15)
        raw = handler.rfile.read(length)
        if len(raw) != length:
            raise ValueError("Incomplete Cura preview request.")
        selection, receipt, stl = _decode(raw, model_limit)
        if queued and any(key in selection for key in ("_brush", "_two_brushes", "_multi_brushes", "_colour_pair")) and length > MAX_REQUEST_BYTES:
            return handler._json(413, {"error": "Painted geometry exceeds its sidecar limit."})
        return handler._json(200, _slice(selection, receipt, stl, **({"queued": True} if queued else {})))
    except CuraPlateProcessProfileError:
        return handler._json(422, {"reason": "cura-plate-process-profile"})
    except CuraExteriorSurfaceProfileError:
        return handler._json(422, {"reason": "cura-exterior-surface-profile"})
    except CuraInfillPatternProfileError:
        return handler._json(422, {"reason": "cura-infill-pattern-profile"})
    except CuraSeamProfileError:
        return handler._json(422, {"reason": "cura-seam-profile"})
    except CuraIroningProfileError:
        return handler._json(422, {"reason": "cura-ironing-profile"})
    except CuraTreeProfileError:
        return handler._json(422, {"reason": "cura-tree-profile"})
    except CuraAdaptiveProfileError:
        return handler._json(422, {"reason": "cura-adaptive-profile"})
    except CuraSpiralPathError:
        return handler._json(422, {"reason": "cura-spiral-path"})
    except CuraPreviewOutputLimitError:
        return handler._json(422, {"reason": "cura-output-budget"})
    except CuraVolumePlacementError as exc:
        return handler._json(422, {"reason": "cura-volume-placement", "message": str(exc)})
    except CuraStandbyProfileError:
        return handler._json(422, {"reason": "cura-standby-profile"})
    except CuraTowerDepositionError:
        return handler._json(422, {"reason": "cura-tower-deposition"})
    except CuraTowerPlacementError:
        return handler._json(422, {"reason": "cura-tower-placement"})
    except CuraPlacementError:
        return handler._json(422, {"reason": "cura-plate-placement"})
    except (ValueError, OSError, KeyError, RecursionError):
        return handler._json(422, {"error": "Cura preview could not qualify the selected model and profiles."})
    finally:
        slot.release()
