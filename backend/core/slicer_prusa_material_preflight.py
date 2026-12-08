"""Prepare a complete Prusa MMU *offline research* job from private assets.

This is an intermediate artefact, not worker admission or printer submission.
The normal production worker continues to reject these multi-material 3MFs.
Every native input and physical/logical tool binding is explicit and immutable.
"""
from .slicer_prusa_filament_palette import compile_prusa_filament_palette
from .slicer_prusa_machine_topology import prusa_machine_topology
from .slicer_prusa_multitool_project import build_prusa_multitool_candidate
from .slicer_prusa_native_resolution import resolved_prusa_profile
from .slicer_prusa_purge import compile_prusa_purge_matrix
from .slicer_prusa_process_settings import apply_prusa_process_overrides
from .slicer_prusa_wipe_tower import add_prusa_native_wipe_tower
from .slicer_profiles import SlicerProfileError
from .slicer_independent_plate import (
    audit_independent_objects, enable_object_labels, plain_multifilament_models,
)
from slicer_worker.prusa_material_validation import validate_prusa_material_candidate


def prepare_prusa_offline_mmu_candidate(
    *, owner_id, printer_profile, process_profile, filament_profiles,
    rows, tools, purge_matrix, tower_xy, bed_width, bed_depth,
    process_overrides=None, display_colours=None
):
    """Return a validated candidate, not a user-uploadable/dispatchable job.

    The exact selected native tool sequence is one-based; filament profiles
    are ordered T0..Tn-1, not in model order. A distinct owned profile must
    be selected for every native logical tool, including unused MMU slots.
    """
    if (type(owner_id) is not int or owner_id < 1 or
            printer_profile.owner_id != owner_id or
            process_profile.owner_id != owner_id or
            printer_profile.kind != "printer" or
            process_profile.kind != "process" or
            printer_profile.engine != "prusaslicer" or
            process_profile.engine != "prusaslicer" or
            process_profile.engine_version != printer_profile.engine_version):
        raise SlicerProfileError("Prusa MMU candidate requires privately owned matching profiles.")
    if (not isinstance(filament_profiles, (tuple, list)) or
            any(p.owner_id != owner_id or p.kind != "filament" or
                p.engine != "prusaslicer" or p.engine_version != printer_profile.engine_version for p in filament_profiles)):
        raise SlicerProfileError("Every Prusa MMU filament preset must be owned and native.")
    if (not isinstance(rows, (tuple, list)) or not isinstance(tools, (tuple, list)) or
            len(rows) != len(tools) or not 2 <= len(rows) <= 200 or
            any(type(tool) is not int for tool in tools) or
            not isinstance(tower_xy, (list, tuple)) or len(tower_xy) != 2):
        raise SlicerProfileError("Prusa MMU models, tools or wipe tower are incomplete.")
    # Check all metadata ownership and kinds *before* reading any asset.
    printer = resolved_prusa_profile(printer_profile)
    process = apply_prusa_process_overrides(
        resolved_prusa_profile(process_profile),
        {} if process_overrides is None else process_overrides)
    filaments = [resolved_prusa_profile(p) for p in filament_profiles]
    topology = prusa_machine_topology(printer)
    if topology["kind"] != "single_nozzle_changer":
        raise SlicerProfileError("This research route is for an MMU changer, not XL independent tools.")
    if len(filaments) != topology["logical_tool_count"]:
        raise SlicerProfileError("Each native MMU tool requires its own owned filament preset.")
    if plain_multifilament_models([item for item, _ in rows]):
        process, _ = enable_object_labels(process, "prusaslicer", filament=b"")
    palette = compile_prusa_filament_palette(printer, filaments, display_colours=display_colours)
    print_settings = compile_prusa_purge_matrix(printer, process, purge_matrix)
    project, assigned = build_prusa_multitool_candidate(
        rows, printer_ini=printer, tools=tools,
        bed_width=bed_width, bed_depth=bed_depth)
    project = add_prusa_native_wipe_tower(
        project, x_mm=tower_xy[0], y_mm=tower_xy[1], rotation_deg=0,
        bed_width=bed_width, bed_depth=bed_depth)
    receipt = validate_prusa_material_candidate(
        project, printer_ini=printer, tools=tools,
        tower=(tower_xy[0], tower_xy[1], 0, bed_width, bed_depth))
    if (receipt["objects"] != len(rows) or not receipt["wipe_tower"] or
            tuple(sorted(set(tools))) != assigned["selected_tools"]):
        raise SlicerProfileError("Prusa MMU native candidate verification failed.")
    return {
        "model": project, "printer": printer, "filament": palette,
        "process": print_settings, "expected_tools": assigned["selected_tools"],
        "topology": topology["kind"],
        "research_only": True, "tower": (tower_xy[0],tower_xy[1],0,bed_width,bed_depth),
    }


