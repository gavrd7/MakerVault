"""Genuine Prusa 2.9.7 research: painted and unpainted ModelParts on one plate.

This is intentionally NOT an admission route. The production mixed-object
worker must acquire independent signed-source and G-code attribution proofs
before the shared MakerVault slicer accepts this combination.
"""
import io
import math
import hashlib
import zipfile
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from defusedxml import ElementTree as SafeET
from core.slicer_prusa_3mf import build_prusa_native_3mf
from core.slicer_prusa_colour_project import build_prusa_multi_colour_candidate
from core.slicer_prusa_wipe_tower import add_prusa_native_wipe_tower
from core.slicer_prusa_filament_palette import compile_prusa_filament_palette
from core.slicer_prusa_process_settings import apply_prusa_process_overrides
from core.slicer_prusa_purge import compile_prusa_purge_matrix
from scripts.prusa_generate_mmu_paint import fixture
from slicer_worker.prusa_vendor_profiles import flatten_prusa_vendor_preset, validate_flat_prusa_preset
from slicer_worker.prusa_gcode_audit import run_prusa_mmu_with_numeric_recheck, WORD, audit_prusa_positive_e
from slicer_worker.runner import run_prusa

MODEL="3D/3dmodel.model"
CONFIG="Metadata/Slic3r_PE_model.config"
NS="{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"

def mixed_plate(painted, plain):
    """Retain painted object 1 and replace object 2 by a true plain T0 ModelPart."""
    def read(data):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return {name:archive.read(name) for name in archive.namelist()}
    parts=read(painted)
    other=read(plain)
    model=SafeET.fromstring(parts[MODEL])
    config=SafeET.fromstring(parts[CONFIG])
    native=SafeET.fromstring(other[MODEL])
    native_config=SafeET.fromstring(other[CONFIG])
    resources=model.find(NS+"resources")
    build=model.find(NS+"build")
    other_resources=native.find(NS+"resources")
    other_build=native.find(NS+"build")
    if (len(resources)!=2 or len(build)!=2 or
            len(config.findall("object"))!=2 or
            len(other_resources)!=1 or len(other_build)!=1 or
            len(native_config.findall("object"))!=1):
        raise ValueError("Mixed native ModelPart input structure changed")
    replacement=other_resources[0]
    replacement.set("id","2")
    resources.remove(resources[1])
    resources.append(replacement)
    original=other_build[0]
    original.set("objectid","2")
    build.remove(build[1])
    build.append(original)
    original_cfg=native_config.find("object")
    original_cfg.set("id","2")
    config.remove(config.findall("object")[1])
    # Explicit base-extruder selection; no colour facet exists in this object.
    volume=original_cfg.find("volume")
    ET.SubElement(volume,"metadata",{"type":"volume","key":"extruder","value":"1"})
    config.append(original_cfg)
    if any("mmu_segmentation" in key for face in
           replacement.findall(".//"+NS+"triangle") for key in face.attrib):
        raise ValueError("Plain object unexpectedly contains colour facets")
    # Prusa 2.9.7 recognises its original slic3rpe namespace prefix;
    # ElementTree otherwise rewrites it and can silently discard paint.
    import re
    encoded=ET.tostring(model,encoding="utf-8",xml_declaration=True)
    url=b"http://schemas.slic3r.org/3mf/2017/06"
    matches=re.findall(rb'xmlns:(ns[0-9]+)="'+url+b'"',encoded)
    if len(matches)!=1:
        raise ValueError("Native painted namespace is not uniquely preserved")
    prefix=matches[0]
    encoded=encoded.replace(b'xmlns:'+prefix+b'="'+url+b'"',
                            b'xmlns:slic3rpe="'+url+b'"')
    encoded=encoded.replace(b' '+prefix+b':mmu_segmentation=',
                            b' slic3rpe:mmu_segmentation=')
    if encoded.count(b'slic3rpe:mmu_segmentation=')<1:
        raise ValueError("Native paint facets lost in research merge")
    parts[MODEL]=encoded
    parts[CONFIG]=ET.tostring(config,encoding="utf-8",xml_declaration=True)
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w",compression=zipfile.ZIP_DEFLATED,allowZip64=False) as archive:
        for name,data in parts.items():
            archive.writestr(name,data)
    return out.getvalue()

