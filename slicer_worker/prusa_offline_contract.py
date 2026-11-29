"""Independent worker-side MMU offline admission checks (not printer dispatch).

Unlike the backend's owner-scoped compiler, this module trusts no request
metadata. The worker re-parses the exact bytes it will feed to Prusa 2.9.7.
"""
import math

from .prusa_material_validation import validate_prusa_material_candidate, _qualified_topology
from .prusa_vendor_profiles import validate_flat_prusa_preset, PrusaPresetError
from .runner import WorkerError


def validate_prusa_offline_mmu_inputs(*, project, printer, filament, process,
                                      tools, tower):
    count, same_nozzle = _qualified_topology(printer)
    if not same_nozzle or not 2 <= count <= 5:
        raise WorkerError("Prusa offline MMU requires an explicit changer machine.")
    if (not isinstance(tools, list) or not 2 <= len(tools) <= 200
            or any(type(t) is not int or not 1 <= t <= count for t in tools)
            or len(set(tools)) < 2):
        raise WorkerError("Prusa offline MMU model tool selection is invalid.")
    if (not isinstance(tower, list) or len(tower) != 5 or
            any(type(v) not in (int, float) or not math.isfinite(v) for v in tower)):
        raise WorkerError("Prusa offline MMU wipe tower specification is invalid.")
    try:
        filament_settings = validate_flat_prusa_preset(filament, kind="filament")
        process_settings = validate_flat_prusa_preset(process, kind="print")
    except PrusaPresetError:
        raise WorkerError("Prusa offline MMU native profiles are invalid.") from None
    if (process_settings.get("wipe_tower") != "1" or
            process_settings.get("wipe_into_infill") != "0" or
            process_settings.get("wipe_into_objects") != "0"):
        raise WorkerError("Prusa offline MMU requires isolated native wipe tower purging.")
    for key in ("temperature", "first_layer_temperature"):
        raw = filament_settings.get(key, "").split(",")
        if (len(raw) != count or any(
                not value.isascii() or not value.isdecimal()
                or not 0 <= int(value) <= 350 for value in raw)):
            raise WorkerError("Prusa offline MMU native temperature vector is invalid.")
    # Prusa's logical material transition matrix is row-major, tool->tool.
    parts = process_settings.get("wiping_volumes_matrix", "").split(",")
    if len(parts) != count * count:
        raise WorkerError("Prusa offline MMU purge matrix dimensions are invalid.")
    for index, value in enumerate(parts):
        try:
            number = float(value)
        except ValueError:
            raise WorkerError("Prusa offline MMU purge volume is invalid.") from None
        diagonal = index // count == index % count
        if (not math.isfinite(number) or number < 0 or number > 1000
                or (diagonal and number != 0)
                or (not diagonal and number < 1)):
            raise WorkerError("Prusa offline MMU transition volume is invalid.")
    receipt = validate_prusa_material_candidate(
        project, printer_ini=printer, tools=tools, tower=tower)
    if (receipt["objects"] != len(tools) or not receipt["wipe_tower"]
            or set(receipt["tools"]) != set(tools)):
        raise WorkerError("Prusa offline MMU project/tool assignment mismatch.")
    return {"tools": tuple(tools), "tool_count": count,
            "wipe_tower": True, "offline_only": True}