def prepare_prusa_offline_xl_candidate(
    *, owner_id, printer_profile, process_profile, filament_profiles,
    rows, tools, bed_width, bed_depth, process_overrides=None, display_colours=None
):
    """Research-only independent-toolhead model assignment, no MMU purge.

    Do not synthesize changer purge/tower settings for an XL; tool pickup,
    physical offsets and firmware start codes need independent qualification.
    """
    if (type(owner_id) is not int or owner_id < 1 or
            printer_profile.owner_id != owner_id or
            process_profile.owner_id != owner_id or
            printer_profile.kind != "printer" or
            process_profile.kind != "process" or
            printer_profile.engine != "prusaslicer" or
            process_profile.engine != "prusaslicer" or
            process_profile.engine_version != printer_profile.engine_version or
            not isinstance(filament_profiles, (tuple, list)) or
            any(p.owner_id != owner_id or p.kind != "filament" or
                p.engine != "prusaslicer" or p.engine_version != printer_profile.engine_version for p in filament_profiles)):
        raise SlicerProfileError("Prusa XL/INDX candidate requires privately owned native profiles.")
    if (not isinstance(rows, (tuple, list)) or not isinstance(tools, (tuple, list)) or
            len(rows) != len(tools) or not 2 <= len(rows) <= 200 or
            any(type(tool) is not int for tool in tools)):
        raise SlicerProfileError("Prusa independent-head model/tool assignment is incomplete.")
    printer = resolved_prusa_profile(printer_profile)
    process = apply_prusa_process_overrides(
        resolved_prusa_profile(process_profile),
        {} if process_overrides is None else process_overrides)
    filaments = [resolved_prusa_profile(p) for p in filament_profiles]
    topology = prusa_machine_topology(printer)
    if (topology["kind"] not in ("independent_tools", "indx") or
            len(filaments) != topology["logical_tool_count"]):
        raise SlicerProfileError("Prusa XL candidate needs one preset per independent toolhead.")
    if plain_multifilament_models([item for item, _ in rows]):
        process, _ = enable_object_labels(process, "prusaslicer", filament=b"")
    palette = compile_prusa_filament_palette(printer, filaments, display_colours=display_colours)
    project, assignment = build_prusa_multitool_candidate(
        rows, printer_ini=printer, tools=tools,
        bed_width=bed_width, bed_depth=bed_depth)
    receipt = validate_prusa_material_candidate(
        project, printer_ini=printer, tools=tools)
    if (receipt["objects"] != len(rows) or receipt["wipe_tower"] or
            assignment["selected_tools"] != tuple(sorted(set(tools)))):
        raise SlicerProfileError("Prusa independent native candidate verification failed.")
    return {
        "model": project, "printer": printer, "filament": palette,
        "process": process, "expected_tools": assignment["selected_tools"],
        "topology": topology["kind"], "research_only": True,
    }


def slice_prusa_offline_mmu_candidate(job_id, **prepared_settings):
    """Authenticated, ephemeral G-code research. Never persists or dispatches.

    Ownership is rechecked by the full preflight BEFORE any worker request;
    this entry point is intentionally not linked to SliceJob or printer APIs.
    """
    from .slicer_worker_client import run_remote_job
    from slicer_worker.prusa_material_gcode_audit import audit_prusa_material_model_gcode
    candidate = prepare_prusa_offline_mmu_candidate(**prepared_settings)
    output = run_remote_job(
        job_id, "prusaslicer", prepared_settings["printer_profile"].engine_version,
        candidate["model"], candidate["printer"], candidate["filament"],
        candidate["process"], model_format="3mf",
        prusa_offline_mmu={"tools":list(prepared_settings["tools"]),
                           "tower":list(candidate["tower"])},
    )
    # Defence in depth: the isolated worker has already checked this same
    # material-to-object relationship, but transport returns arbitrary bytes.
    audit_prusa_material_model_gcode(
        output,candidate["model"],printer_ini=candidate["printer"],
        tools=list(prepared_settings["tools"]),tower=list(candidate["tower"]),
        process_ini=candidate["process"])
    if plain_multifilament_models([item for item, _ in prepared_settings["rows"]]):
        audit_independent_objects(output, len(prepared_settings["rows"]))
    # MMU modifier meshes are audited by the ordinary typed-volume project
    # validator and the independent native material-deposition guard above.
    # Per-Object layer-height ranges remain disabled for this pinned MMU
    # runtime after its genuine CLI produced no G-code for either
    # layer-only or layer-plus-modifier input.
    return output


def slice_prusa_offline_xl_candidate(job_id, **prepared_settings):
    """Ephemeral independent-XL toolhead research; no model or G-code persisted."""
    from .slicer_worker_client import run_remote_job
    from slicer_worker.prusa_material_gcode_audit import audit_prusa_material_model_gcode
    candidate=prepare_prusa_offline_xl_candidate(**prepared_settings)
    output=run_remote_job(
        job_id,"prusaslicer",prepared_settings["printer_profile"].engine_version,
        candidate["model"],candidate["printer"],candidate["filament"],
        candidate["process"],model_format="3mf",
        prusa_offline_xl={"tools":list(prepared_settings["tools"])})
    audit_prusa_material_model_gcode(
        output,candidate["model"],printer_ini=candidate["printer"],
        tools=list(prepared_settings["tools"]),process_ini=candidate["process"])
    # Native multi-head 3MF may retain object-specific layer ranges. Do not
    # accept a successful CLI exit if the requested Z schedule was ignored
    # on a particular model. The existing spatial auditor measures actual
    # moving extrusion within each original object's independent footprint.
    rows = prepared_settings["rows"]
    if plain_multifilament_models([item for item, _ in rows]):
        audit_independent_objects(output, len(rows))
    if any(isinstance(row.get("variable_layer_profile"), dict) and
           row["variable_layer_profile"].get("bands") for row, _ in rows):
        from .slicer_prusa_native_resolution import parse_prusa_profile
        from .slicer_prusa_spatial_layers import audit_prusa_multi_object_layer_ranges
        process_settings = parse_prusa_profile(candidate["process"], "process")
        try:
            base_layer_mm = float(process_settings["layer_height"])
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise SlicerProfileError(
                "Prusa multi-head variable layers need a numeric process layer height."
            ) from exc
        try:
            audit_prusa_multi_object_layer_ranges(
                output, list(rows), bed_width=prepared_settings["bed_width"],
                bed_depth=prepared_settings["bed_depth"],
                base_layer_mm=base_layer_mm)
        except (ValueError, TypeError, OverflowError) as exc:
            raise SlicerProfileError(
                "Native Prusa output did not preserve each requested object layer schedule."
            ) from exc
    return output


