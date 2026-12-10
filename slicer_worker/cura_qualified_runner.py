"""Operator-only bridge from the installed Cura version store to native slicing.

Neither this runner nor the preview transport qualifies printer submission. This bridge exists to test the actual installed, receipt-bound
runtime instead of a manually selected executable or an arbitrary path.
"""
from dataclasses import replace
from functools import wraps
import math
from pathlib import Path

from backend.core.slicer_cura_preview_contract import (
    MAX_CURA_BRUSH_FACES, MAX_CURA_NOZZLE_MODELS, NOZZLE_BRUSH_SCOPES, preview_tower_position,
    nozzle_manual_support_scope, validate_nozzle_plate_controls, validate_nozzle_brush_adhesion,
)

from .cura_brush_sidecars import AUTOMATIC_CUTTER_MODES
from .cura_version_store import read_qualified_cura_version, read_worker_cura_version
from .cura_acceptance import run_staged_acceptance
from .cura_runtime_lock import cura_runtime_lease
from .runner import WorkerError


class CuraAdaptiveProfileError(WorkerError):
    """The exact signed setup cannot support a bounded adaptive schedule."""


def adaptive_schedule_variation(nominal, nozzle):
    """Use full native 0.01 mm steps without crossing the signed nozzle bounds."""
    # Cura's symmetric variation is capped by the nozzle layer-height
    # ceiling. Limit the native control to 0.08 mm in either direction.
    if (type(nominal) not in (int, float) or type(nozzle) not in (int, float)
            or not math.isfinite(nominal) or not math.isfinite(nozzle) or nozzle <= 0):
        raise CuraAdaptiveProfileError("Invalid signed Cura adaptive layer height.")
    limit = min(.08, nominal - .04, .8 * nozzle - nominal)
    steps = math.floor((limit + 1e-10) / .01)
    if steps < 1:
        raise CuraAdaptiveProfileError("The signed layer height leaves no room for adaptive variation.")
    return steps / 100


def _hold_runtime_lease(run):
    @wraps(run)
    def leased(store_root, version, *args, **kwargs):
        owner = None
        if kwargs.get("_preview_receipt") is not None:
            if (kwargs.get("_prepared_nozzle") is not True
                    and (kwargs.get("variant_path") is not None or kwargs.get("variant_quality_path") is not None)):
                raise WorkerError("The Cura nozzle witness is not admitted in preview requests.")
            from .combined_service import INSTALLER_UID
            owner = INSTALLER_UID
        with cura_runtime_lease(store_root, version, owner_uid=owner) as fd:
            return run(store_root, version, *args, _runtime_lease_fd=fd, **kwargs)
    return leased