def inspect_deposition(data):
    """Independently count moving external-wall positive E, T1 isolation and purge."""
    counts={0:{"left":0,"right":0,"tower":0},
            1:{"left":0,"right":0,"tower":0}}
    x=y=None
    e=0.
    absolute_e=True
    absolute_xy=True
    tool=None
    role=""
    for raw in data.decode("utf-8").splitlines():
        if raw.startswith(";TYPE:"):
            role=raw.partition(":")[2].strip().lower()
        cmd=raw.split(";",1)[0].strip()
        if not cmd: continue
        op=cmd.split(None,1)[0].upper()
        if op in ("T0","T1"):
            tool=int(op[1:]);continue
        if op.startswith("T") and op[1:].isdigit():
            raise AssertionError("Unexpected material tool: "+op)
        if op=="M82": absolute_e=True;continue
        if op=="M83": absolute_e=False;continue
        if op=="G90": absolute_xy=True;continue
        if op=="G91": absolute_xy=False;continue
        if op not in ("G0","G1","G00","G01","G92"):continue
        args={k.upper():float(v) for k,v in WORD.findall(cmd)}
        if not all(math.isfinite(v) for v in args.values()):
            raise AssertionError("Nonfinite native G-code")
        if op=="G92":
            x=args.get("X",x);y=args.get("Y",y);e=args.get("E",e)
            continue
        old_x,old_y=x,y
        x=(x+args["X"] if not absolute_xy and x is not None else args["X"]) if "X" in args else x
        y=(y+args["Y"] if not absolute_xy and y is not None else args["Y"]) if "Y" in args else y
        if "E" not in args:continue
        delta=args["E"]-e if absolute_e else args["E"]
        e=args["E"] if absolute_e else e+args["E"]
        if delta<=1e-6 or tool is None or None in (old_x,old_y,x,y) or (abs(x-old_x)+abs(y-old_y))<=1e-6:
            continue
        mx,my=(x+old_x)/2,(y+old_y)/2
        if role=="wipe tower":
            counts[tool]["tower"]+=1
        elif role=="external perimeter":
            if 76<=mx<=104 and 83<=my<=117:
                counts[tool]["left"]+=1
            elif 146<=mx<=174 and 83<=my<=117:
                counts[tool]["right"]+=1
    if (counts[1]["left"]<20 or counts[0]["right"]<20 or
            counts[1]["right"]>2 or counts[0]["tower"]<10 or
            counts[1]["tower"]<10):
        raise AssertionError("Mixed painted/plain native deposition violated tool isolation: "+repr(counts))
    return counts