def prepare_prusa_offline_colour_candidate(
    *, owner_id, printer_profile, process_profile, filament_profiles,
    rows, tools, purge_matrix, tower_xy, bed_width, bed_depth,
    colour_slot=None, colour_tool=None, colour_tool_indices=None,
    process_overrides=None, display_colours=None
):
    """Compile exactly one fingerprinted MMU front-painted STL with private profiles."""
    if (type(owner_id) is not int or owner_id<1 or
            not isinstance(rows,(list,tuple)) or len(rows)!=1 or
            not isinstance(tools,(list,tuple)) or list(tools)!=[1] or
            not isinstance(tower_xy,(list,tuple)) or len(tower_xy)!=2):
        raise SlicerProfileError("Prusa painted MMU selection needs one T0 model and native wipe tower.")
    if colour_tool_indices is None:
        if (type(colour_slot) is not int or not 0<=colour_slot<16 or
                type(colour_tool) is not int or not 1<=colour_tool<=4):
            raise SlicerProfileError("Prusa native paint swatch and tool are invalid.")
        colour_tool_indices={colour_slot:colour_tool}
    if (not isinstance(colour_tool_indices,dict) or
            not 1<=len(colour_tool_indices)<=2 or
            any(type(slot) is not int or not 0<=slot<16 or
                type(tool) is not int or not 1<=tool<=4
                for slot,tool in colour_tool_indices.items()) or
            len(set(colour_tool_indices.values()))!=len(colour_tool_indices)):
        raise SlicerProfileError("Prusa painted MMU needs one or two distinct native tools.")

    for kind,profile in (("printer",printer_profile),("process",process_profile)):
        if (profile.owner_id!=owner_id or profile.kind!=kind or
                profile.engine!="prusaslicer" or
                profile.engine_version!=printer_profile.engine_version):
            raise SlicerProfileError("Prusa painted native printer or process profile is not owned.")
    if (not isinstance(filament_profiles,(list,tuple)) or
            any(profile.owner_id!=owner_id or profile.kind!="filament" or
                profile.engine!="prusaslicer" or
                profile.engine_version!=printer_profile.engine_version for profile in filament_profiles)):
        raise SlicerProfileError("Every Prusa painted filament must be owned.")
    row,model=rows[0]
    if not isinstance(row,dict) or not isinstance(model,bytes):
        raise SlicerProfileError("Invalid Prusa native painted model.")
    if (row.get("colour_paint") or {}).get("regions") is None:
        raise SlicerProfileError("Prusa native painting requires a fingerprinted region.")
    printer=resolved_prusa_profile(printer_profile)
    topology=prusa_machine_topology(printer)
    if (topology["kind"]!="single_nozzle_changer" or
            not 2<=topology["logical_tool_count"]<=5 or
            any(tool>=topology["logical_tool_count"] for tool in colour_tool_indices.values()) or
            len(filament_profiles)!=topology["logical_tool_count"]):
        raise SlicerProfileError("Prusa native painting requires a qualified MMU tool palette.")
    process=apply_prusa_process_overrides(
        resolved_prusa_profile(process_profile),
        {} if process_overrides is None else process_overrides)
    filaments=[resolved_prusa_profile(profile) for profile in filament_profiles]
    palette=compile_prusa_filament_palette(printer,filaments,display_colours=display_colours)
    native_process=compile_prusa_purge_matrix(printer,process,purge_matrix)
    from .slicer_prusa_colour_project import build_prusa_colour_candidate
    from .slicer_modifier_volumes import validate_modifier_volumes
    try:
        volumes=validate_modifier_volumes(row.get("modifier_volumes"))
    except (TypeError,ValueError) as exc:
        raise SlicerProfileError("Invalid painted native volumes.") from exc
    fuzz_source=row.get("fuzzy_skin_paint") or {}
    fuzzy=(isinstance(fuzz_source,dict) and bool(fuzz_source.get("regions")))
    if row.get("fuzzy_skin_paint") and not fuzzy:
        raise SlicerProfileError("Prusa selective fuzzy requires native painted facets.")
    seam=bool((row.get("seam_paint") or {}).get("regions"))
    support=bool((row.get("support_paint") or {}).get("regions"))
    if support:
        if (volumes or row.get("variable_layer_profile") or
                len(colour_tool_indices)!=1 or
                next(iter(colour_tool_indices.values()))!=1):
            raise SlicerProfileError(
                "Prusa combined colour/support requires one T1 wall and no other mixed edits.")
        from .slicer_support_painting import validate_support_paint
        try:
            native_enforcer=validate_support_paint(row["support_paint"])
        except (ValueError,TypeError,KeyError) as exc:
            raise SlicerProfileError(
                "Prusa colour/support needs fingerprinted native support patches."
            ) from exc
        if (len(native_enforcer["regions"])!=1 or
                native_enforcer["regions"][0]["slot"]!=0):
            raise SlicerProfileError(
                "Prusa colour/support permits exactly one manual enforcer, not a blocker."
            )
        from .slicer_prusa_process_settings import enable_prusa_painted_support
        native_process=enable_prusa_painted_support(native_process,enforcers_only=True)
    if seam:
        if (volumes or
                row.get("variable_layer_profile") or len(colour_tool_indices)!=1 or
                next(iter(colour_tool_indices.values()))!=1):
            raise SlicerProfileError("Prusa colour plus seam requires T1 and no other mixed edits.")
        from .slicer_prusa_process_settings import qualify_prusa_seam_process
        native_process=qualify_prusa_seam_process(native_process,"random")
    compound=bool(volumes) and len(volumes)==2
    if volumes and (len(colour_tool_indices)!=1 or
                    next(iter(colour_tool_indices.values()))!=1):
        raise SlicerProfileError(
            "The native Prusa painted primitive combination is qualified on T1.")
    if fuzzy and (volumes or len(colour_tool_indices)!=1 or
                  next(iter(colour_tool_indices.values()))!=1 or
                  row.get("variable_layer_profile")):
        raise SlicerProfileError(
            "Prusa MMU coloured fuzzy paint needs one T1 wall and no other combined edits.")
    if compound:
        # Native proof covers only one T1-painted full wall with exactly
        # one box density modifier and one independent, disjoint box cavity.
        if (colour_tool_indices != {next(iter(colour_tool_indices)):1} or
                [v["kind"] for v in volumes] != ["modifier","negative"] or
                any(v["shape"]!="box" or
                    v.get("coordinate_space")!="world" for v in volumes) or
                set(volumes[0]["settings"])!={"sparse_infill_density"} or
                volumes[1]["settings"]):
            raise SlicerProfileError(
                "Prusa painted modifier/cavity requires T1, one infill box and one disjoint negative box.")
    project=build_prusa_colour_candidate(
        row,model,printer_ini=printer,
        colour_tool_indices=colour_tool_indices,
        bed_width=bed_width,bed_depth=bed_depth,
        research_compound=compound or fuzzy or seam or support)
    project=add_prusa_native_wipe_tower(
        project,x_mm=tower_xy[0],y_mm=tower_xy[1],rotation_deg=0,
        bed_width=bed_width,bed_depth=bed_depth)
    tower=(tower_xy[0],tower_xy[1],0,bed_width,bed_depth)
    from slicer_worker.prusa_offline_contract import validate_prusa_offline_colour_inputs
    if len(colour_tool_indices)==2:
        from slicer_worker.prusa_dual_partial import qualified_prusa_dual_colour_mode
        from slicer_worker.runner import WorkerError
        # Palette slot order does not encode source-wall direction. Derive
        # the physical T1/T2 positions from authenticated native facets.
        selected = tuple(colour_tool_indices.values())
        try:
            qualified_prusa_dual_colour_mode(project, selected)
        except WorkerError:
            selected = tuple(reversed(selected))
            try:
                qualified_prusa_dual_colour_mode(project, selected)
            except WorkerError as exc:
                raise SlicerProfileError(
                    "Prusa two-swatch painting requires qualified opposing "
                    "complete or independently split native exterior walls."
                ) from exc
        receipt = validate_prusa_offline_colour_inputs(
            project=project,printer=printer,filament=palette,process=native_process,
            tools=list(selected),tower=list(tower))
    else:
        selected = (next(iter(colour_tool_indices.values())),)
        receipt = validate_prusa_offline_colour_inputs(
            project=project,printer=printer,filament=palette,process=native_process,
            tool=selected[0],tower=list(tower))
    if (receipt["compound_volume"] != compound or
            receipt["colour_fuzzy"] != fuzzy or
            receipt["colour_seam"] != seam or
            receipt["colour_support"] != support):
        raise SlicerProfileError(
            "Prusa native project lost a requested modifier or fuzzy-painted facet.")
    return {"model":project,"printer":printer,"filament":palette,
            "process":native_process,"tower":tower,"tools":selected,
            "compound_volume":compound,
            "colour_fuzzy":fuzzy,
            "colour_seam":seam,
            "colour_support":support,
            "dual_partial":receipt["dual_partial"],
            "partial_wall":receipt.get("partial_wall", False),
            "partial_top":receipt["partial_top"],
            "partial_curved":receipt["partial_curved"],
            "partial_planar_xy":receipt["partial_planar_xy"],
            **({"tool":selected[0]} if len(selected)==1 else {})}