@_hold_runtime_lease
def run_qualified_cura_offline(store_root, version, scratch_root, *,
                               machine_id=None, layer_height=None,
                               extruder_count=1, extra_models=(),
                               infill_density=None, wall_count=None,
                               supports=None, mesh_settings=None,
                               tool_temperatures=None, tool_retractions=None,
                               fuzzy_skin=None, adaptive_layers=None,
                               adaptive_variation=None, adhesion=None,
                               prime_tower=None, prime_tower_xy=None,
                               timeout_seconds=300, quality_path=None,
                               material_paths=None, variant_path=None, variant_quality_path=None,
                               _preview_receipt=None, _prepared_nozzle=False, _prepared_nozzle_brush=None,
                               _nozzle_plate_controls=None, _nozzle_brush_adhesion=None,
                               _placed_models=None, _placed_tools=None,
                               _tool_standby=None, _placed_tower=None, _placed_cutters=(), _placed_infill=None, _placed_brush=None, _placed_colour=False,
                               _expected_infill_brush=None, _expected_cutter_brush=None, _placed_model_brushes=None,
                               _expanded_model_brushes=False, _object_walls=None, _object_infill=None, _object_support=None, _object_fuzzy=None, _object_shells=None, _runtime_lease_fd=None, _queued_face_limit=None):
    """Slice a candidate fixture only when the store passes source admission.

    The version is selected by exact installed identity, not a binary path,
    release URL, client-uploaded manifest or untrusted receipt hash. This
    can never submit output to printers. The authenticated preview transport
    additionally pins the installer receipt and uses the read-only worker store.
    """
    read_candidate = read_worker_cura_version if _preview_receipt is not None else read_qualified_cura_version
    runtime, record = read_candidate(store_root, version)
    if _preview_receipt is not None and record["source_receipt_sha256"] != _preview_receipt:
        raise WorkerError("Cura preview source changed since profile selection.")
    if (record["candidate_only"] is not True
            or record["status"] != "baseline_qualified"):
        raise WorkerError("Cura release has no offline candidate approval.")
    nozzle_witness = variant_path is not None or variant_quality_path is not None
    if _prepared_nozzle is True and (
            not nozzle_witness or _preview_receipt is None or not isinstance(_placed_models, tuple)
            or not 1 <= len(_placed_models) <= MAX_CURA_NOZZLE_MODELS or extruder_count != 1 or _placed_tools is not None
            or adhesion is not None or supports is not None):
        raise WorkerError("Cura nozzle preview needs a receipt-bound, unedited single-tool plate.")
    support_structure = "normal"
    support_placement = "everywhere"
    ironing_type = seam_position = sparse_infill_pattern = None
    top_surface_pattern = bottom_surface_pattern = None
    plate_process = {}
    spiral_vase = False
    manual_support = _nozzle_plate_controls is not None and _placed_brush is not None
    if _nozzle_plate_controls is not None:
        if (_prepared_nozzle is not True or _placed_model_brushes is not None
                or not isinstance(_placed_models, tuple)):
            raise WorkerError("Cura plate controls require a signed nozzle plate.")
        try:
            if manual_support:
                if (_placed_cutters or _placed_infill is not None or _placed_colour
                        or any(v is not None for v in (_object_walls, _object_infill, _object_support,
                                                       _object_fuzzy, _object_shells, _nozzle_brush_adhesion))
                        or not isinstance(_placed_brush, tuple) or len(_placed_brush) != 3):
                    raise ValueError("Cura manual support paint does not mix with other plate edits.")
                nozzle_manual_support_scope(
                    _nozzle_plate_controls, len(_placed_models),
                    mode=_prepared_nozzle_brush, automatic=_placed_brush[2])
            controls = validate_nozzle_plate_controls(_nozzle_plate_controls, len(_placed_models))
        except ValueError as exc:
            raise WorkerError(str(exc)) from exc
        supports, adhesion = controls["auto_supports"], controls["adhesion"]
        spiral_vase = controls.get("spiral_vase", False)
        if spiral_vase and any(v is not None for v in (
                _object_walls, _object_infill, _object_support, _object_fuzzy, _object_shells)):
            raise WorkerError("Cura Spiral vase cannot override explicit whole-object process choices.")
        support_structure = controls.get("support_structure", "normal")
        support_placement = controls.get("support_placement", "everywhere")
        ironing_type = controls.get("ironing_type")
        seam_position = controls.get("seam_position")
        sparse_infill_pattern = controls.get("sparse_infill_pattern")
        from backend.core.slicer_cura_preview_contract import cura_plate_process_settings

        plate_process = cura_plate_process_settings(controls)
        top_surface_pattern = controls.get("top_surface_pattern")
        bottom_surface_pattern = controls.get("bottom_surface_pattern")
    if _prepared_nozzle_brush is not None and (
            _prepared_nozzle is not True or _prepared_nozzle_brush not in NOZZLE_BRUSH_SCOPES
            or _placed_brush is None or len(_placed_models) != 1):
        raise WorkerError("Signed Cura nozzle paint requires one prepared single-tool model and exact mode.")
    if _nozzle_brush_adhesion is not None:
        if _prepared_nozzle_brush not in NOZZLE_BRUSH_SCOPES or _nozzle_plate_controls is not None:
            raise WorkerError("The signed nozzle adhesion scope requires a qualified paint atlas.")
        try:
            adhesion = validate_nozzle_brush_adhesion(_nozzle_brush_adhesion)
        except ValueError as exc:
            raise WorkerError(str(exc)) from exc
    nozzle_support_cutter = (_prepared_nozzle_brush == "support" and _expected_cutter_brush in ("support", *AUTOMATIC_CUTTER_MODES)
                             and len(_placed_cutters) == 1 and _placed_brush is not None
                             and _nozzle_brush_adhesion is None)
    if nozzle_witness and (((_placed_brush is not None) != (_prepared_nozzle_brush is not None))
                           or (adhesion is not None and adhesion not in ("skirt", "brim", "none")
                               and not (adhesion == "raft" and _nozzle_plate_controls is not None))
                           or (supports is not None and type(supports) is not bool)
                           or (_placed_models is not None and _prepared_nozzle is not True)
                           or any(option is not None for option in (
                               layer_height, infill_density, wall_count, mesh_settings, _placed_tools, _expected_infill_brush,
                               tool_temperatures, tool_retractions, fuzzy_skin, adaptive_layers,
                               adaptive_variation, prime_tower, prime_tower_xy, _placed_tower,
                               _placed_infill, _placed_model_brushes,
                           )) or (_placed_cutters and not nozzle_support_cutter) or _placed_colour or extra_models):
        raise WorkerError("The Cura nozzle witness supports only plain models or its qualified brush scopes.")
    if _tool_standby is not None and (_preview_receipt is None or extruder_count != 2
            or not isinstance(_placed_models, tuple) or quality_path is None):
        from .cura_profile_binding import CuraStandbyProfileError
        raise CuraStandbyProfileError("Cura standby requires a signed prepared dual-tool plate.")
    profile_binding = None
    if quality_path is not None or material_paths is not None or nozzle_witness:
        from .cura_profile_binding import bind_signed_cura_profiles
        profile_binding = bind_signed_cura_profiles(
            runtime, version, machine_id, extruder_count,
            quality_path=quality_path, material_paths=material_paths,
            preserve_placement=_placed_models is not None,
            **({"_tree_supports": True} if support_structure == "tree" else {}),
            **({"_buildplate_supports": True} if support_placement == "buildplate" else {}),
            _top_surface_pattern=top_surface_pattern, _bottom_surface_pattern=bottom_surface_pattern,
            _plate_process=plate_process, _adhesion_mode=adhesion, _spiral_vase=spiral_vase, _tool_standby=_tool_standby,
            **({"_sparse_infill_pattern": sparse_infill_pattern} if sparse_infill_pattern is not None else {}),
            **({"_seam_position": seam_position} if seam_position is not None else {}),
            **({"_ironing_type": ironing_type} if ironing_type is not None else {}),
            **({"_raft_adhesion": True} if adhesion == "raft" and nozzle_witness else {}),
            **({"variant_path": variant_path, "variant_quality_path": variant_quality_path,
                "source_receipt": record["source_receipt_sha256"]} if nozzle_witness else {}),
        )
    plain_nozzle = bool(nozzle_witness and profile_binding.sources["nozzle"].get("plain_only"))
    if plain_nozzle and (adhesion is not None or supports is not None or _prepared_nozzle_brush is not None
                         or any(v is not None for v in (_object_walls, _object_infill, _object_support, _object_fuzzy, _object_shells))):
        raise WorkerError("This signed Cura nozzle qualifies only for plain plates with default native adhesion.")
    if layer_height is None:
        layer_height = profile_binding.settings.get("layer_height") if profile_binding else None
        if layer_height is None and quality_path is not None:
            raise WorkerError("Choose an explicit layer height for this Cura quality profile.")
        if layer_height is None:
            layer_height = 0.2
    bound_options = {"_profile_binding": profile_binding} if profile_binding else {}
    regions = tower_region = None
    tower_controls = None
    if _placed_tower is not None and (_placed_models is None or extruder_count != 2):
        raise WorkerError("Cura preview prime towers require prepared dual-tool models.")
    brush_mode = None
    model_brushes = _placed_model_brushes is not None
    colour_pair = model_brushes and _placed_colour
    has_infill_modifier = _placed_infill is not None
    has_volumes = bool(_placed_cutters) or has_infill_modifier
    brush_infill = (_placed_brush is not None and has_infill_modifier and not _placed_cutters
                    and not _placed_colour)
    painted_cutters = (_placed_brush is not None and bool(_placed_cutters)
                    and not _placed_colour)
    support_cutter = _expected_cutter_brush in ("support", *AUTOMATIC_CUTTER_MODES)
    automatic_cutter = _expected_cutter_brush in AUTOMATIC_CUTTER_MODES
    seam_cutters = painted_cutters and not support_cutter
    if _expected_cutter_brush is not None and (not painted_cutters or _expected_cutter_brush not in ("support", "seam", *AUTOMATIC_CUTTER_MODES)):
        raise WorkerError("The Cura painted cutter is missing its atlas or native cutter mesh.")
    if _expected_infill_brush is not None and not brush_infill:
        raise WorkerError("The Cura infill brush is missing its native modifier.")
    if any(v is not None for v in (_object_walls, _object_infill, _object_support, _object_fuzzy, _object_shells)):
        if (_preview_receipt is None or profile_binding is None or not isinstance(_placed_models, tuple)
                or extruder_count != 1 or mesh_settings is not None or _placed_brush is not None
                or model_brushes or has_volumes or _placed_tower is not None or _placed_tools is not None):
            raise WorkerError("Cura whole-object controls require a plain signed single-tool plate.")
        from backend.core.slicer_cura_preview_contract import validate_object_infill, validate_object_walls, validate_object_support, validate_object_fuzzy, validate_object_shells
        try:
            if _object_shells is not None:
                if not _prepared_nozzle:
                    raise ValueError("Cura object shells require a qualified signed nozzle.")
                _object_shells = validate_object_shells(_object_shells, len(_placed_models))
            if _object_walls is not None:
                _object_walls = validate_object_walls(_object_walls, len(_placed_models))
            if _object_fuzzy is not None:
                if not _prepared_nozzle or plain_nozzle:
                    raise ValueError("Cura object fuzzy skin needs an exact signed nozzle with qualified placement.")
                _object_fuzzy = validate_object_fuzzy(_object_fuzzy, len(_placed_models))
            if _object_support is not None:
                if not _prepared_nozzle or plain_nozzle or profile_binding.tools[0].get("support_structure") != support_structure:
                    raise ValueError("Cura object supports need an exact signed nozzle with qualified supports.")
                _object_support = validate_object_support(_object_support, len(_placed_models))
            if _object_infill is not None:
                if not _prepared_nozzle or plain_nozzle:
                    raise ValueError("Cura object infill needs an exact signed nozzle with qualified infill formulas.")
                _object_infill = validate_object_infill(_object_infill, len(_placed_models))
        except ValueError as exc:
            raise WorkerError(str(exc)) from exc
    if has_volumes and (
            _placed_models is None or extruder_count != 1
            or mesh_settings or _placed_tower is not None or prime_tower or supports or fuzzy_skin
            or adaptive_layers or (profile_binding and profile_binding.settings.get("support_enable"))):
        raise WorkerError("Cura modifiers require a qualified single-tool preview without mixed mesh effects.")
    if _placed_colour and _placed_brush is None and not colour_pair:
        raise WorkerError("Cura colour preview needs a generated brush atlas.")
    if _placed_brush is not None and (
            _placed_models is None or (has_volumes and not (brush_infill or painted_cutters))
            or extruder_count != (2 if _placed_colour else 1) or mesh_settings
            or (_placed_tower is not None and not _placed_colour) or prime_tower
            or (supports is not None and not manual_support)
            or fuzzy_skin or adaptive_layers):
        raise WorkerError("Cura brush preview needs one model without other mesh effects.")
    if model_brushes and (
            not isinstance(_placed_models, tuple) or len(_placed_models) < 2
            or not isinstance(_placed_model_brushes, tuple) or len(_placed_model_brushes) != 2
            or _placed_brush is not None or extruder_count != (2 if colour_pair else 1)
            or (_placed_tower is not None and not colour_pair)
            or has_volumes or _placed_tools is not None or mesh_settings or prime_tower
            or not isinstance(_placed_model_brushes[0], tuple)
            or len(_placed_model_brushes[0]) != len(_placed_models)
            or type(_placed_model_brushes[1]) is not bool
            or supports is not None or fuzzy_skin or adaptive_layers):
        raise WorkerError("Invalid prepared Cura multi-model painting configuration.")
    if _placed_tools is not None and _placed_models is None:
        raise WorkerError("Native tool assignments require prepared Cura models.")
    if _placed_models is not None:
        from backend.core.slicer_cura_preview_contract import (
            MAX_CURA_CUTTERS, MAX_CURA_CUTTER_FACES, MAX_CURA_ROUNDED_CUTTER_FACES, MAX_CURA_INFILL_MODIFIER_FACES, MAX_PLATE_MODELS, dual_model_tools,
            preview_infill_density,
        )
        from .cura_placed_plate import (
            CuraVolumePlacementError, CuraPlacementError, check_volume_overlap,
            native_prime_tower, native_placed_stl, signed_cura_plate,
        )
        if (_preview_receipt is None or extruder_count not in (1, 2) or extra_models
                or not isinstance(_placed_models, tuple)
                or not 1 <= len(_placed_models) <= MAX_PLATE_MODELS):
            raise WorkerError("Invalid prepared Cura preview scope.")
        dual = extruder_count == 2
        if dual:
            if (supports is True or prime_tower is True
                    or (profile_binding and profile_binding.settings.get("support_enable") is True)):
                raise WorkerError("Use only verified prepared Cura settings for supports and prime towers.")
            supports, prime_tower = False, False
            if _placed_colour:
                if _placed_tools is not None or (not colour_pair and len(_placed_models) != 1):
                    raise WorkerError("Cura colour preview requires its qualified model count and a T0 base.")
                tools = (0, 1)
            else:
                try:
                    tools = dual_model_tools(
                        _placed_tools, model_count=len(_placed_models), require_both=_placed_tower is not None, standby=_tool_standby is not None,
                    )
                except ValueError as exc:
                    raise WorkerError(str(exc)) from None
            if not isinstance(material_paths, dict) or set(material_paths) != set(tools):
                raise WorkerError("Choose a signed Cura material for each assigned native tool.")
            plate = signed_cura_plate(runtime, version, machine_id, receipt=_preview_receipt)
            if _tool_standby is not None and not plate.standby_qualified:
                from .cura_profile_binding import CuraStandbyProfileError
                raise CuraStandbyProfileError("This signed Cura version and printer do not qualify for standby.")
            if plate.tools != 2:
                raise WorkerError("This Cura printer does not qualify for dual-tool preview.")
        else:
            if _placed_tools is not None:
                raise WorkerError("Single-tool preview cannot accept model tool assignments.")
            plate = signed_cura_plate(runtime, version, machine_id, receipt=_preview_receipt)
        if _placed_cutters and (
                not plate.cutters_qualified or len(_placed_models) != 1
                or not isinstance(_placed_cutters, tuple) or len(_placed_cutters) > MAX_CURA_CUTTERS):
            raise WorkerError("Cura negative cutters require one model on a qualified single-tool printer.")
        if has_infill_modifier and (
                not plate.infill_qualified or len(_placed_models) != 1
                or not isinstance(_placed_infill, tuple) or len(_placed_infill) != 2):
            raise WorkerError("Cura infill modifiers require one model on a qualified single-tool printer.")
        if _placed_brush is not None:
            from .cura_brush_sidecars import validate_cura_brush_pair
            qualified = plate.colour_qualified if _placed_colour else plate.brush_qualified
            if (not qualified or len(_placed_models) != 1
                    or not isinstance(_placed_brush, tuple) or len(_placed_brush) != 3
                    or type(_placed_brush[2]) is not bool):
                raise WorkerError("Cura brush preview is not qualified for this signed configuration.")
            uv, png, auto_supports = _placed_brush
            if support_cutter:
                from .cura_brush_sidecars import SUPPORT_CUTTER_CAPABILITIES, validate_support_cutter

                capability = SUPPORT_CUTTER_CAPABILITIES[_expected_cutter_brush]
                if (not getattr(plate, capability + "_qualified") or auto_supports != automatic_cutter
                        or has_infill_modifier or len(_placed_cutters) != 1):
                    raise WorkerError("This Cura support mode does not qualify with the negative cutter.")
                try:
                    validate_support_cutter(_placed_models[0], uv, png, _placed_cutters[0],
                                            automatic=automatic_cutter, expected_mode=_expected_cutter_brush)
                except ValueError as exc:
                    raise WorkerError(str(exc)) from exc
                brush_mode = "support"
            elif manual_support:
                from .cura_brush_sidecars import validate_manual_support_atlas

                try:
                    validate_manual_support_atlas(_placed_models[0], uv, png)
                except ValueError as exc:
                    raise WorkerError(str(exc)) from exc
                brush_mode = "support"
            else:
                brush_mode = validate_cura_brush_pair(_placed_models[0], uv, png, colour=_placed_colour)
            if _prepared_nozzle_brush is not None and brush_mode != _prepared_nozzle_brush:
                raise WorkerError("The brush atlas does not match the qualified Cura nozzle paint mode.")
            if seam_cutters and (not plate.seam_cutters_qualified or brush_mode != "seam" or auto_supports
                    or (has_infill_modifier and not plate.seam_cutters_infill_qualified)):
                raise WorkerError("Only seam paint is qualified with Cura negative cutters.")
            if brush_infill:
                qualified_modes = {
                    mode for mode, qualified in (
                        ("seam", plate.seam_infill_qualified),
                        ("support", plate.support_infill_qualified),
                        ("seam+support", plate.seam_support_infill_qualified),
                    ) if qualified
                }
                if brush_mode not in qualified_modes or (
                        _expected_infill_brush is not None and _expected_infill_brush != brush_mode):
                    raise WorkerError("This Cura brush is not qualified with an infill modifier.")
            if brush_mode == "extruder+support" and (
                    not plate.colour_support_qualified
                    or material_paths[0] != material_paths[1]):
                raise WorkerError("Cura colour and support paint require the same signed material.")
            seam_auto = _prepared_nozzle is True and _prepared_nozzle_brush == brush_mode == "seam"
            if brush_mode in ("seam", "extruder") and not seam_auto and (
                    auto_supports or (profile_binding and profile_binding.settings.get("support_enable"))):
                raise WorkerError("This Cura brush scope does not qualify for automatic supports.")
            supports = auto_supports
        if model_brushes:
            from .cura_brush_sidecars import validate_cura_brush_pair

            if colour_pair:
                limit = (plate.multi_model_colour_limit or 2) if plate.colour_pair_qualified else 0
            else:
                limit = (plate.multi_model_brush_limit if _expanded_model_brushes else
                         2 if plate.two_model_brush_qualified else 0)
            if not 2 <= len(_placed_models) <= limit:
                raise WorkerError("This signed Cura printer does not qualify for the painted plate.")
            brush_pairs, automatic_supports = _placed_model_brushes
            if colour_pair and material_paths[0] != material_paths[1]:
                raise WorkerError("Multiple colour-painted Cura models require the same signed material.")
            modes, model_atlas_modes = set(), []
            for model, pair in zip(_placed_models, brush_pairs, strict=True):
                if pair is None and (_expanded_model_brushes or (
                        colour_pair and plate.colour_plain_companions_qualified)):
                    model_atlas_modes.append(None)
                    continue
                if not isinstance(pair, tuple) or len(pair) != 2:
                    raise WorkerError("Cura needs a qualified brush atlas per painted model.")
                mode = validate_cura_brush_pair(model, *pair, colour=colour_pair,
                    require_single_semantic=not colour_pair and not _expanded_model_brushes,
                    require_semantic=not colour_pair,
                    allow_support_companion=colour_pair and plate.colour_support_companions_qualified)
                modes.update(mode.split("+"))
                model_atlas_modes.append(mode)
            atlas_modes = set(model_atlas_modes) - {None}
            if colour_pair and atlas_modes != {"extruder"}:
                support_atlases = atlas_modes == {"extruder+support"} or (
                    atlas_modes == {"extruder", "extruder+support"} and plate.mixed_model_colour_support_qualified)
                if "support" in atlas_modes:
                    support_atlases = "extruder" in modes and plate.colour_support_companions_qualified
                if (not support_atlases or not plate.colour_pair_support_qualified
                        or len(_placed_models) > (plate.multi_model_colour_support_limit or 2)):
                    raise WorkerError("This Cura colour and support painting combination is not qualified.")
            if not modes:
                raise WorkerError("Cura painted plate needs at least one brush atlas.")
            if "support" not in modes and (automatic_supports or (
                    profile_binding and profile_binding.settings.get("support_enable"))):
                raise WorkerError("Automatic supports require support paint on the multi-model Cura plate.")
            brush_mode = "+".join(sorted(modes))
            supports = automatic_supports
        if any(v is not None for v in (_object_walls, _object_infill, _object_support, _object_fuzzy, _object_shells)):
            if not plate.object_wall_qualified:
                raise WorkerError("Whole-object settings are not qualified for this signed Cura runtime.")
            mesh_settings = {}
        bounds, model_xyz = [], []
        scratch = Path(scratch_root)
        face_limit = _queued_face_limit if _queued_face_limit is not None else 100_000
        if _placed_brush is not None or model_brushes:
            face_limit = min(face_limit, MAX_CURA_BRUSH_FACES)
        remaining = face_limit
        trailing = []
        for index, raw in enumerate(_placed_models):
            transformed, faces = native_placed_stl(
                plate, raw, remaining_faces=remaining, face_limit=face_limit, xy_bounds=bounds if dual or model_brushes or _prepared_nozzle is True else None,
                xyz_bounds=model_xyz if has_volumes else None,
            )
            remaining -= faces
            name = f"model_{index}.stl" if index else "input.stl"
            if _object_walls is not None and _object_walls[index] is not None:
                mesh_settings[name] = {"wall_line_count": _object_walls[index]}
            if _object_shells is not None and (layers := _object_shells[index]) is not None:
                mesh = mesh_settings.setdefault(name, {})
                if "top_shell_layers" in layers:
                    mesh["top_layers"] = layers["top_shell_layers"]
                if "bottom_shell_layers" in layers:
                    mesh["bottom_layers"] = mesh["initial_bottom_layers"] = layers["bottom_shell_layers"]
            if _object_infill is not None and _object_infill[index] is not None:
                from .cura_profile_binding import nozzle_density_settings
                derived = nozzle_density_settings(profile_binding.tools[0]["infill_line_width"],
                                                  _object_infill[index], sparse_infill_pattern)
                mesh_settings.setdefault(name, {}).update(derived)
            if _object_support is not None and _object_support[index] is not None:
                mesh_settings.setdefault(name, {})["support_enable"] = _object_support[index]
            if _object_fuzzy is not None and _object_fuzzy[index] is not None:
                from .cura_runner import CURA_OBJECT_EXTERNAL_FUZZY
                texture = CURA_OBJECT_EXTERNAL_FUZZY if _object_fuzzy[index] else {"magic_fuzzy_skin_enabled": False}
                mesh_settings.setdefault(name, {}).update(texture)
            with (scratch / name).open("xb") as output:
                output.write(transformed)
            if model_brushes and brush_pairs[index] is not None:
                for suffix, data in zip(("uv", "png"), brush_pairs[index], strict=True):
                    with (scratch / Path(name).with_suffix("." + suffix)).open("xb") as output:
                        output.write(data)
            if index:
                trailing.append((name, _placed_tools[index] if dual and not _placed_colour else 0))
        if dual and not _placed_colour:
            from .cura_toolpath_audit import separated_cura_wall_regions
            regions = separated_cura_wall_regions(bounds)
            bound_options["_first_tool"] = _placed_tools[0]
        if model_brushes:
            from .cura_toolpath_audit import separated_cura_wall_regions
            regions = separated_cura_wall_regions(bounds)
        if _placed_tower is not None:
            if brush_mode == "extruder+support":
                tower_ok = (plate.colour_pair_support_tower_qualified if colour_pair
                            else plate.colour_support_tower_qualified)
            else:
                tower_ok = plate.colour_pair_tower_qualified if colour_pair else plate.colour_tower_qualified
            if _placed_colour and not tower_ok:
                raise WorkerError("Colour paint and a prime tower are not qualified for this signed Cura profile.")
            _placed_tower = preview_tower_position(_placed_tower)
            prime_tower_xy, tower_region = native_prime_tower(plate, _placed_tower, bounds)
            if "tools" in _placed_tower:
                if profile_binding is None or set(profile_binding.tools) != {0, 1}:
                    raise WorkerError("Cura prime tower controls need two signed native tools.")
                keys = {"min_volume_mm3": "prime_tower_min_volume", "wipe_inactive_nozzle": "prime_tower_wipe_enabled"}
                tower_controls = {tool: {keys[key]: value for key, value in row.items()}
                                  for tool, row in enumerate(_placed_tower["tools"])}
                profile_binding = replace(profile_binding, tools={
                    tool: {**settings, **tower_controls[tool]} for tool, settings in profile_binding.tools.items()
                })
                bound_options["_profile_binding"] = profile_binding
            prime_tower = True
        if has_volumes:
            # Qualified support masks may explicitly request automatic
            # supports; do not reset that option while adding the infill mesh.
            if brush_mode is None:
                supports = False
            mesh_settings = {}
            raw_volumes = (*_placed_cutters, _placed_infill[0]) if has_infill_modifier else _placed_cutters
            if has_infill_modifier:
                bound_options["_infill_region_density"] = preview_infill_density(_placed_infill[1])
            unpainted = _placed_brush is None and _placed_model_brushes is None
            wide_cutter_budget = (
                (unpainted and (not has_infill_modifier or plate.rounded_cutters_infill_qualified))
                or (seam_cutters and brush_mode == "seam"
                    and (plate.rounded_seam_cutters_infill_qualified if has_infill_modifier
                         else plate.rounded_seam_cutters_qualified))
            )
            for index, raw in enumerate(raw_volumes, start=len(_placed_models)):
                is_infill = has_infill_modifier and index == len(_placed_models) + len(raw_volumes) - 1
                face_limit = (MAX_CURA_INFILL_MODIFIER_FACES if is_infill else
                              MAX_CURA_ROUNDED_CUTTER_FACES if wide_cutter_budget else MAX_CURA_CUTTER_FACES)
                xyz = []
                try:
                    transformed, faces = native_placed_stl(
                        plate, raw, remaining_faces=min(remaining, face_limit),
                        xyz_bounds=xyz, nonprinting=True,
                    )
                except CuraPlacementError as exc:
                    raise CuraVolumePlacementError("The Cura volume does not fit the signed bed.") from exc
                check_volume_overlap(xyz[0], model_xyz[0], infill=is_infill)
                remaining -= faces
                name = f"model_{index}.stl"
                with (scratch / name).open("xb") as output:
                    output.write(transformed)
                trailing.append((name, 0))
                if not is_infill:
                    mesh_settings[name] = {"cutting_mesh": True, "anti_overhang_mesh": True}
        if _placed_brush is not None:
            # The placement conversion preserves triangle order and winding;
            # fixed sibling names are the signed Cura 5.14 CLI contract.
            for suffix, payload in (("uv", uv), ("png", png)):
                with (scratch / ("input." + suffix)).open("xb") as output:
                    output.write(payload)
        extra_models = tuple(trailing)
        bound_options["_preserve_placement"] = True
    if (top_surface_pattern is not None or bottom_surface_pattern is not None) and not plate.object_wall_qualified:
        from .cura_profile_binding import CuraExteriorSurfaceProfileError

        raise CuraExteriorSurfaceProfileError("This signed Cura plate has no exterior surface qualification.")
    if plate_process and not plate.object_wall_qualified:
        from .cura_profile_binding import CuraPlateProcessProfileError

        raise CuraPlateProcessProfileError("This signed Cura plate has no plate process qualification.")
    if sparse_infill_pattern is not None and not plate.object_wall_qualified:
        from .cura_profile_binding import CuraInfillPatternProfileError

        raise CuraInfillPatternProfileError("This signed Cura plate has no sparse infill pattern qualification.")
    if seam_position is not None:
        from .cura_profile_binding import CuraSeamProfileError

        if not plate.object_wall_qualified or (seam_position == "rear" and
                profile_binding.settings.get("z_seam_y") != plate.depth / 2):
            raise CuraSeamProfileError("The signed Cura plate geometry does not qualify for seam position.")
    if ironing_type is not None and not plate.object_wall_qualified:
        from .cura_profile_binding import CuraIroningProfileError

        raise CuraIroningProfileError("This signed Cura release has no ironing qualification.")
    if adhesion == "raft" and _nozzle_plate_controls is not None and not plate.object_wall_qualified:
        raise WorkerError("This signed Cura release has no raft adhesion qualification.")
    if support_placement == "buildplate" and not plate.object_wall_qualified:
        raise WorkerError("This signed Cura release has no build-plate-only support qualification.")
    if support_structure == "tree" and not plate.object_wall_qualified:
        from .cura_profile_binding import CuraTreeProfileError

        raise CuraTreeProfileError("This signed Cura release has no tree support qualification.")
    if _nozzle_plate_controls is not None and "adaptive_layers" in controls:
        adaptive_layers = controls["adaptive_layers"]
        if adaptive_layers:
            if not plate.object_wall_qualified:
                raise CuraAdaptiveProfileError("This signed Cura release has no adaptive-layer qualification.")
            adaptive_variation = adaptive_schedule_variation(layer_height, profile_binding.tools[0]["machine_nozzle_size"])
    if spiral_vase:
        if not plate.object_wall_qualified or profile_binding is None or plain_nozzle:
            raise WorkerError("This Cura source does not qualify for Spiral vase.")
        base = profile_binding.settings
        bottom = max(base.get("bottom_layers", 0), base.get("initial_bottom_layers", 0))
        if type(bottom) is not int or not 1 <= bottom <= 20:
            raise WorkerError("Cura Spiral vase needs a verified solid bottom.")
        spiral = {key: base[key] for key in ("magic_spiralize", "smooth_spiralized_contours",
                                             "wall_line_count", "top_layers", "infill_sparse_density",
                                             "bottom_layers", "initial_bottom_layers")}
    report = run_staged_acceptance(
        runtime, Path(scratch_root), machine_id=machine_id,
        layer_height=layer_height, extruder_count=extruder_count,
        extra_models=extra_models, infill_density=infill_density,
        wall_count=wall_count, supports=supports,
        mesh_settings=mesh_settings,
        tool_temperatures=tool_temperatures,
        tool_retractions=tool_retractions,
        fuzzy_skin=fuzzy_skin, adaptive_layers=adaptive_layers,
        adaptive_variation=adaptive_variation, adhesion=adhesion,
        prime_tower=prime_tower, prime_tower_xy=prime_tower_xy,
        timeout_seconds=timeout_seconds, _runtime_lease_fd=_runtime_lease_fd,
        **({"_queued_job": True} if _queued_face_limit is not None else {}), **bound_options,
    )
    # Re-admit the exact runtime after slicing: fail if any source resource,
    # executable, library, provenance or independent qualification changed.
    checked_runtime, checked_record = read_candidate(store_root, version)
    if checked_runtime != runtime or checked_record != record:
        raise WorkerError("Cura installed runtime changed during slicing.")
    if (report.get("version") != version or report.get("status") != "completed"
            or report.get("candidate_only") is not True):
        raise WorkerError("Installed Cura candidate did not complete normally.")
    evidence = {"brush_modes": brush_mode.split("+")} if brush_mode else {}
    if _tool_standby is not None:
        evidence["tool_standby"] = [profile_binding.tools[tool].get("material_standby_temperature")
                                    for tool in (0, 1)]
    if _prepared_nozzle is True:
        from .cura_toolpath_audit import audit_cura_prepared_nozzle

        audit_options = {}
        if _nozzle_plate_controls is not None or _nozzle_brush_adhesion is not None:
            # A support atlas can enforce deposition even with auto support off.
            audit_options = {"adhesion": adhesion, "supports": None if (
                manual_support or (_nozzle_brush_adhesion is not None and "support" in brush_mode.split("+"))
            ) else supports}
        if adhesion == "raft":
            audit_options["raft_line_width"] = max(profile_binding.tools[0][f"raft_{stage}_line_width"]
                                                   for stage in ("base", "interface", "surface"))
            from itertools import accumulate

            settings = profile_binding.tools[0]
            audit_options["raft_heights"] = tuple(accumulate([
                settings["raft_base_thickness"],
                *[settings["raft_interface_thickness"]] * settings["raft_interface_layers"],
                *[settings["raft_surface_thickness"]] * settings["raft_surface_layers"],
            ]))
        if _object_support is not None:
            default_support = supports if supports is not None else profile_binding.settings.get("support_enable", False)
            # Cura may join support islands for nearby models. Keep the existing
            # signed-bed/support-tool audit, but only assert no supports if every
            # printable mesh's effective setting is off.
            audit_options["supports"] = any(default_support if value is None else value for value in _object_support)
            evidence["object_support"] = _object_support
        if _object_fuzzy is not None:
            from .cura_runner import CURA_OBJECT_EXTERNAL_FUZZY
            thickness = CURA_OBJECT_EXTERNAL_FUZZY["magic_fuzzy_skin_thickness"]
            audit_options["object_texture_mm"] = [thickness if active else 0 for active in _object_fuzzy]
            evidence["object_fuzzy"] = _object_fuzzy
        evidence["nozzle_model_wall_moves"] = audit_cura_prepared_nozzle(
            Path(scratch_root) / "output.gcode", plate,
            profile_binding.tools[0]["skirt_brim_line_width"] * (
                profile_binding.tools[0]["initial_layer_line_width_factor"] / 100 if plain_nozzle else 1
            ), bounds,
            **audit_options,
        )

    if spiral_vase:
        from .cura_toolpath_audit import audit_cura_spiral_vase

        if any(scope.get(key) != value for scope in (report["controls"], report["tool_settings"].get(0, {}))
               for key, value in spiral.items()):
            raise WorkerError("Cura did not consume the native Spiral vase settings.")
        audit_cura_spiral_vase(Path(scratch_root) / "output.gcode", bottom_layers=bottom)

    if _nozzle_plate_controls is not None:
        settings = report["controls"]
        tool_settings = report["tool_settings"].get(0, {})
        if top_surface_pattern is not None or bottom_surface_pattern is not None:
            from .cura_runner import _NOZZLE_EXTERIOR_BOUNDS, _NOZZLE_EXTERIOR_FLAGS, _NOZZLE_EXTERIOR_PATTERNS

            expected = profile_binding.settings
            keys = expected.keys() & (_NOZZLE_EXTERIOR_PATTERNS | _NOZZLE_EXTERIOR_FLAGS | _NOZZLE_EXTERIOR_BOUNDS.keys())
            if any(scope.get(key) != expected[key] for scope in (settings, tool_settings) for key in keys):
                raise WorkerError("Cura did not use the requested native exterior surface settings.")
        if plate_process:
            from .cura_profile_binding import (
                _NOZZLE_PLATE_COUNT_MAP, _NOZZLE_PLATE_HEIGHT_MAP, _NOZZLE_PLATE_SPEED_MAP, _NOZZLE_PLATE_WIDTH_MAP,
            )

            native_keys = {target for field, targets in _NOZZLE_PLATE_COUNT_MAP.items()
                           if field in plate_process for target in targets}
            native_keys.update(target for field, target in (_NOZZLE_PLATE_HEIGHT_MAP | _NOZZLE_PLATE_SPEED_MAP | _NOZZLE_PLATE_WIDTH_MAP).items()
                               if field in plate_process)
            if "skin_width_percent" in plate_process:
                native_keys.update(("roofing_line_width", "flooring_line_width"))
            if any(scope.get(key) != profile_binding.settings[key] for key in native_keys for scope in (settings, tool_settings)):
                raise WorkerError("Cura did not use the requested native plate process settings.")
            derived = {target for field, target in (("support_threshold_angle", "support_angle"),
                                                    ("support_top_z_distance", "support_top_distance"),
                                                    ("support_bottom_z_distance", "support_bottom_distance"))
                       if field in plate_process}
            if {"support_interface_top_density", "support_interface_bottom_density"} & plate_process.keys():
                derived.update(("support_roof_line_distance", "support_bottom_line_distance"))
            if "support_interface_top_layers" in plate_process:
                derived.update(("support_roof_enable", "support_roof_height"))
            if "support_interface_bottom_layers" in plate_process:
                derived.update(("support_bottom_enable", "support_bottom_height"))
            if "outer_wall_width_percent" in plate_process:
                derived.update(("support_xy_distance", "support_xy_distance_overhang"))
            if "initial_layer_width_percent" in plate_process:
                derived.update(("initial_layer_line_width_factor", "brim_line_count", "support_brim_line_count"))
            if adhesion == "skirt":
                if "skirt_distance" in plate_process:
                    derived.update(("skirt_gap", "skirt_height"))
                if "skirt_loops" in plate_process:
                    derived.update(("skirt_line_count", "skirt_brim_minimal_length"))
            if adhesion == "brim" and "brim_width" in plate_process:
                derived.update(("brim_width", "brim_line_count"))
            if any(tool_settings.get(key) != profile_binding.tools[0][key] for key in derived):
                raise WorkerError("Cura did not use the requested native support or adhesion settings.")
        if sparse_infill_pattern is not None or {"sparse_infill_density", "sparse_infill_width_percent"} & plate_process.keys():
            expected = profile_binding.tools[0]
            for scope in (settings, tool_settings):
                if (scope.get("infill_pattern") != expected["infill_pattern"]
                        or any(scope.get(key) != expected[key] for key in ("infill_angles", "infill_line_distance",
                                                                         "infill_sparse_density", "infill_line_width"))):
                    raise WorkerError("Cura did not use the requested native sparse infill pattern.")
        if seam_position is not None:
            from .cura_profile_binding import _NOZZLE_SEAM_TYPES

            for scope in (settings, tool_settings):
                if (scope.get("z_seam_type") != _NOZZLE_SEAM_TYPES[seam_position]
                        or scope.get("z_seam_relative") is not (seam_position == "rear")
                        or (seam_position == "rear" and
                            (scope.get("z_seam_x"), scope.get("z_seam_y")) != (0, plate.depth / 2))):
                    raise WorkerError("Cura did not use the requested native seam position.")
        if ironing_type is not None:
            for scope in (settings, tool_settings):
                if (scope.get("ironing_enabled") is not (ironing_type != "no ironing")
                        or scope.get("ironing_only_highest_layer") is not (ironing_type == "topmost")
                        or scope.get("ironing_inset") != profile_binding.settings["ironing_inset"]):
                    raise WorkerError("Cura did not use the requested native ironing mode.")
        if ("support_placement" in controls and
                (tool_settings.get("support_type") != support_placement
                 or (support_placement == "buildplate" and settings.get("support_type") != support_placement))):
            raise WorkerError("Cura did not use the requested native support placement.")
        if (settings.get("adhesion_type") != adhesion or settings.get("support_enable") is not supports
                or ("adaptive_layers" in controls and settings.get("adaptive_layer_height_enabled") is not adaptive_layers)
                or (adaptive_layers and settings.get("adaptive_layer_height_variation") != adaptive_variation)
                or ((supports or "support_structure" in controls) and
                    report["tool_settings"].get(0, {}).get("support_structure") != support_structure)):
            raise WorkerError("Cura did not use the requested native plate controls.")
        evidence["nozzle_plate_controls"] = controls
    if _nozzle_brush_adhesion is not None:
        if (brush_mode != _prepared_nozzle_brush or report["controls"].get("adhesion_type") != adhesion
                or report["controls"].get("support_enable") is not supports):
            raise WorkerError("Cura did not use the qualified brush and model adhesion settings.")
        evidence["nozzle_brush_adhesion"] = adhesion
    if colour_pair:
        from .cura_toolpath_audit import audit_cura_multi_model_colour_walls
        by_model = audit_cura_multi_model_colour_walls(
            Path(scratch_root) / "output.gcode", regions, offsets=plate.tool_offsets,
            support_tool=0 if brush_mode == "extruder+support" else None,
            painted=tuple(bool(mode and mode.startswith("extruder")) for mode in model_atlas_modes),
        )
        evidence["painted_model_tool_wall_moves"] = by_model
        evidence["painted_model_wall_moves"] = [sum(pair) for pair in by_model]
        evidence["painted_tool_wall_moves"] = [sum(pair[t] for pair in by_model) for t in (0, 1)]
        evidence["placed_tool_offsets"] = plate.tool_offsets
    elif _placed_colour:
        from .cura_toolpath_audit import audit_cura_colour_walls
        evidence["painted_tool_wall_moves"] = audit_cura_colour_walls(
            Path(scratch_root) / "output.gcode", bounds[0], offsets=plate.tool_offsets,
            support_tool=0 if brush_mode == "extruder+support" else None,
        )
        evidence["placed_tool_offsets"] = plate.tool_offsets
    if has_volumes:
        from .cura_toolpath_audit import inspect_cura_gcode_tools
        walls = 0

        def count_wall(tool, _start, _end):
            nonlocal walls
            if tool != 0:
                raise WorkerError("Unexpected Cura tool after cutting a single-tool model.")
            walls += 1

        result = inspect_cura_gcode_tools(Path(scratch_root) / "output.gcode", _observe_wall=count_wall)
        if walls < 3 or set(result["deposition_moves"]) != {0}:
            raise CuraVolumePlacementError("No printable model walls remain after applying the Cura volume.")
        if _placed_cutters:
            evidence["negative_cutter_count"] = len(_placed_cutters)
        if has_infill_modifier:
            evidence["infill_modifier_density"] = bound_options["_infill_region_density"]
    if model_brushes and not colour_pair:
        from .cura_toolpath_audit import audit_cura_placed_tool_walls
        walls = audit_cura_placed_tool_walls(Path(scratch_root) / "output.gcode", regions, [0] * len(regions))
        evidence["painted_model_wall_moves"] = [item["outer_wall_moves"] for item in walls]
    elif regions is not None and not colour_pair:
        from .cura_toolpath_audit import audit_cura_placed_tool_walls
        evidence["placed_tool_evidence"] = audit_cura_placed_tool_walls(
            Path(scratch_root) / "output.gcode", regions, _placed_tools, offsets=plate.tool_offsets,
        )
        evidence["placed_tool_offsets"] = plate.tool_offsets
    if tower_region is not None:
        if tower_controls is not None and any(
                report["tool_settings"].get(tool, {}).get(key) != value
                for tool, controls in tower_controls.items() for key, value in controls.items()):
            raise WorkerError("Cura did not apply the requested native per-tool prime tower settings.")
        from .cura_toolpath_audit import audit_cura_prime_tower
        evidence["prime_tower_evidence"] = audit_cura_prime_tower(
            Path(scratch_root) / "output.gcode", tower_region, offsets=plate.tool_offsets,
            clear_support=brush_mode == "extruder+support",
        )
    return {
        **report, **evidence,
        "engine": "cura",
        "source_receipt_sha256": record["source_receipt_sha256"],
        "candidate_only": True,
        **({"profile_sources": profile_binding.sources} if profile_binding else {}),
    }


