"""Native-only research: MakerVault colour + manual support on one MMU model.

This never dispatches to a printer and does not loosen production admission.
Compare identical signed native 3MF geometry with and without support enforcer.
"""
import hashlib
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from core.slicer_plate_3mf import _triangles
from core.slicer_native_support_paint import _fingerprint
from core.slicer_prusa_colour_project import build_prusa_colour_candidate
from core.slicer_prusa_wipe_tower import add_prusa_native_wipe_tower
from core.slicer_prusa_filament_palette import compile_prusa_filament_palette
from core.slicer_prusa_purge import compile_prusa_purge_matrix
from core.slicer_prusa_process_settings import enable_prusa_painted_support
from scripts.prusa_generate_support_overhang import cantilever, support_mask
from scripts.prusa_native_support_fuzzy_combined_smoke import measure
from slicer_worker.prusa_vendor_profiles import (
    flatten_prusa_vendor_preset, validate_flat_prusa_preset)
from slicer_worker.prusa_gcode_audit import (
    audit_prusa_positive_e, run_prusa_mmu_with_numeric_recheck)
from slicer_worker.runner import run_prusa


def paint_front(source):
    triangles=list(_triangles(source))
    low=[min(p[i] for face in triangles for p in face) for i in range(3)]
    high=[max(p[i] for face in triangles for p in face) for i in range(3)]
    centre=((low[0]+high[0])/2,(low[1]+high[1])/2,low[2])
    local=[[tuple(p[i]-centre[i] for i in range(3)) for p in face]
           for face in triangles]
    faces=[i for i,face in enumerate(triangles)
           if all(abs(p[1]-low[1])<1e-5 for p in face)
           and max(p[2] for p in face)-min(p[2] for p in face)>3]
    if len(faces)<2:
        raise AssertionError("No qualified front colour facets")
    return {"version":2,"signature":_fingerprint(local),
            "palette":[{"color":"#777777","label":"T0"},
                       {"color":"#ee9900","label":"T1"}],
            "regions":[{"slot":1,"patches":[
                {"face":i,"polygon":[list(p) for p in local[i]]}
                for i in faces]}]}


def native_tool_deposition(gcode):
    active=0
    moved={0:0,1:0}
    e=0.0
    relative=False
    for raw in gcode.decode("utf-8").splitlines():
        line=raw.split(";",1)[0].strip()
        if not line:
            continue
        op=line.split()[0].upper()
        if op in ("T0","T1"):
            active=int(op[1:])
            e=0.0
        if op=="M82":
            relative=False
        elif op=="M83":
            relative=True
        elif op=="G92":
            for word in line.split()[1:]:
                if word.startswith("E"):
                    try: e=float(word[1:])
                    except ValueError: pass
        elif op in ("G1","G01"):
            values={}
            for word in line.split()[1:]:
                if len(word)>1 and word[0] in "XYZE":
                    try: values[word[0]]=float(word[1:])
                    except ValueError: continue
            if "E" in values:
                delta=values["E"] if relative else values["E"]-e
                e=e+values["E"] if relative else values["E"]
                if delta>1e-6 and ("X" in values or "Y" in values):
                    moved[active]=moved.get(active,0)+1
    return moved


def main(binary,vendor):
    raw=Path(vendor).read_bytes()
    digest=hashlib.sha256(raw).hexdigest()
    def preset(kind,name):
        return flatten_prusa_vendor_preset(
            raw,kind=kind,name=name,expected_sha256=digest)
    printer=preset("printer","Original Prusa i3 MK3S & MK3S+ MMU3")
    filament=validate_flat_prusa_preset(
        preset("filament","Generic PLA"),kind="filament")
    materials=[]
    for temp in (205,210,215,220,225):
        values={**filament,"temperature":str(temp),
                "first_layer_temperature":str(temp)}
        materials.append("".join(
            f"{k} = {v}\n" for k,v in sorted(values.items())).encode())
    palette=compile_prusa_filament_palette(printer,materials)
    process=enable_prusa_painted_support(
        preset("print","0.20mm NORMAL"),enforcers_only=True)
    process=compile_prusa_purge_matrix(
        printer,process,[[0 if i==j else 80 for j in range(5)]
                          for i in range(5)])
    mesh=cantilever()
    colour=paint_front(mesh)
    support=support_mask(mesh)
    results={}
    with TemporaryDirectory(prefix="prusa-mmu-colour-support-") as temp:
        for label,extra in (("colour",{}),
                            ("colour-support",{"support_paint":support})):
            row={"asset_id":"native-mmu-colour-support",
                 "x_mm":0,"y_mm":0,"z_mm":0,
                 "rotation_deg":0,"scale_percent":100,
                 "colour_paint":colour,**extra}
            project=build_prusa_colour_candidate(
                row,mesh,printer_ini=printer,colour_tool_indices={1:1},
                bed_width=250,bed_depth=210,research_compound=bool(extra))
            project=add_prusa_native_wipe_tower(
                project,x_mm=55,y_mm=150,rotation_deg=0,
                bed_width=250,bed_depth=210)
            directory=Path(temp)/label
            directory.mkdir()
            for name,contents in (
                ("input.3mf",project),("printer.ini",printer),
                ("filament.ini",palette),("process.ini",process)):
                (directory/name).write_bytes(contents)
            (directory/"prusa-offline-colour.marker").write_text("v1")
            _,gcode=run_prusa_mmu_with_numeric_recheck(
                run_prusa,Path(binary),directory,timeout_seconds=300,
                max_bytes=64*1024*1024)
            audit_prusa_positive_e(gcode)
            if label=="colour-support":
                from slicer_worker.prusa_offline_contract import (
                    validate_prusa_offline_colour_inputs)
                from slicer_worker.prusa_colour_gcode_audit import (
                    audit_prusa_offline_colour_gcode)
                from slicer_worker.prusa_colour_support import (
                    audit_prusa_colour_support_gcode)
                signed=validate_prusa_offline_colour_inputs(
                    project=project,printer=printer,filament=palette,
                    process=process,tool=1,tower=[55,150,0,250,210])
                assert signed["colour_support"],signed
                colour_proof=audit_prusa_offline_colour_gcode(
                    gcode,project,printer_ini=printer,tool=1,
                    tower=(55,150,0,250,210))
                support_proof=audit_prusa_colour_support_gcode(gcode,project)
                print("PASS: signed worker colour+support material and "
                      "moving support deposition",colour_proof,support_proof,
                      flush=True)
            supports,short_fuzzy=measure(gcode)
            tools=native_tool_deposition(gcode)
            results[label]={"support_paths":supports,"t1_paths":tools.get(1,0),
                            "t0_paths":tools.get(0,0)}
            print("Native MMU colour+support research",label,results[label],flush=True)
    baseline,combined=results["colour"],results["colour-support"]
    if (baseline["support_paths"]>2 or combined["support_paths"]<25 or
            combined["t1_paths"]<25 or baseline["t1_paths"]<25):
        raise AssertionError(("Native colour+support deposition unqualified",results))
    print("RESEARCH PASS: native Prusa MMU T1 colour and painted support material coexist",results,flush=True)


if __name__=="__main__":
    main(sys.argv[1],sys.argv[2])