def slice_prusa_offline_colour_candidate(job_id, **prepared):
    """Return genuine authenticated and independently audited painted MMU G-code."""
    from .slicer_worker_client import run_remote_job
    from slicer_worker.prusa_colour_gcode_audit import audit_prusa_offline_colour_gcode
    candidate=prepare_prusa_offline_colour_candidate(**prepared)
    multi=len(candidate["tools"])==2
    selection=({"tools":list(candidate["tools"])} if multi
               else {"tool":candidate["tool"]})
    output=run_remote_job(
        job_id,"prusaslicer",prepared["printer_profile"].engine_version,
        candidate["model"],candidate["printer"],candidate["filament"],
        candidate["process"],model_format="3mf",
        prusa_offline_colour={**selection,"tower":list(candidate["tower"])})
    if multi:
        if candidate["dual_partial"]:
            from slicer_worker.prusa_dual_partial import audit_prusa_dual_partial_gcode
            audit_prusa_dual_partial_gcode(
                output,candidate["model"],printer_ini=candidate["printer"],
                tools=candidate["tools"],tower=candidate["tower"])
        else:
            from slicer_worker.prusa_colour_gcode_audit import audit_prusa_dual_colour_gcode
            audit_prusa_dual_colour_gcode(
                output,candidate["model"],printer_ini=candidate["printer"],
                tools=candidate["tools"],tower=candidate["tower"])
    elif candidate["partial_wall"]:
        from slicer_worker.prusa_partial_surface import audit_prusa_partial_wall_gcode
        audit_prusa_partial_wall_gcode(
            output, candidate["model"], tool=candidate["tool"],
            tower=candidate["tower"])
    elif candidate["partial_top"]:
        from slicer_worker.prusa_top_surface import audit_prusa_partial_top_gcode
        audit_prusa_partial_top_gcode(
            output, candidate["model"], tool=candidate["tool"],
            tower=candidate["tower"])
    elif candidate["partial_curved"]:
        from slicer_worker.prusa_curved_surface import audit_prusa_curved_surface_gcode
        audit_prusa_curved_surface_gcode(
            output, candidate["model"], tool=candidate["tool"],
            tower=candidate["tower"])
    elif candidate["partial_planar_xy"]:
        from slicer_worker.prusa_curved_surface import audit_prusa_curved_surface_gcode
        audit_prusa_curved_surface_gcode(
            output, candidate["model"], tool=candidate["tool"],
            tower=candidate["tower"],allow_planar=True)
    else:
        audit_prusa_offline_colour_gcode(
            output,candidate["model"],printer_ini=candidate["printer"],
            tool=candidate["tool"],tower=candidate["tower"])
    from slicer_worker.prusa_colour_compound import audit_prusa_painted_volume_effects
    audit_prusa_painted_volume_effects(output, candidate["model"])
    if candidate["colour_fuzzy"]:
        from slicer_worker.prusa_colour_fuzzy import audit_prusa_colour_fuzzy_gcode
        audit_prusa_colour_fuzzy_gcode(output,candidate["model"])
    if candidate["colour_seam"]:
        from slicer_worker.prusa_colour_seam import audit_prusa_colour_seam_gcode
        audit_prusa_colour_seam_gcode(output,candidate["model"])
    if candidate["colour_support"]:
        from slicer_worker.prusa_colour_support import audit_prusa_colour_support_gcode
        audit_prusa_colour_support_gcode(output,candidate["model"])
    return output