def main(argv=None):
    """Offline native qualification only; never available to printer send."""
    import argparse
    import json
    import re

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", required=True, type=Path, help="Qualified Cura version-store root")
    parser.add_argument("--version", required=True)
    parser.add_argument("--scratch", required=True, type=Path, help="Contains the source input.stl")
    parser.add_argument("--machine", required=True, help="Exact official machine definition ID")
    parser.add_argument("--quality", help="Version-scoped signed quality resource selector")
    parser.add_argument("--material", action="append", default=[], metavar="TOOL:RESOURCE")
    parser.add_argument("--extruders", type=int, default=1)
    parser.add_argument("--layer-height", type=float)
    args = parser.parse_args(argv)
    materials = {}
    for entry in args.material:
        tool, separator, resource = entry.partition(":")
        if (not separator or not re.fullmatch(r"(?:0|[1-9]|1[0-5])", tool)
                or int(tool) in materials or not resource):
            parser.error("Material selections must be unique numeric TOOL:RESOURCE pairs.")
        materials[int(tool)] = resource
    # Operators use this inside the app's isolated Linux AMD64 worker. The
    # fixture cannot open outgoing connections or submit the generated G-code.
    from .combined_service import block_worker_outbound_connections
    block_worker_outbound_connections()
    report = run_qualified_cura_offline(
        args.store, args.version, args.scratch, machine_id=args.machine,
        quality_path=args.quality, material_paths=materials or None,
        extruder_count=args.extruders, layer_height=args.layer_height,
    )
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