def validate_prusa_offline_xl_inputs(*, project, printer, filament, process, tools):
    """Independent-head XL research must never inherit MMU changer purging."""
    count, same_nozzle = _qualified_topology(printer)
    if same_nozzle or not 2 <= count <= 8:
        raise WorkerError("Prusa offline XL/INDX requires independent native tools.")
    if (not isinstance(tools, list) or not 2 <= len(tools) <= 200
            or any(type(t) is not int or not 1 <= t <= count for t in tools)
            or len(set(tools)) < 2):
        raise WorkerError("Prusa offline XL/INDX model tools are invalid.")
    try:
        material = validate_flat_prusa_preset(filament, kind="filament")
        settings = validate_flat_prusa_preset(process, kind="print")
    except PrusaPresetError:
        raise WorkerError("Prusa offline XL native profiles are invalid.") from None
    if (settings.get("wipe_tower", "0") not in ("0", "", "false") or
            settings.get("wipe_into_objects","0") not in ("0", "", "false") or
            settings.get("wipe_into_infill","0") not in ("0", "", "false")):
        raise WorkerError("Unqualified XL wipe tower and model flushing are disabled.")
    for key in ("temperature", "first_layer_temperature"):
        parts=material.get(key,"").split(",")
        if (len(parts)!=count or any(
                not p.isascii() or not p.isdecimal() or
                not 0 <= int(p) <= 350 for p in parts)):
            raise WorkerError("Prusa offline independent-head temperature vector is invalid.")
    receipt=validate_prusa_material_candidate(
        project, printer_ini=printer, tools=tools)
    if (receipt["objects"]!=len(tools) or receipt["wipe_tower"]
            or set(receipt["tools"])!=set(tools)):
        raise WorkerError("Prusa offline XL model tool assignment mismatch.")
    return {"tools":tuple(tools), "tool_count":count,
            "wipe_tower":False, "offline_only":True}


def validate_prusa_offline_colour_inputs(*, project, printer, filament, process,
                                        tool=None, tools=None, tower):
    """Owner-compiled MMU-painted model with one or two bounded wall swatches.

    The worker accepts neither unverified multi-facet mixes nor physical
    printer upload. Exact native 3MF geometry and G-code attribution are
    independently audited after the CLI returns.
    """
    count, changer=_qualified_topology(printer)
    dual=tools is not None
    if dual:
        if (tool is not None or not isinstance(tools,list) or len(tools)!=2 or
                any(type(v) is not int or not 1<=v<count for v in tools) or
                len(set(tools))!=2):
            raise WorkerError("Prusa two-swatch MMU requires exactly two distinct tools.")
        selected=tuple(tools)
    else:
        if type(tool) is not int or not 1<=tool<count:
            raise WorkerError("Prusa offline painted native tool is invalid.")
        selected=(tool,)
    if (not changer or not 2<=count<=5 or
            not isinstance(tower,list) or len(tower)!=5 or
            any(type(x) not in (int,float) or not math.isfinite(x) for x in tower)):
        raise WorkerError("Prusa offline painted MMU tool and tower are invalid.")
    try:
        material=validate_flat_prusa_preset(filament,kind="filament")
        settings=validate_flat_prusa_preset(process,kind="print")
    except PrusaPresetError:
        raise WorkerError("Prusa offline colour profiles are invalid.") from None
    if (settings.get("wipe_tower")!="1" or
            settings.get("wipe_into_infill")!="0" or
            settings.get("wipe_into_objects")!="0"):
        raise WorkerError("Prusa offline painted MMU requires isolated native tower purging.")
    for name in ("temperature","first_layer_temperature"):
        values=material.get(name,"").split(",")
        if (len(values)!=count or any(not v.isascii() or not v.isdecimal() or
                not 0<=int(v)<=350 for v in values)):
            raise WorkerError("Prusa offline painted filament temperatures are invalid.")
    matrix=settings.get("wiping_volumes_matrix","").split(",")
    if len(matrix)!=count*count:
        raise WorkerError("Prusa offline painted purge matrix is incomplete.")
    for index,raw in enumerate(matrix):
        try:
            value=float(raw)
        except ValueError:
            raise WorkerError("Prusa offline painted purge entry is invalid.") from None
        same=index//count==index%count
        if (not math.isfinite(value) or not 0<=value<=1000 or
                (same and value!=0) or (not same and value<1)):
            raise WorkerError("Prusa offline painted purge entry is invalid.")
    from .prusa_colour_compound import qualified_prusa_colour_compound
    from .prusa_colour_fuzzy import qualified_prusa_colour_fuzzy
    from .prusa_colour_seam import qualified_prusa_colour_seam
    from .prusa_colour_support import qualified_prusa_colour_support
    compound = qualified_prusa_colour_compound(project)
    fuzzy = qualified_prusa_colour_fuzzy(project)
    seam = qualified_prusa_colour_seam(project)
    support = qualified_prusa_colour_support(project)
    if seam and (dual or compound or fuzzy or tuple(selected)!=(1,)):
        raise WorkerError("Native colour/seam requires T1 paint and opposite T0 seam.")
    if seam and settings.get("seam_position")!="random":
        raise WorkerError("Native colour/seam requires qualified random seam placement.")
    if support and (dual or compound or fuzzy or seam or tuple(selected)!=(1,) or
                    settings.get("support_material")!="1" or
                    settings.get("support_material_auto")!="0"):
        raise WorkerError("Prusa MMU colour/support requires signed T1 and manual enforcers only.")
    if (compound and (dual or tuple(selected)!=(1,))) or (
            fuzzy and (dual or compound or tuple(selected)!=(1,))):
        raise WorkerError(
            "Mixed Prusa paint needs exactly one signed T1 native effect.")
    receipt=validate_prusa_material_candidate(
        project,printer_ini=printer,colour=True,tower=tower,
        compound_colour=compound,fuzzy_colour=fuzzy,seam_colour=bool(seam),
        support_colour=bool(support))
    if receipt["objects"]!=1 or receipt["tools"]!=tuple(sorted((1, *(v+1 for v in selected)))):
        raise WorkerError("Prusa offline painted native tool selection changed.")
    if dual:
        from .prusa_dual_partial import qualified_prusa_dual_colour_mode
        dual_mode = qualified_prusa_dual_colour_mode(project,selected)
    else:
        from .prusa_partial_surface import qualified_prusa_single_colour_mode
        mode = qualified_prusa_single_colour_mode(project, tool)
        if mode=="split_planar_xy" and (count!=5 or tool!=1):
            # Genuine 2.9.7 MMU5/T1 native output has now passed the
            # independently signed 3-D spatial and T0/T1 wipe-tower audits.
            # Do not infer support for another MMU tool or topology.
            raise WorkerError("Rotated vertical MMU paint requires qualified MMU5 T1.")
        if mode=="split_slanted":
            raise WorkerError(
                "Prusa MMU angled painted faces still lack independent native "
                "surface and wipe-tower qualification.")
        if mode=="split_curved" and tool!=1:
            raise WorkerError(
                "Native Prusa MMU curved painting is qualified for T1 only.")
    if (compound or fuzzy or seam or support) and mode != "complete_wall":
        raise WorkerError(
            "Prusa colour with typed volumes or selective fuzzy needs "
            "the genuinely qualified complete T1 exterior wall.")
    return {**({"tools":list(selected)} if dual else {"tool":tool}),
            "tower":tower, "offline_only":True,
            "compound_volume": compound,
            "colour_fuzzy": fuzzy,
            "colour_seam": bool(seam),
            "colour_support": bool(support),
            "dual_partial": (dual and dual_mode == "split_opposite"),
            "partial_wall": (not dual and mode == "split_wall"),
            "partial_top": (not dual and mode == "split_top"),
            "partial_curved": (not dual and mode == "split_curved"),
            "partial_planar_xy": (not dual and mode == "split_planar_xy")}