def prepare_prusa_offline_xl_colour_candidate(
    *, owner_id, printer_profile, process_profile, filament_profiles,
    rows, tools, bed_width, bed_depth, colour_tool_indices,
    process_overrides=None, display_colours=None,
):
    """Owner-scoped native XL one- or two-wall paint, no MMU purge or dispatch."""
    from .slicer_prusa_colour_project import build_prusa_colour_candidate
    from slicer_worker.prusa_offline_contract import validate_prusa_offline_xl_colour_inputs
    if (type(owner_id) is not int or owner_id < 1 or
            not isinstance(rows,(list,tuple)) or len(rows)!=1 or
            not isinstance(tools,(list,tuple)) or list(tools)!=[1] or
            not isinstance(colour_tool_indices,dict) or
            len(colour_tool_indices) not in (1,2,4) or
            any(type(slot) is not int or not 0<=slot<16 or
                type(tool) is not int or not 1<=tool<=7
                for slot,tool in colour_tool_indices.items()) or
            len(set(colour_tool_indices.values()))!=len(colour_tool_indices)):
        raise SlicerProfileError("Prusa XL colour requires one T0 model and distinct native wall tools.")
    if any(profile is None or profile.owner_id!=owner_id or
           profile.engine!="prusaslicer" or profile.engine_version!=printer_profile.engine_version or
           profile.kind!=kind for kind,profile in (
               ("printer",printer_profile),("process",process_profile))):
        raise SlicerProfileError("Prusa XL native profiles must be privately owned.")
    if not isinstance(filament_profiles,(list,tuple)) or any(
            profile.owner_id!=owner_id or profile.engine!="prusaslicer" or
            profile.engine_version!=printer_profile.engine_version or profile.kind!="filament"
            for profile in filament_profiles):
        raise SlicerProfileError("Prusa XL requires privately owned native filaments.")
    row,raw=rows[0]
    if not isinstance(row,dict) or not isinstance(raw,bytes):
        raise SlicerProfileError("Prusa XL painted model source is invalid.")
    printer=resolved_prusa_profile(printer_profile)
    topology=prusa_machine_topology(printer)
    if (topology["kind"] not in ("independent_tools","indx") or
            not 2<=topology["logical_tool_count"]<=8 or
            any(tool>=topology["logical_tool_count"]
                for tool in colour_tool_indices.values()) or
            len(filament_profiles)!=topology["logical_tool_count"]):
        raise SlicerProfileError("Prusa XL needs a matching independent-head printer palette.")
    process=apply_prusa_process_overrides(
        resolved_prusa_profile(process_profile),
        {} if process_overrides is None else process_overrides)
    filaments=[resolved_prusa_profile(profile) for profile in filament_profiles]
    palette=compile_prusa_filament_palette(printer,filaments,display_colours=display_colours)
    from .slicer_modifier_volumes import validate_modifier_volumes
    from .slicer_prusa_colour_project import qualified_prusa_painted_volume_stack
    try:
        volumes=validate_modifier_volumes(row.get("modifier_volumes"))
    except (ValueError,TypeError) as exc:
        raise SlicerProfileError("Invalid native painted XL modifier.") from exc
    paired=len(volumes)==2
    if paired and (
            topology["kind"]!="independent_tools" or
            topology["logical_tool_count"]!=5 or
            len(colour_tool_indices)!=1 or
            not qualified_prusa_painted_volume_stack(volumes) or
            any((row.get(key) or {}).get("regions")
                for key in ("support_paint","seam_paint","fuzzy_skin_paint"))):
        raise SlicerProfileError(
            "Native painted XL modifier/cavity pair requires one XL5 wall and disjoint box volumes.")
    # Genuine XL5 native qualification covers no volumes with painted Z
    # bands and the disjoint signed density+cavity pair. A lone volume with
    # variable layers has no regional-effect proof and stays rejected.
    if row.get("variable_layer_profile") and volumes and not paired:
        raise SlicerProfileError(
            "Prusa painted variable layers require no volumes or the signed XL5 density/cavity pair.")
    project=build_prusa_colour_candidate(
        row,raw,printer_ini=printer,colour_tool_indices=colour_tool_indices,
        bed_width=bed_width,bed_depth=bed_depth,research_compound=paired)
    if len(colour_tool_indices)==4:
        from slicer_worker.prusa_four_wall_audit import four_painted_wall_regions
        from slicer_worker.runner import WorkerError
        try:
            walls=four_painted_wall_regions(project)
        except WorkerError as exc:
            raise SlicerProfileError("Prusa XL requires four complete painted exterior walls.") from exc
        selected=tuple(walls["tools"][side] for side in
                       ("x_min","x_max","y_min","y_max"))
        if (set(selected)!=set(colour_tool_indices.values()) or
                topology["kind"]!="independent_tools" or
                topology["logical_tool_count"]!=5):
            raise SlicerProfileError("Four painted walls require the qualified native XL5 printer.")
        selection={"tools":list(selected)}
    elif len(colour_tool_indices)==2:
        from slicer_worker.prusa_dual_partial import qualified_prusa_dual_colour_mode
        from slicer_worker.runner import WorkerError
        # Resolve wall order from signed native geometry, not palette order
        # or a previously tested printer/tool-number combination.
        selected=tuple(colour_tool_indices.values())
        for choice in (selected,tuple(reversed(selected))):
            try:
                qualified_prusa_dual_colour_mode(project,choice)
                selected=choice
                break
            except WorkerError:
                continue
        else:
            raise SlicerProfileError(
                "Prusa dual painting needs two signed opposite exterior wall masks.")
        selection={"tools":list(selected)}
    else:
        selected=(next(iter(colour_tool_indices.values())),)
        selection={"tool":selected[0]}
    receipt=validate_prusa_offline_xl_colour_inputs(
        project=project,printer=printer,filament=palette,process=process,
        **selection)
    # The isolated-worker contract derives the actual independent-head
    # surface mode from native geometry and checks the selected tool.
    return {"model":project,"printer":printer,"filament":palette,
            "process":process, "partial_wall":receipt["partial_wall"],
            "partial_top":receipt["partial_top"],
            "partial_slanted":receipt["partial_slanted"],
            "partial_curved":receipt["partial_curved"],
            "partial_planar_xy":receipt["partial_planar_xy"],
            "dual_partial":receipt["dual_partial"],
            "painted_layers":receipt["painted_layers"], **selection}