def main(binary,vendor):
    upstream=Path(vendor).read_bytes()
    digest=hashlib.sha256(upstream).hexdigest()
    def preset(kind,name):
        return flatten_prusa_vendor_preset(upstream,kind=kind,name=name,expected_sha256=digest)
    printer=preset("printer","Original Prusa i3 MK3S & MK3S+ MMU3")
    original=validate_flat_prusa_preset(preset("filament","Generic PLA"),kind="filament")
    palette=compile_prusa_filament_palette(printer,[
        "".join(f"{k} = {v}\n" for k,v in sorted({
            **original,"temperature":str(temp),"first_layer_temperature":str(temp)}.items())).encode()
        for temp in (205,210,215,220,225)],
        display_colours=("#FADD4D","#7C7D7E",None,None,None))
    process=compile_prusa_purge_matrix(printer,apply_prusa_process_overrides(
        preset("print","0.20mm NORMAL"),{"layer_height":.16,"wall_loops":3}),
        [[0 if a==b else 80 for b in range(5)] for a in range(5)])
    stl,_,_,paint=fixture(include_paint=True)
    left={"asset_id":"painted","x_mm":-35,"y_mm":0,"z_mm":0,
          "rotation_deg":0,"scale_percent":100,"colour_paint":paint}
    right={"asset_id":"plain","x_mm":35,"y_mm":0,"z_mm":0,
           "rotation_deg":0,"scale_percent":100}
    # Use the production MakerVault ModelPart exporter, not an experimental
    # 3MF replacement, for the real-binary qualification.
    candidate=build_prusa_multi_colour_candidate(
        [(left,stl),(right,stl)],printer_ini=printer,
        colour_tool_indices={1:1},bed_width=250,bed_depth=210)
    candidate=add_prusa_native_wipe_tower(candidate,x_mm=55,y_mm=150,
        rotation_deg=0,bed_width=250,bed_depth=210)
    with TemporaryDirectory(prefix="prusa-mixed-plain-research-") as tmp:
        work=Path(tmp)
        for name,data in (("input.3mf",candidate),("printer.ini",printer),
                          ("filament.ini",palette),("process.ini",process)):
            (work/name).write_bytes(data)
        (work/"prusa-offline-colour.marker").write_text("v1")
        from slicer_worker.prusa_multi_colour import audit_prusa_multi_colour_gcode
        def verify_output(gcode):
            inspect_deposition(gcode)
            return audit_prusa_multi_colour_gcode(
                gcode,candidate,printer_ini=printer,
                tower=(55,150,0,250,210),process_ini=process)
        _,gcode=run_prusa_mmu_with_numeric_recheck(
            run_prusa,Path(binary),work,timeout_seconds=300,max_bytes=64*1024*1024,
            output_audit=verify_output)
        audit_prusa_positive_e(gcode)
        if b"#FADD4D" not in gcode or b"#7C7D7E" not in gcode:
            raise AssertionError("Native Prusa G-code dropped logical gold/grey filament_colour metadata.")
        print("RESEARCH PASS: signed painted/plain production auditor and "
              "true Prusa 2.9.7 G-code:",verify_output(gcode),
              hashlib.sha256(gcode).hexdigest(),flush=True)


    # Verify the *same production mixed ModelPart contract* on an
    # independent-head Prusa XL5 with no MMU wipe/purge tower. This is
    # separate genuine binary evidence from the MMU route above.
    xl_printer=preset("printer","Original Prusa XL - 5T 0.4 nozzle")
    xl_printer=b"\n".join(
        b"binary_gcode = 0" if line.split(b"=",1)[0].strip()==b"binary_gcode"
        else line for line in xl_printer.splitlines())+b"\n"
    xl_palette=compile_prusa_filament_palette(xl_printer,[
        "".join(f"{k} = {v}\n" for k,v in sorted({
            **original,"temperature":str(temp),
            "first_layer_temperature":str(temp)}.items())).encode()
        for temp in (205,210,215,220,225)])
    xl_settings=validate_flat_prusa_preset(
        preset("print","0.20mm NORMAL"),kind="print")
    for key in ("wipe_tower","wipe_into_infill","wipe_into_objects"):
        xl_settings[key]="0"
    xl_process=apply_prusa_process_overrides(
        "".join(f"{k} = {v}\n"
                for k,v in sorted(xl_settings.items())).encode(),
        {"layer_height":.16,"wall_loops":3})
    xl_plate=build_prusa_multi_colour_candidate(
        [(left,stl),(right,stl)],printer_ini=xl_printer,
        colour_tool_indices={1:1},bed_width=360,bed_depth=360)
    from slicer_worker.prusa_multi_colour import audit_prusa_multi_colour_gcode
    from slicer_worker.prusa_offline_contract import validate_prusa_offline_multi_colour_inputs
    validate_prusa_offline_multi_colour_inputs(
        project=xl_plate,printer=xl_printer,filament=xl_palette,
        process=xl_process,tools=[1],tower=None)
    with TemporaryDirectory(prefix="prusa-xl-mixed-plain-") as tmp:
        work=Path(tmp)
        for name,data in (("input.3mf",xl_plate),("printer.ini",xl_printer),
                          ("filament.ini",xl_palette),("process.ini",xl_process)):
            (work/name).write_bytes(data)
        (work/"prusa-offline-xl-colour.marker").write_text("v1")
        run_prusa(Path(binary),work,timeout_seconds=300)
        gcode=(work/"output.gcode").read_bytes()
        audit_prusa_positive_e(gcode)
        checked=audit_prusa_multi_colour_gcode(
            gcode,xl_plate,printer_ini=xl_printer,tower=None,
            process_ini=xl_process)
        if any(checked["tower_extrusion_moves"].values()):
            raise AssertionError("XL independent heads unexpectedly used MMU purge.")
        print("PASS: genuine independent XL5 mixed T1-painted/T0-plain native plate",
              checked,hashlib.sha256(gcode).hexdigest(),flush=True)
    # Unlike MMU single-nozzle printing, XL/INDX independent heads can
    # explicitly assign a *plain* neighbour to a third tool. Prove the
    # production ModelPart builder, signed worker source, and actual T2
    # positive-E model deposition—not merely T2 changes or slicer exit.
    xl_other=build_prusa_multi_colour_candidate(
        [(left,stl),(right,stl)],printer_ini=xl_printer,
        colour_tool_indices={1:1},bed_width=360,bed_depth=360,
        model_tools=[1,3])
    from slicer_worker.prusa_multi_colour import inspect_prusa_multi_colour
    source_proof=inspect_prusa_multi_colour(
        xl_other,printer_ini=xl_printer,tower=None)
    if [item["tool"] for item in source_proof]!=[1,2] or (
            not source_proof[1]["plain_model"]):
        raise AssertionError("XL native T2 plain ModelPart lost its signed tool assignment.")
    validate_prusa_offline_multi_colour_inputs(
        project=xl_other,printer=xl_printer,filament=xl_palette,
        process=xl_process,tools=[1],tower=None)
    with TemporaryDirectory(prefix="prusa-xl-other-head-research-") as tmp:
        work=Path(tmp)
        for name,data in (("input.3mf",xl_other),("printer.ini",xl_printer),
                          ("filament.ini",xl_palette),("process.ini",xl_process)):
            (work/name).write_bytes(data)
        (work/"prusa-offline-xl-colour.marker").write_text("v1")
        run_prusa(Path(binary),work,timeout_seconds=300)
        gcode=(work/"output.gcode").read_bytes()
        audit_prusa_positive_e(gcode)
        checked=audit_prusa_multi_colour_gcode(
            gcode,xl_other,printer_ini=xl_printer,tower=None,
            process_ini=xl_process)
        if (checked["per_model_wall_moves"][1][2]["plain"]<20 or
                checked["per_model_wall_moves"][1][0]["plain"]>2 or
                any(checked["tower_extrusion_moves"].values())):
            raise AssertionError("XL plain neighbour did not retain isolated T2 native deposition.")
        print("PASS: real XL5 signed painted T1 + independently selected "
              "plain T2 model:",checked,hashlib.sha256(gcode).hexdigest(),flush=True)
    # Preserve existing MakerVault typed native volumes on a *plain* T2
    # ModelPart beside T1 painted geometry. The same worker audits the
    # exact regional positive-E effect/negative cavity after real slicing.
    from scripts.prusa_native_colour_composition_smoke import primitive
    for role in ("modifier","negative"):
        region=primitive(role,35)
        plain_with_volume={**right,"modifier_volumes":[region]}
        with_volume=build_prusa_multi_colour_candidate(
            [(left,stl),(plain_with_volume,stl)],printer_ini=xl_printer,
            colour_tool_indices={1:1},bed_width=360,bed_depth=360,
            model_tools=[1,3])
        signed_volume=inspect_prusa_multi_colour(
            with_volume,printer_ini=xl_printer,tower=None)
        if (signed_volume[1]["tool"]!=2 or
                "volume_project" not in signed_volume[1]):
            raise AssertionError("XL plain model lost signed native typed volume.")
        validate_prusa_offline_multi_colour_inputs(
            project=with_volume,printer=xl_printer,filament=xl_palette,
            process=xl_process,tools=[1],tower=None)
        with TemporaryDirectory(prefix="prusa-xl-plain-"+role+"-") as tmp:
            work=Path(tmp)
            for name,data in (("input.3mf",with_volume),
                              ("printer.ini",xl_printer),
                              ("filament.ini",xl_palette),
                              ("process.ini",xl_process)):
                (work/name).write_bytes(data)
            (work/"prusa-offline-xl-colour.marker").write_text("v1")
            run_prusa(Path(binary),work,timeout_seconds=300)
            gcode=(work/"output.gcode").read_bytes()
            audit_prusa_positive_e(gcode)
            result=audit_prusa_multi_colour_gcode(
                gcode,with_volume,printer_ini=xl_printer,tower=None,
                process_ini=xl_process)
            if result["per_model_wall_moves"][1][2]["plain"]<20:
                raise AssertionError("XL plain typed volume lost actual T2 extrusion.")
            print("PASS: genuine XL5 painted T1 / plain T2 native",role,
                  "and isolated regional extrusion",result,
                  hashlib.sha256(gcode).hexdigest(),flush=True)
    # Pair two native typed regions on the plain independent head.
    # Real 2.9.7 must retain T1 paint, T2 plain extrusion, regional
    # density, and a genuinely empty disjoint subtractive cavity.
    compound_plain={**right,"modifier_volumes":[
        primitive("modifier",30),primitive("negative",40)]}
    compound_plate=build_prusa_multi_colour_candidate(
        [(left,stl),(compound_plain,stl)],printer_ini=xl_printer,
        colour_tool_indices={1:1},bed_width=360,bed_depth=360,
        model_tools=[1,3])
    signed_compound=inspect_prusa_multi_colour(
        compound_plate,printer_ini=xl_printer,tower=None)
    if signed_compound[1]["tool"]!=2 or "volume_project" not in signed_compound[1]:
        raise AssertionError("XL plain dual native volume project lost signed tool ownership.")
    validate_prusa_offline_multi_colour_inputs(
        project=compound_plate,printer=xl_printer,filament=xl_palette,
        process=xl_process,tools=[1],tower=None)
    with TemporaryDirectory(prefix="prusa-xl-plain-dual-region-") as tmp:
        work=Path(tmp)
        for name,data in (("input.3mf",compound_plate),
                          ("printer.ini",xl_printer),
                          ("filament.ini",xl_palette),
                          ("process.ini",xl_process)):
            (work/name).write_bytes(data)
        (work/"prusa-offline-xl-colour.marker").write_text("v1")
        run_prusa(Path(binary),work,timeout_seconds=300)
        gcode=(work/"output.gcode").read_bytes()
        audit_prusa_positive_e(gcode)
        receipt=audit_prusa_multi_colour_gcode(
            gcode,compound_plate,printer_ini=xl_printer,tower=None,
            process_ini=xl_process)
        if receipt["per_model_wall_moves"][1][2]["plain"]<20:
            raise AssertionError("XL typed modifier/cavity lost plain T2 deposition.")
        print("PASS: genuine XL5 painted T1 plus plain T2 density/cavity pair",
              receipt,hashlib.sha256(gcode).hexdigest(),flush=True)
    # Compose the *same* authenticated density/cavity stack with native
    # object-local variable-Z on that plain head. Existing signed regional
    # and Z audits must both succeed without losing T1 colour attribution.
    composite_layers={**compound_plain,"variable_layer_profile":{
        "version":1,"bands":[{"from_mm":4,"to_mm":16,"layer_mm":.12}]}}
    triple_plate=build_prusa_multi_colour_candidate(
        [(left,stl),(composite_layers,stl)],printer_ini=xl_printer,
        colour_tool_indices={1:1},bed_width=360,bed_depth=360,
        model_tools=[1,3])
    signed_triple=inspect_prusa_multi_colour(
        triple_plate,printer_ini=xl_printer,tower=None)
    if (signed_triple[1]["layer_bands"]!=[(4.,16.,.12)] or
            "volume_project" not in signed_triple[1]):
        raise AssertionError("XL native source discarded a requested compound operation.")
    validate_prusa_offline_multi_colour_inputs(
        project=triple_plate,printer=xl_printer,filament=xl_palette,
        process=xl_process,tools=[1],tower=None)
    with TemporaryDirectory(prefix="prusa-xl-plain-triple-native-") as tmp:
        work=Path(tmp)
        for name,data in (("input.3mf",triple_plate),
                          ("printer.ini",xl_printer),
                          ("filament.ini",xl_palette),
                          ("process.ini",xl_process)):
            (work/name).write_bytes(data)
        (work/"prusa-offline-xl-colour.marker").write_text("v1")
        run_prusa(Path(binary),work,timeout_seconds=300)
        gcode=(work/"output.gcode").read_bytes()
        audit_prusa_positive_e(gcode)
        checked=audit_prusa_multi_colour_gcode(
            gcode,triple_plate,printer_ini=xl_printer,tower=None,
            process_ini=xl_process)
        if checked["per_model_wall_moves"][1][2]["plain"]<20:
            raise AssertionError("XL three-operation plain model lost T2 output.")
        print("PASS: genuine XL5 painted T1 plus plain T2 density/cavity "
              "and variable-Z composition",checked,
              hashlib.sha256(gcode).hexdigest(),flush=True)
    # Independent XL toolheads also support object-local Prusa layer
    # ranges, unlike the pinned MMU wipe-tower path. Prove the same
    # painted T1 and plain T2 job preserves the plain neighbour's
    # requested .12 mm interval from actual spatial positive-E Z moves.
    layered_right={**right,"variable_layer_profile":{
        "version":1,"bands":[{"from_mm":4,"to_mm":16,"layer_mm":.12}]}}
    xl_layers=build_prusa_multi_colour_candidate(
        [(left,stl),(layered_right,stl)],printer_ini=xl_printer,
        colour_tool_indices={1:1},bed_width=360,bed_depth=360,
        model_tools=[1,3])
    signed_layers=inspect_prusa_multi_colour(
        xl_layers,printer_ini=xl_printer,tower=None)
    if (signed_layers[1]["tool"]!=2 or
            signed_layers[1]["layer_bands"]!=[(4.,16.,.12)]):
        raise AssertionError("XL plain T2 layer band was not signed to its ModelPart.")
    validate_prusa_offline_multi_colour_inputs(
        project=xl_layers,printer=xl_printer,filament=xl_palette,
        process=xl_process,tools=[1],tower=None)
    with TemporaryDirectory(prefix="prusa-xl-plain-layer-research-") as tmp:
        work=Path(tmp)
        for name,data in (("input.3mf",xl_layers),("printer.ini",xl_printer),
                          ("filament.ini",xl_palette),("process.ini",xl_process)):
            (work/name).write_bytes(data)
        (work/"prusa-offline-xl-colour.marker").write_text("v1")
        run_prusa(Path(binary),work,timeout_seconds=300)
        gcode=(work/"output.gcode").read_bytes()
        audit_prusa_positive_e(gcode)
        checked=audit_prusa_multi_colour_gcode(
            gcode,xl_layers,printer_ini=xl_printer,tower=None,
            process_ini=xl_process)
        if checked["per_model_wall_moves"][1][2]["plain"]<20:
            raise AssertionError("XL plain native T2 lost deposited variable layers.")
        print("PASS: genuine XL5 signed painted T1 and plain T2 "
              "native per-object variable-Z:",checked,
              hashlib.sha256(gcode).hexdigest(),flush=True)
    # The same signed native contract must not assume an XL's five tools.
    # Exercise the existing audited eight-head INDX-style independent
    # topology with a painted T1 wall and a plain T7 layer-range model.
    # This is real 2.9.7 G-code qualification, not firmware/dock proof.
    from scripts.prusa_native_indx_eight_tool_smoke import candidate_printer
    indx_printer=candidate_printer(xl_printer)
    indx_palette=compile_prusa_filament_palette(indx_printer,[
        "".join(f"{k} = {v}\n" for k,v in sorted({
            **original,"temperature":str(205+5*i),
            "first_layer_temperature":str(205+5*i)}.items())).encode()
        for i in range(8)])
    indx_plate=build_prusa_multi_colour_candidate(
        [(left,stl),(layered_right,stl)],printer_ini=indx_printer,
        colour_tool_indices={1:1},bed_width=360,bed_depth=360,
        model_tools=[1,8])
    signed=inspect_prusa_multi_colour(
        indx_plate,printer_ini=indx_printer,tower=None)
    if ([item["tool"] for item in signed]!=[1,7] or
            signed[1]["layer_bands"]!=[(4.,16.,.12)]):
        raise AssertionError("Eight-tool independent native plain assignment was lost.")
    validate_prusa_offline_multi_colour_inputs(
        project=indx_plate,printer=indx_printer,filament=indx_palette,
        process=xl_process,tools=[1],tower=None)
    with TemporaryDirectory(prefix="prusa-indx-painted-plain-native-") as tmp:
        work=Path(tmp)
        for name,data in (("input.3mf",indx_plate),
                          ("printer.ini",indx_printer),
                          ("filament.ini",indx_palette),
                          ("process.ini",xl_process)):
            (work/name).write_bytes(data)
        (work/"prusa-offline-xl-colour.marker").write_text("v1")
        run_prusa(Path(binary),work,timeout_seconds=300)
        gcode=(work/"output.gcode").read_bytes()
        audit_prusa_positive_e(gcode)
        receipt=audit_prusa_multi_colour_gcode(
            gcode,indx_plate,printer_ini=indx_printer,tower=None,
            process_ini=xl_process)
        if (receipt["per_model_wall_moves"][1][7]["plain"]<20 or
                receipt["per_model_wall_moves"][1][0]["plain"]>2 or
                any(receipt["tower_extrusion_moves"].values())):
            raise AssertionError("Independent T7 material or variable layers were not proven.")
        print("PASS: real eight-tool independent T1 paint + plain T7 "
              "per-model variable layers:",receipt,
              hashlib.sha256(gcode).hexdigest(),flush=True)
    # Independently qualify the full native 8-tool indexed palette with
    # the *same* density/cavity pair and per-object variable-Z. This
    # validates only pinned 2.9.7 offline G-code, not physical INDX docks.
    indx_compound=build_prusa_multi_colour_candidate(
        [(left,stl),(composite_layers,stl)],printer_ini=indx_printer,
        colour_tool_indices={1:1},bed_width=360,bed_depth=360,
        model_tools=[1,8])
    signed_compound=inspect_prusa_multi_colour(
        indx_compound,printer_ini=indx_printer,tower=None)
    if (signed_compound[1]["tool"]!=7 or
            signed_compound[1]["layer_bands"]!=[(4.,16.,.12)] or
            "volume_project" not in signed_compound[1]):
        raise AssertionError("INDX T7 native compound operation mapping was lost.")
    validate_prusa_offline_multi_colour_inputs(
        project=indx_compound,printer=indx_printer,
        filament=indx_palette,process=xl_process,tools=[1],tower=None)
    with TemporaryDirectory(prefix="prusa-indx-eight-compound-") as tmp:
        work=Path(tmp)
        for name,data in (("input.3mf",indx_compound),
                          ("printer.ini",indx_printer),
                          ("filament.ini",indx_palette),
                          ("process.ini",xl_process)):
            (work/name).write_bytes(data)
        (work/"prusa-offline-xl-colour.marker").write_text("v1")
        run_prusa(Path(binary),work,timeout_seconds=300)
        gcode=(work/"output.gcode").read_bytes()
        audit_prusa_positive_e(gcode)
        receipt=audit_prusa_multi_colour_gcode(
            gcode,indx_compound,printer_ini=indx_printer,tower=None,
            process_ini=xl_process)
        if (receipt["per_model_wall_moves"][1][7]["plain"]<20 or
                receipt["per_model_wall_moves"][1][0]["plain"]>2 or
                any(receipt["tower_extrusion_moves"].values())):
            raise AssertionError("Native INDX T7 compound deposition was not isolated.")
        print("PASS: native eight-head T1 painted/T7 plain density + cavity "
              "and variable-Z",receipt,
              hashlib.sha256(gcode).hexdigest(),flush=True)

if __name__=="__main__":
    main(*sys.argv[1:])