def validate_prusa_offline_xl_colour_inputs(*, project, printer, filament, process,
                                           tool=None, tools=None):
    """Independently audit native XL single- or opposing-dual-wall painting.

    This is strictly offline. Physical tool pickup and printer start are not
    authorised. The source-mesh and toolpath auditors enforce both wall/tool
    attribution and no MMU purge or wipe tower.
    """
    count, same_nozzle = _qualified_topology(printer)
    if same_nozzle or not 2 <= count <= 8:
        raise WorkerError("Prusa painted XL/INDX needs independent native heads.")
    if tools is not None:
        if (tool is not None or not isinstance(tools, list) or
                len(tools) not in (2,4) or
                any(type(t) is not int or not 1 <= t <= 7 or t >= count
                    for t in tools) or len(set(tools)) != len(tools) or
                (len(tools)==4 and count!=5)):
            raise WorkerError("Prusa painted XL needs two or four distinct qualified native wall tools.")
        selected = tuple(tools)
    elif type(tool) is int and 1 <= tool <= 7 and tool < count:
        selected = (tool,)
    else:
        raise WorkerError("Prusa painted XL needs one valid alternate native head.")
    try:
        material = validate_flat_prusa_preset(filament, kind="filament")
        settings = validate_flat_prusa_preset(process, kind="print")
    except PrusaPresetError:
        raise WorkerError("Prusa painted XL native profiles are invalid.") from None
    if any(settings.get(key,"0").strip().lower() not in ("0","","false")
           for key in ("wipe_tower","wipe_into_infill","wipe_into_objects")):
        raise WorkerError("Prusa XL painting cannot use MMU purging or a wipe tower.")
    for key in ("temperature","first_layer_temperature"):
        values=material.get(key,"").split(",")
        if len(values)!=count or any(not v.isascii() or not v.isdecimal()
                                     or not 0<=int(v)<=350 for v in values):
            raise WorkerError("Prusa XL filament temperature vector is invalid.")
    from .prusa_3mf_validation import LAYER_RANGES
    import io
    import zipfile
    try:
        with zipfile.ZipFile(io.BytesIO(project)) as archive:
            painted_layers=LAYER_RANGES in archive.namelist()
    except (TypeError,ValueError,OSError,zipfile.BadZipFile):
        raise WorkerError("Invalid native Prusa painted layer archive.") from None
    from .prusa_colour_compound import qualified_prusa_colour_compound
    compound=qualified_prusa_colour_compound(project)
    if compound and (count!=5 or selected!=(1,) or tools is not None):
        raise WorkerError(
            "Prusa independent painted modifier/cavity requires one XL5 T1 wall.")
    if painted_layers and (len(selected)!=1 or tools is not None):
        raise WorkerError("Object-local painted layer heights require one independent swatch.")
    if painted_layers and not compound:
        from defusedxml import ElementTree as SafeET
        from .prusa_3mf_validation import CONFIG
        try:
            with zipfile.ZipFile(io.BytesIO(project)) as archive:
                config=SafeET.fromstring(archive.read(CONFIG))
            if len(config.findall("./object/volume"))!=1:
                raise WorkerError(
                    "Prusa independent painted layer bands with standalone modifiers are unqualified.")
        except WorkerError:
            raise
        except (ValueError,TypeError,OSError,zipfile.BadZipFile,SafeET.ParseError):
            raise WorkerError("Cannot verify painted layer-region separation.") from None
    receipt=validate_prusa_material_candidate(
        project, printer_ini=printer, colour=True, independent_colour=True,
        compound_colour=compound,painted_layers=painted_layers)
    expected=tuple(sorted((1, *(t+1 for t in selected))))
    if receipt["objects"]!=1 or receipt["tools"]!=expected or receipt["wipe_tower"]:
        raise WorkerError("Prusa XL painted model tool mapping changed: native="+repr(receipt["tools"])+" expected="+repr(expected))
    dual_partial=False
    if len(selected)==4:
        from .prusa_four_wall_audit import four_painted_wall_regions
        walls=four_painted_wall_regions(project)
        if selected!=tuple(walls["tools"][side] for side in
                           ("x_min","x_max","y_min","y_max")):
            raise WorkerError("Native four-wall source tool order changed.")
    elif len(selected)==2:
        from .prusa_colour_gcode_audit import _two_painted_wall_regions
        try:
            _two_painted_wall_regions(project,selected)
        except WorkerError:
            if count!=8 or selected!=(5,7):
                raise WorkerError(
                    "Prusa independent partial Tn masks require qualified INDX8 T5/T7.")
            from .prusa_dual_partial import inspect_prusa_dual_partial
            inspect_prusa_dual_partial(project,selected)
            dual_partial=True
    else:
        from .prusa_partial_surface import qualified_prusa_single_colour_mode
        mode = qualified_prusa_single_colour_mode(project, selected[0])
        if mode in ("split_wall","split_top","split_slanted","split_planar_xy") and count!=5:
            raise WorkerError(
                "Prusa planar partial-surface paint is qualified on XL5 only.")
        if mode=="split_curved" and count not in (5,8):
            raise WorkerError(
                "Prusa curved partial-surface paint requires native five- or eight-head topology.")
        if mode in ("split_slanted","split_curved","split_planar_xy") and selected[0]!=1:
            raise WorkerError(
                "Prusa native angled/curved painted facets require a qualified T1 head.")
    return {**({"tools":list(selected)} if len(selected)>1
               else {"tool":selected[0]}),
            "partial_wall": len(selected)==1 and mode=="split_wall",
            "partial_top": len(selected)==1 and mode=="split_top",
            "partial_slanted": len(selected)==1 and mode=="split_slanted",
            "partial_curved": len(selected)==1 and mode=="split_curved",
            "partial_planar_xy": len(selected)==1 and mode=="split_planar_xy",
            "dual_partial": dual_partial,
            "painted_layers":painted_layers,
            "offline_only":True,"wipe_tower":False}