def slice_prusa_offline_xl_colour_candidate(job_id, **prepared):
    """Return only independently audited XL native face-painted G-code."""
    from .slicer_worker_client import run_remote_job
    candidate=prepare_prusa_offline_xl_colour_candidate(**prepared)
    selection=({"tools":candidate["tools"]} if "tools" in candidate
               else {"tool":candidate["tool"]})
    output=run_remote_job(
        job_id,"prusaslicer",prepared["printer_profile"].engine_version,
        candidate["model"],candidate["printer"],candidate["filament"],
        candidate["process"],model_format="3mf",
        prusa_offline_xl_colour=selection)
    if "tools" in candidate and len(candidate["tools"])==4:
        from slicer_worker.prusa_four_wall_audit import audit_prusa_four_wall_gcode
        audit_prusa_four_wall_gcode(
            output,candidate["model"],printer_ini=candidate["printer"],
            tools=candidate["tools"])
    elif "tools" in candidate:
        if candidate["dual_partial"]:
            from slicer_worker.prusa_dual_partial import audit_prusa_dual_partial_gcode
            audit_prusa_dual_partial_gcode(
                output,candidate["model"],printer_ini=candidate["printer"],
                tools=candidate["tools"],tower=None)
        else:
            from slicer_worker.prusa_colour_gcode_audit import audit_prusa_dual_colour_gcode
            audit_prusa_dual_colour_gcode(
                output,candidate["model"],printer_ini=candidate["printer"],
                tools=candidate["tools"],tower=None)
    elif candidate["partial_wall"]:
        from slicer_worker.prusa_partial_surface import audit_prusa_partial_wall_gcode
        audit_prusa_partial_wall_gcode(
            output, candidate["model"], tool=candidate["tool"])
    elif candidate["partial_top"]:
        from slicer_worker.prusa_top_surface import audit_prusa_partial_top_gcode
        audit_prusa_partial_top_gcode(
            output, candidate["model"], tool=candidate["tool"])
    elif candidate["partial_slanted"]:
        from slicer_worker.prusa_slanted_surface import audit_prusa_slanted_surface_gcode
        audit_prusa_slanted_surface_gcode(
            output, candidate["model"], tool=candidate["tool"])
    elif candidate["partial_curved"]:
        from slicer_worker.prusa_curved_surface import audit_prusa_curved_surface_gcode
        audit_prusa_curved_surface_gcode(
            output, candidate["model"], tool=candidate["tool"])
    elif candidate["partial_planar_xy"]:
        from slicer_worker.prusa_curved_surface import audit_prusa_curved_surface_gcode
        audit_prusa_curved_surface_gcode(
            output, candidate["model"], tool=candidate["tool"],
            allow_planar=True)
    else:
        from slicer_worker.prusa_colour_gcode_audit import audit_prusa_xl_colour_gcode
        audit_prusa_xl_colour_gcode(
            output,candidate["model"],printer_ini=candidate["printer"],
            tool=candidate["tool"])
    from slicer_worker.prusa_colour_compound import audit_prusa_painted_volume_effects
    audit_prusa_painted_volume_effects(output, candidate["model"])
    if candidate["painted_layers"]:
        from slicer_worker.prusa_multi_colour import audit_prusa_multi_colour_gcode
        audit_prusa_multi_colour_gcode(
            output,candidate["model"],printer_ini=candidate["printer"],
            tower=None,process_ini=candidate["process"])
    return output