def validate_prusa_offline_multi_colour_inputs(*, project, printer, filament,
                                               process, tools, tower):
    """Authenticate independently signed painted native ModelParts.

    A successful multi-object 3MF import is not proof of print-ready material
    separation: this admission requires source-derived disjoint complete
    walls, exact native printer/colour topology and applicable
    material purges in actual G-code after the CLI completes.
    """
    count,changer=_qualified_topology(printer)
    if (not isinstance(tools,list) or not 1<=len(tools)<count or
            any(type(t) is not int or not 1<=t<count for t in tools) or
            tools!=sorted(set(tools))):
        raise WorkerError("Invalid native painted tool selection.")
    if (not 2<=count<=(5 if changer else 8) or
            (changer and (not isinstance(tower,list) or len(tower)!=5 or
             any(type(n) not in (int,float) or not math.isfinite(n) for n in tower))) or
            (not changer and tower is not None)):
        raise WorkerError("Prusa independently painted native topology is invalid.")
    try:
        material=validate_flat_prusa_preset(filament,kind="filament")
        settings=validate_flat_prusa_preset(process,kind="print")
    except PrusaPresetError:
        raise WorkerError("Prusa multi-model colour native profiles are invalid.") from None
    if changer and (settings.get("wipe_tower")!="1" or
            settings.get("wipe_into_infill")!="0" or
            settings.get("wipe_into_objects")!="0"):
        raise WorkerError("Prusa multi-model paint requires isolated native purge tower.")
    if not changer and any(settings.get(key,"0").strip().lower() not in ("0","","false")
                           for key in ("wipe_tower","wipe_into_infill","wipe_into_objects")):
        raise WorkerError("Independent Prusa heads cannot use MMU purging.")
    for key in ("temperature","first_layer_temperature"):
        values=material.get(key,"").split(",")
        if (len(values)!=count or any(not value.isascii() or
                not value.isdecimal() or not 0<=int(value)<=350
                for value in values)):
            raise WorkerError("Prusa multi-model painted filament vector is invalid.")
    if changer:
        matrix=settings.get("wiping_volumes_matrix","").split(",")
        if len(matrix)!=count*count:
            raise WorkerError("Prusa multi-model paint requires complete purge matrix.")
        for index,text in enumerate(matrix):
            try:
                value=float(text)
            except ValueError:
                raise WorkerError("Prusa multi-model purge volume is invalid.") from None
            diagonal=index//count==index%count
            if (not math.isfinite(value) or not 0<=value<=1000 or
                    (diagonal and value!=0) or (not diagonal and value<1)):
                raise WorkerError("Prusa multi-model purge volume is unqualified.")
    from .prusa_multi_colour import inspect_prusa_multi_colour
    signed=inspect_prusa_multi_colour(
        project,printer_ini=printer,tower=tower)
    # The signed spatial auditor is deliberately reusable for one independent
    # XL painted Object, but this separate multi-model request contract must
    # still enforce two or more independently owned source ModelParts.
    if not 2<=len(signed)<=200:
        raise WorkerError("Prusa independent painted multi-model requires two or more sources.")
    if sorted({row["tool"] for row in signed
               if not row.get("plain_model")})!=tools:
        # A plain XL/INDX neighbour may use another authenticated native
        # head. It must not impersonate an additional painted swatch.
        raise WorkerError("Prusa independently painted source tool order changed.")
    return {"tools":tools,"tower":tower,"offline_only":True}