def prepare_prusa_offline_multi_colour_candidate(
    *, owner_id,printer_profile,process_profile,filament_profiles,
    rows,tools,bed_width,bed_depth,
    colour_tool_indices,process_overrides=None,purge_matrix=None,tower_xy=None,
    display_colours=None
):
    """Compile independently painted private ModelParts on native material tools.

    Every selected source is independently fingerprinted and imported via
    MakerVault's existing Prusa colour encoder; the worker verifies the
    signed source objects, their separated footprints and final
    positive-E G-code before the owner may store the resulting slice.
    """
    if (type(owner_id) is not int or owner_id<1 or
            not isinstance(rows,(tuple,list)) or not 2<=len(rows)<=200 or
            not isinstance(tools,(tuple,list)) or len(tools)!=len(rows) or
            any(type(tool) is not int or tool<1 for tool in tools) or
            not isinstance(colour_tool_indices,dict) or
            not 1<=len(colour_tool_indices)<=7 or
            len(set(colour_tool_indices.values()))!=len(colour_tool_indices) or
            any(type(k) is not int or not 0<=k<16 or type(v) is not int or not 1<=v<=7
                for k,v in colour_tool_indices.items())):
        raise SlicerProfileError(
            "Prusa separate colour models require T0 bases and valid native swatches.")
    for kind,profile in (("printer",printer_profile),("process",process_profile)):
        if (profile.owner_id!=owner_id or profile.kind!=kind or
                profile.engine!="prusaslicer" or
                profile.engine_version!=printer_profile.engine_version):
            raise SlicerProfileError("Prusa native coloured model profile is not owned.")
    if (not isinstance(filament_profiles,(tuple,list)) or
            any(profile.owner_id!=owner_id or profile.kind!="filament" or
                profile.engine!="prusaslicer" or
                profile.engine_version!=printer_profile.engine_version for profile in filament_profiles)):
        raise SlicerProfileError("Prusa independent colour filament profile is unowned.")
    printer=resolved_prusa_profile(printer_profile)
    topology=prusa_machine_topology(printer)
    changer=topology["kind"]=="single_nozzle_changer"
    source_slots=[]
    for pair in rows:
        if (not isinstance(pair,(tuple,list)) or len(pair)!=2 or
                not isinstance(pair[0],dict) or
                not isinstance(pair[1],bytes)):
            raise SlicerProfileError("Prusa independent native painted source is invalid.")
        item,_mesh=pair
        paint=item.get("colour_paint") or {}
        regions=paint.get("regions") if isinstance(paint,dict) else None
        plain=not regions
        if ((not plain and (not isinstance(regions,list) or
                any(not isinstance(region,dict) or type(region.get("slot")) is not int
                    for region in regions))) or
                (plain and paint) or
                any(item.get(k) for k in (
                    "negative_volumes","material_slot"))):
            raise SlicerProfileError(
                "Each painted Prusa model needs valid signed swatches.")
        from .slicer_modifier_volumes import validate_modifier_volumes
        try:
            native_volumes=validate_modifier_volumes(item.get("modifier_volumes"))
        except (TypeError,ValueError) as exc:
            raise SlicerProfileError("Invalid native painted model modifier.") from exc
        from .slicer_prusa_colour_project import qualified_prusa_painted_volume_stack
        if (plain and ((native_volumes and
                        (changer or
                         not qualified_prusa_painted_volume_stack(native_volumes))) or
                       (item.get("variable_layer_profile") and changer))):
            # Independent XL/INDX ModelParts support a signed native
            # density/cavity stack with full worker positive-E volume audit.
            # MMU painted/volume stacking and MMU variable layers remain
            # unqualified by genuine pinned native processing.
            raise SlicerProfileError(
                "Prusa mixed plain volumes or layer bands need independently "
                "audited XL/INDX native tools.")
        if not plain and not qualified_prusa_painted_volume_stack(native_volumes):
            raise SlicerProfileError(
                "Prusa independently painted models require signed native density/cavity volumes.")
        if not plain:
            source_slots.extend(region["slot"] for region in regions)
        semantic=tuple(key for key in (
            "support_paint","seam_paint","fuzzy_skin_paint")
            if (item.get(key) or {}).get("regions"))
        if semantic and (plain or not changer or native_volumes or
                item.get("variable_layer_profile") or
                len({region["slot"] for region in regions})!=1 or
                colour_tool_indices.get(regions[0]["slot"])!=1):
            raise SlicerProfileError(
                "Native MMU mixed semantic paint needs a signed T1 wall without conflicting volumes.")
    if set(source_slots)!=set(colour_tool_indices):
        raise SlicerProfileError(
            "Every independently painted Prusa swatch needs a native tool binding.")
    if (any(tool>topology["logical_tool_count"] or
            ((item.get("colour_paint") or {}).get("regions") or changer)
            and tool!=1
            for (item,_raw),tool in zip(rows,tools))):
        raise SlicerProfileError(
            "Painted native Prusa bases and MMU plain neighbours must use T0; "
            "only XL/INDX plain neighbours may select other verified tools.")
    if (topology["kind"] not in ("single_nozzle_changer","independent_tools","indx") or
            not 2<=topology["logical_tool_count"]<=(5 if changer else 8) or
            len(filament_profiles)!=topology["logical_tool_count"] or
            any(v>=topology["logical_tool_count"] for v in colour_tool_indices.values())):
        raise SlicerProfileError("Native Prusa independently painted models need a qualified printer palette.")
    native_process=apply_prusa_process_overrides(
        resolved_prusa_profile(process_profile),
        {} if process_overrides is None else process_overrides)
    if any((item.get("support_paint") or {}).get("regions") for item,_ in rows):
        from .slicer_prusa_process_settings import enable_prusa_painted_support
        native_process=enable_prusa_painted_support(native_process,enforcers_only=True)
    if any((item.get("seam_paint") or {}).get("regions") for item,_ in rows):
        from .slicer_prusa_process_settings import qualify_prusa_seam_process
        native_process=qualify_prusa_seam_process(native_process,"random")
    filament=compile_prusa_filament_palette(
        printer,[resolved_prusa_profile(profile)
                 for profile in filament_profiles],display_colours=display_colours)
    if changer:
        if any((item.get("variable_layer_profile") or {}).get("bands")
               for item,_ in rows):
            raise SlicerProfileError("Prusa MMU cannot combine painted layer ranges.")
        if not isinstance(tower_xy,(tuple,list)) or len(tower_xy)!=2:
            raise SlicerProfileError("Native MMU painting requires a wipe tower.")
        native_process=compile_prusa_purge_matrix(printer,native_process,purge_matrix)
    elif tower_xy is not None or purge_matrix is not None:
        raise SlicerProfileError("Independent heads cannot use MMU purging.")
    from .slicer_prusa_colour_project import build_prusa_multi_colour_candidate
    project=build_prusa_multi_colour_candidate(
        rows,printer_ini=printer,colour_tool_indices=colour_tool_indices,
        bed_width=bed_width,bed_depth=bed_depth,model_tools=tools)
    tower=None
    if changer:
        project=add_prusa_native_wipe_tower(
            project,x_mm=tower_xy[0],y_mm=tower_xy[1],rotation_deg=0,
            bed_width=bed_width,bed_depth=bed_depth)
        tower=(tower_xy[0],tower_xy[1],0,bed_width,bed_depth)
    from slicer_worker.prusa_offline_contract import (
        validate_prusa_offline_multi_colour_inputs)
    selected=sorted(set(colour_tool_indices.values()))
    receipt=validate_prusa_offline_multi_colour_inputs(
        project=project,printer=printer,filament=filament,
        process=native_process,tools=selected,tower=list(tower) if tower is not None else None)
    if receipt["tools"]!=selected:
        raise SlicerProfileError("Prusa independent native swatches changed after export.")
    return {"model":project,"printer":printer,"filament":filament,
            "process":native_process,"tower":tower,"tools":list(tools),
            "colour_tools":selected}


def slice_prusa_offline_multi_colour_candidate(job_id, **prepared):
    """Only return separately painted ModelParts with audited native G-code."""
    from .slicer_worker_client import run_remote_job
    from slicer_worker.prusa_multi_colour import audit_prusa_multi_colour_gcode
    candidate=prepare_prusa_offline_multi_colour_candidate(**prepared)
    output=run_remote_job(
        job_id,"prusaslicer",prepared["printer_profile"].engine_version,
        candidate["model"],candidate["printer"],candidate["filament"],
        candidate["process"],model_format="3mf",
        prusa_offline_multi_colour={"tools":candidate["colour_tools"],
                                    "tower":list(candidate["tower"]) if candidate["tower"] is not None else None})
    audit_prusa_multi_colour_gcode(
        output,candidate["model"],printer_ini=candidate["printer"],
        tower=candidate["tower"],process_ini=candidate["process"])
    return output
