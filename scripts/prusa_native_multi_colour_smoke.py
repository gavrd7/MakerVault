"""Pinned genuine Prusa 2.9.7 test of two independently coloured models.

Uses two signed, separately fingerprinted source objects on the same MMU
plate, native T1 paint on the left front and T2 paint on the right back.
Measure actual moving positive-E exterior toolpaths and all three tools'
native wipe-tower purge, not merely successful CLI import.
"""
import hashlib
import math
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from core.slicer_plate_3mf import _triangles
from core.slicer_native_support_paint import _fingerprint
from core.slicer_prusa_colour_project import build_prusa_multi_colour_candidate
from core.slicer_prusa_wipe_tower import add_prusa_native_wipe_tower
from core.slicer_prusa_filament_palette import compile_prusa_filament_palette
from core.slicer_prusa_process_settings import apply_prusa_process_overrides
from core.slicer_prusa_purge import compile_prusa_purge_matrix
from scripts.prusa_generate_mmu_paint import fixture
from slicer_worker.prusa_vendor_profiles import (
    flatten_prusa_vendor_preset,validate_flat_prusa_preset)
from slicer_worker.prusa_gcode_audit import (
    run_prusa_mmu_with_numeric_recheck,WORD,audit_prusa_positive_e)
from slicer_worker.runner import run_prusa


def audit_regions(raw):
    """Classify 3D toolpaths only when real positive E and XY motion occur."""
    position=[None,None,None]
    active=None
    e=0.
    relative_e=relative_xyz=False
    role=""
    counts={tool:{"left-front":0,"left-back":0,
                  "right-front":0,"right-back":0,"tower":0}
            for tool in (0,1,2)}
    for index,line in enumerate(raw.decode("utf-8").splitlines()):
        if index>2_000_000 or len(line)>16384:
            raise ValueError("Multi-model paint G-code exceeds audit limit.")
        if line.startswith(";TYPE:"):
            role=line.partition(":")[2].strip().lower()
        cmd=line.split(";",1)[0].strip()
        if not cmd:continue
        op=cmd.split(None,1)[0].upper()
        if op.startswith("T") and op[1:].isdigit():
            active=int(op[1:])
            if active not in counts:
                raise ValueError("Unexpected native painted colour tool.")
            continue
        if op not in ("M82","M83","G90","G91","G92",
                      "G0","G00","G1","G01"):
            continue
        words={k.upper():float(v) for k,v in WORD.findall(cmd)}
        if any(not math.isfinite(v) for v in words.values()):
            raise ValueError("Nonfinite native painted colour G-code.")
        if op=="M82":relative_e=False
        elif op=="M83":relative_e=True
        elif op=="G90":relative_xyz=False
        elif op=="G91":relative_xyz=True
        elif op=="G92":
            e=words.get("E",e)
            for i,key in enumerate("XYZ"):
                if key in words:position[i]=words[key]
        else:
            before=tuple(position)
            for i,key in enumerate("XYZ"):
                if key in words:
                    position[i]=(position[i]+words[key] if relative_xyz and
                                 position[i] is not None else None if relative_xyz
                                 else words[key])
            if "E" not in words:continue
            delta=words["E"] if relative_e else words["E"]-e
            e=e+words["E"] if relative_e else words["E"]
            if (delta<=1e-6 or op not in ("G1","G01") or
                    active not in counts or any(n is None for n in before+tuple(position))):
                continue
            middle=tuple((a+b)/2 for a,b in zip(before,position))
            distance=math.hypot(position[0]-before[0],position[1]-before[1])
            if (distance>1e-6 and role=="wipe tower" and
                    49<=middle[0]<=120 and 135<=middle[1]<=195):
                counts[active]["tower"]+=1
            if distance<=1e-6 or role!="external perimeter" or not 2<middle[2]<18:
                continue
            for name,x,y in (("left-front",90,95),("left-back",90,115),
                             ("right-front",160,95),("right-back",160,115)):
                if x-11<=middle[0]<=x+11 and abs(middle[1]-y)<1.5:
                    counts[active][name]+=1
    if (counts[1]["left-front"]<30 or counts[2]["right-back"]<30 or
            counts[0]["left-back"]<30 or counts[0]["right-front"]<30 or
            any(counts[t][name]>2 for t,name in (
                (1,"left-back"),(1,"right-front"),(1,"right-back"),
                (2,"left-front"),(2,"left-back"),(2,"right-front"))) or
            any(counts[t]["tower"]<10 for t in (0,1,2))):
        raise AssertionError(("Independent native 3MF MMU paint leakage or missing purges",counts))
    return counts


def main(binary,vendor):
    source=Path(vendor).read_bytes()
    digest=hashlib.sha256(source).hexdigest()
    def preset(kind,name):
        return flatten_prusa_vendor_preset(
            source,kind=kind,name=name,expected_sha256=digest)
    printer=preset("printer","Original Prusa i3 MK3S & MK3S+ MMU3")
    filament=validate_flat_prusa_preset(
        preset("filament","Generic PLA"),kind="filament")
    palette=compile_prusa_filament_palette(printer,[
        "".join(f"{k} = {v}\n" for k,v in sorted({
            **filament,"temperature":str(temp),
            "first_layer_temperature":str(temp)}.items())).encode()
        for temp in (205,210,215,220,225)])
    process=compile_prusa_purge_matrix(
        printer,apply_prusa_process_overrides(
            preset("print","0.20mm NORMAL"),
            {"layer_height":.16,"wall_loops":3}),
        [[0 if a==b else 80 for b in range(5)] for a in range(5)])
    stl,_,_,left_paint=fixture(include_paint=True)
    faces=list(_triangles(stl))
    low=[min(p[i] for face in faces for p in face) for i in range(3)]
    high=[max(p[i] for face in faces for p in face) for i in range(3)]
    centre=((low[0]+high[0])/2,(low[1]+high[1])/2,low[2])
    local=[[tuple(p[i]-centre[i] for i in range(3)) for p in face]
           for face in faces]
    back=[{"face":i,"polygon":[list(p) for p in face]}
          for i,face in enumerate(local)
          if all(abs(p[1]-10)<1e-5 for p in face)]
    if len(back)!=2:
        raise AssertionError("Right independent painted back face missing.")
    right_paint={**left_paint,
                 "signature":_fingerprint(local),
                 "palette":[*left_paint["palette"],{
                     "color":"#fadd4d","label":"T2"}],
                 "regions":[{"slot":2,"patches":back}]}
    rows=[({"asset_id":"left-painted","x_mm":-35,"y_mm":0,
            "z_mm":0,"rotation_deg":0,"scale_percent":100,
            "colour_paint":left_paint},stl),
          ({"asset_id":"right-painted","x_mm":35,"y_mm":0,
            "z_mm":0,"rotation_deg":0,"scale_percent":100,
            "colour_paint":right_paint},stl)]
    project=build_prusa_multi_colour_candidate(
        rows,printer_ini=printer,colour_tool_indices={1:1,2:2},
        bed_width=250,bed_depth=210)
    project=add_prusa_native_wipe_tower(
        project,x_mm=55,y_mm=150,rotation_deg=0,
        bed_width=250,bed_depth=210)
    from slicer_worker.prusa_multi_colour import (
        inspect_prusa_multi_colour,audit_prusa_multi_colour_gcode)
    signed=inspect_prusa_multi_colour(
        project,printer_ini=printer,tower=(55,150,0,250,210))
    if tuple(obj["tool"] for obj in signed)!=(1,2):
        raise AssertionError("Model-local T1/T2 paint identity was not retained.")
    with TemporaryDirectory(prefix="prusa-independent-painted-") as folder:
        work=Path(folder)
        for filename,data in (
                ("input.3mf",project),("printer.ini",printer),
                ("filament.ini",palette),("process.ini",process)):
            (work/filename).write_bytes(data)
        (work/"prusa-offline-colour.marker").write_text("v1")
        _,gcode=run_prusa_mmu_with_numeric_recheck(
            run_prusa,Path(binary),work,timeout_seconds=300,
            max_bytes=64*1024*1024,
            output_audit=lambda candidate:audit_prusa_multi_colour_gcode(
                candidate,project,printer_ini=printer,
                tower=(55,150,0,250,210)))
        audit_prusa_positive_e(gcode)
        # The fixed public synthetic plate may log its expected regions.
        # Qualify the true native tool separation before any softer
        # source-driven fallback could mask an upstream paint failure.
        direct=audit_regions(gcode)
        print("Native Prusa synthetic two-object colour movements",
              direct,flush=True)
        proof=audit_prusa_multi_colour_gcode(
            gcode,project,printer_ini=printer,tower=(55,150,0,250,210))
        print("PASS: native independent T1/T2 painted ModelParts",
              direct,proof,
              hashlib.sha256(gcode).hexdigest(),flush=True)

    # Two swatches on one ModelPart, a different assigned swatch on its neighbour.
    multi_paint={**right_paint,"regions":[*left_paint["regions"],*right_paint["regions"]]}
    multi_rows=[({**rows[0][0],"colour_paint":multi_paint},stl),
                ({**rows[1][0],"colour_paint":{**right_paint,
                    "regions":[{"slot":1,"patches":back}]}},stl)]
    multi_project=build_prusa_multi_colour_candidate(
        multi_rows,printer_ini=printer,colour_tool_indices={1:1,2:2},
        bed_width=250,bed_depth=210)
    multi_project=add_prusa_native_wipe_tower(
        multi_project,x_mm=55,y_mm=150,rotation_deg=0,bed_width=250,bed_depth=210)
    multi_tower=(55,150,0,250,210)
    multi_signed=inspect_prusa_multi_colour(
        multi_project,printer_ini=printer,tower=multi_tower)
    assert multi_signed[0]["tools"]==(1,2) and multi_signed[1]["tool"]==1
    with TemporaryDirectory(prefix="prusa-model-local-multi-swatch-") as folder:
        work=Path(folder)
        for filename,payload in (("input.3mf",multi_project),("printer.ini",printer),
                                 ("filament.ini",palette),("process.ini",process)):
            (work/filename).write_bytes(payload)
        (work/"prusa-offline-colour.marker").write_text("v1")
        _,gcode=run_prusa_mmu_with_numeric_recheck(
            run_prusa,Path(binary),work,timeout_seconds=300,max_bytes=64*1024*1024,
            output_audit=lambda candidate:audit_prusa_multi_colour_gcode(
                candidate,multi_project,printer_ini=printer,tower=multi_tower))
        proof=audit_prusa_multi_colour_gcode(
            gcode,multi_project,printer_ini=printer,tower=multi_tower)
        assert proof["per_model_multi_surface_moves"][0][1][1]>=8
        assert proof["per_model_multi_surface_moves"][0][2][2]>=8
        print("PASS: native model-local multi-swatch plate",proof,flush=True)

    # Multi-swatch paint and a typed native infill modifier share the same
    # independently fingerprinted ModelPart and real regional-E audit.
    from scripts.prusa_native_colour_composition_smoke import primitive
    typed_rows=[({**multi_rows[0][0],
                  "modifier_volumes":[primitive("modifier",-41)]},stl),
                multi_rows[1]]
    typed_project=build_prusa_multi_colour_candidate(
        typed_rows,printer_ini=printer,colour_tool_indices={1:1,2:2},
        bed_width=250,bed_depth=210)
    typed_project=add_prusa_native_wipe_tower(
        typed_project,x_mm=55,y_mm=150,rotation_deg=0,
        bed_width=250,bed_depth=210)
    typed_signed=inspect_prusa_multi_colour(
        typed_project,printer_ini=printer,tower=multi_tower)
    assert typed_signed[0]["tools"]==(1,2)
    assert "volume_project" in typed_signed[0]
    with TemporaryDirectory(prefix="prusa-multi-swatch-typed-region-") as folder:
        work=Path(folder)
        for filename,raw in (("input.3mf",typed_project),("printer.ini",printer),
                             ("filament.ini",palette),("process.ini",process)):
            (work/filename).write_bytes(raw)
        (work/"prusa-offline-colour.marker").write_text("v1")
        _,gcode=run_prusa_mmu_with_numeric_recheck(
            run_prusa,Path(binary),work,timeout_seconds=300,max_bytes=64*1024*1024,
            output_audit=lambda candidate:audit_prusa_multi_colour_gcode(
                candidate,typed_project,printer_ini=printer,tower=multi_tower))
        proof=audit_prusa_multi_colour_gcode(
            gcode,typed_project,printer_ini=printer,tower=multi_tower)
        assert proof["per_model_multi_surface_moves"][0][1][1]>=8
        assert proof["per_model_multi_surface_moves"][0][2][2]>=8
        print("PASS: native multi-swatch and typed volume coexist",
              proof,flush=True)

    # A separately painted MMU ModelPart must retain support, seam and fuzzy
    # material semantics while its neighbour prints a different colour.
    from scripts.prusa_generate_support_overhang import cantilever,support_mask
    from scripts.prusa_native_mmu_colour_support_research import paint_front
    from scripts.prusa_native_semantic_composition_smoke import opposite_wall
    from core.slicer_prusa_process_settings import (
        enable_prusa_painted_support,qualify_prusa_seam_process)
    cantilever_mesh=cantilever()
    painted_semantic={
        "asset_id":"mmu-local-semantic","x_mm":-35,"y_mm":-25,
        "z_mm":0,"rotation_deg":0,"scale_percent":100,
        "colour_paint":paint_front(cantilever_mesh),
        "support_paint":support_mask(cantilever_mesh),
        "seam_paint":opposite_wall(cantilever_mesh),
        "fuzzy_skin_paint":opposite_wall(cantilever_mesh)}
    neighbour={**rows[1][0],"y_mm":25}
    native_semantic=build_prusa_multi_colour_candidate(
        [(painted_semantic,cantilever_mesh),(neighbour,stl)],
        printer_ini=printer,colour_tool_indices={1:1,2:2},
        bed_width=250,bed_depth=210)
    native_semantic=add_prusa_native_wipe_tower(
        native_semantic,x_mm=55,y_mm=150,rotation_deg=0,
        bed_width=250,bed_depth=210)
    signed_semantic=inspect_prusa_multi_colour(
        native_semantic,printer_ini=printer,tower=multi_tower)
    assert signed_semantic[0]["semantic_channels"]==("fuzzy","seam","support")
    assert "semantic_project" not in signed_semantic[1]
    combined_process=qualify_prusa_seam_process(
        enable_prusa_painted_support(process,enforcers_only=True),"random")
    from slicer_worker.prusa_offline_contract import validate_prusa_offline_multi_colour_inputs
    signed_process=validate_prusa_offline_multi_colour_inputs(
        project=native_semantic,printer=printer,filament=palette,
        process=combined_process,tools=[1,2],tower=list(multi_tower))
    assert signed_process["tools"]==[1,2]
    with TemporaryDirectory(prefix="prusa-semantic-multi-plate-") as folder:
        work=Path(folder)
        for filename,raw in (
                ("input.3mf",native_semantic),("printer.ini",printer),
                ("filament.ini",palette),("process.ini",combined_process)):
            (work/filename).write_bytes(raw)
        (work/"prusa-offline-colour.marker").write_text("v1")
        _,gcode=run_prusa_mmu_with_numeric_recheck(
            run_prusa,Path(binary),work,timeout_seconds=300,
            max_bytes=64*1024*1024,
            output_audit=lambda candidate:audit_prusa_multi_colour_gcode(
                candidate,native_semantic,printer_ini=printer,
                tower=multi_tower,process_ini=combined_process))
        signed_gcode=audit_prusa_multi_colour_gcode(
            gcode,native_semantic,printer_ini=printer,tower=multi_tower,
            process_ini=combined_process)
        print("PASS: native MMU multi-model semantic paint and independent swatches",
              signed_gcode,hashlib.sha256(gcode).hexdigest(),flush=True)

    # Verify independent MakerVault Object controls survive the same painted
    # 3MF route, rather than silently reverting to global print settings.
    altered=[({**item,"process_overrides":{"wall_loops":3+i*2,
              "sparse_infill_density":25+i*20,
              "internal_solid_infill_speed":55+i*10,
              "gap_infill_speed":18+i*3,
              "bridge_speed":29+i*4}},raw)
             for i,(item,raw) in enumerate(rows)]
    adjusted=build_prusa_multi_colour_candidate(
        altered,printer_ini=printer,colour_tool_indices={1:1,2:2},
        bed_width=250,bed_depth=210)
    adjusted=add_prusa_native_wipe_tower(
        adjusted,x_mm=55,y_mm=150,rotation_deg=0,bed_width=250,bed_depth=210)
    with TemporaryDirectory(prefix="prusa-painted-object-settings-") as folder:
        work=Path(folder)
        for filename,data in (
                ("input.3mf",adjusted),("printer.ini",printer),
                ("filament.ini",palette),("process.ini",process)):
            (work/filename).write_bytes(data)
        (work/"prusa-offline-colour.marker").write_text("v1")
        _,gcode=run_prusa_mmu_with_numeric_recheck(
            run_prusa,Path(binary),work,timeout_seconds=300,
            max_bytes=64*1024*1024,
            output_audit=lambda candidate:audit_prusa_multi_colour_gcode(
                candidate,adjusted,printer_ini=printer,
                tower=(55,150,0,250,210)))
        proof=audit_prusa_multi_colour_gcode(
            gcode,adjusted,printer_ini=printer,tower=(55,150,0,250,210))
        print("PASS: native independent painted Object process overrides",proof,flush=True)

    # Reuse exactly the same native project and auditor with three separated
    # models, reordered nonconsecutive tools, and a repeated painted swatch.
    # This is an additional genuine binary gate, not a mocked acceptance.
    extra=({**rows[0][0],"asset_id":"third-painted","x_mm":-85,
            "y_mm":-55},stl)
    expanded=build_prusa_multi_colour_candidate(
        [*rows,extra],printer_ini=printer,colour_tool_indices={1:4,2:2},
        bed_width=250,bed_depth=210)
    expanded=add_prusa_native_wipe_tower(
        expanded,x_mm=55,y_mm=150,rotation_deg=0,
        bed_width=250,bed_depth=210)
    signed=inspect_prusa_multi_colour(
        expanded,printer_ini=printer,tower=(55,150,0,250,210))
    if tuple(obj["tool"] for obj in signed)!=(4,2,4):
        raise AssertionError("Expanded native paint assignments changed.")
    with TemporaryDirectory(prefix="prusa-expanded-painted-") as folder:
        work=Path(folder)
        for filename,data in (
                ("input.3mf",expanded),("printer.ini",printer),
                ("filament.ini",palette),("process.ini",process)):
            (work/filename).write_bytes(data)
        (work/"prusa-offline-colour.marker").write_text("v1")
        _,gcode=run_prusa_mmu_with_numeric_recheck(
            run_prusa,Path(binary),work,timeout_seconds=300,
            max_bytes=64*1024*1024,
            output_audit=lambda candidate:audit_prusa_multi_colour_gcode(
                candidate,expanded,printer_ini=printer,
                tower=(55,150,0,250,210)))
        audit_prusa_positive_e(gcode)
        # Capture exact moving, explicitly typed tower deposition for every
        # selected tool. Never suppress the strict production audit failure.
        from slicer_worker.runner import WorkerError
        try:
            proof=audit_prusa_multi_colour_gcode(
                gcode,expanded,printer_ini=printer,tower=(55,150,0,250,210))
        except WorkerError:
            active=None
            role=""
            movements={0:0,2:0,4:0}
            for line in gcode.decode("utf-8").splitlines():
                if line.startswith(";TYPE:"):
                    role=line.partition(":")[2].strip().lower()
                elif line.startswith("T") and line[1:].isdigit():
                    active=int(line[1:])
                elif line.startswith(("G1 ","G01 ")) and role=="wipe tower" and active in movements:
                    if " E" in line and (" X" in line or " Y" in line):
                        movements[active]+=1
            print("Expanded MMU tower evidence by active tool",movements,flush=True)
            raise
        print("PASS: expanded native T4/T2/T4 painted ModelParts",
              proof,hashlib.sha256(gcode).hexdigest(),flush=True)

    # Independently selected and bound native density modifier on first
    # painted model; the second retains its own unmodified material.
    from scripts.prusa_native_colour_composition_smoke import primitive
    modified_rows=[({**rows[0][0],
        "modifier_volumes":[primitive("modifier",-41)]},rows[0][1]),rows[1]]
    modified=build_prusa_multi_colour_candidate(
        modified_rows,printer_ini=printer,colour_tool_indices={1:1,2:2},
        bed_width=250,bed_depth=210)
    modified=add_prusa_native_wipe_tower(
        modified,x_mm=55,y_mm=150,rotation_deg=0,
        bed_width=250,bed_depth=210)
    with TemporaryDirectory(prefix="prusa-independent-painted-modifier-") as folder:
        work=Path(folder)
        for name,data in (("input.3mf",modified),("printer.ini",printer),
                          ("filament.ini",palette),("process.ini",process)):
            (work/name).write_bytes(data)
        (work/"prusa-offline-colour.marker").write_text("v1")
        _,gcode=run_prusa_mmu_with_numeric_recheck(
            run_prusa,Path(binary),work,timeout_seconds=300,max_bytes=64*1024*1024,
            output_audit=lambda candidate:audit_prusa_multi_colour_gcode(
                candidate,modified,printer_ini=printer,
                tower=(55,150,0,250,210)))
        proof=audit_prusa_multi_colour_gcode(
            gcode,modified,printer_ini=printer,tower=(55,150,0,250,210))
        print("PASS: separate native painted ModelPart with typed modifier",
              proof,flush=True)

    # Reuse the existing signed per-ModelPart two-volume modifier/cavity
    # contract with independent ModelPart/T1 material ownership. The worker
    # must audit both positive-E density deposition and strictly empty cavity.
    compound_rows=[({**rows[0][0],
        "modifier_volumes":[primitive("modifier",-41),
                             primitive("negative",-29)]},rows[0][1]),rows[1]]
    compound_plate=build_prusa_multi_colour_candidate(
        compound_rows,printer_ini=printer,colour_tool_indices={1:1,2:2},
        bed_width=250,bed_depth=210)
    compound_plate=add_prusa_native_wipe_tower(
        compound_plate,x_mm=55,y_mm=150,rotation_deg=0,
        bed_width=250,bed_depth=210)
    with TemporaryDirectory(prefix="prusa-independent-painted-compound-") as folder:
        work=Path(folder)
        for name,data in (("input.3mf",compound_plate),("printer.ini",printer),
                          ("filament.ini",palette),("process.ini",process)):
            (work/name).write_bytes(data)
        (work/"prusa-offline-colour.marker").write_text("v1")
        _,gcode=run_prusa_mmu_with_numeric_recheck(
            run_prusa,Path(binary),work,timeout_seconds=300,max_bytes=64*1024*1024,
            output_audit=lambda candidate:audit_prusa_multi_colour_gcode(
                candidate,compound_plate,printer_ini=printer,
                tower=(55,150,0,250,210)))
        proof=audit_prusa_multi_colour_gcode(
            gcode,compound_plate,printer_ini=printer,tower=(55,150,0,250,210))
        print("PASS: independent painted model plus signed modifier/cavity pair",
              proof,flush=True)

    # Independent heads use the identical model/tool mapping with no tower.
    # XL5 uses its reviewed vendor preset; INDX8 uses the existing synthetic
    # eight-head fixture, not a claim of physical INDX pickup validation.
    from scripts.prusa_native_indx_eight_tool_smoke import candidate_printer
    from slicer_worker.prusa_offline_contract import validate_prusa_offline_multi_colour_inputs
    from slicer_worker.service import _decode_payload
    import base64
    import uuid
    xl=preset("printer","Original Prusa XL - 5T 0.4 nozzle")
    xl=b"\n".join(
        b"binary_gcode = 0" if line.split(b"=",1)[0].strip()==b"binary_gcode" else line
        for line in xl.splitlines())+b"\n"
    options=validate_flat_prusa_preset(preset("print","0.20mm NORMAL"),kind="print")
    for key in ("wipe_tower","wipe_into_infill","wipe_into_objects"):
        options[key]="0"
    independent_process=apply_prusa_process_overrides(
        "".join(f"{k} = {v}\n" for k,v in sorted(options.items())).encode(),
        {"layer_height":.16,"wall_loops":3})
    for count,machine,selected in ((5,xl,{1:4,2:2}),
                                  (8,candidate_printer(xl),{1:7,2:5})):
        independent_palette=compile_prusa_filament_palette(machine,[
            "".join(f"{k} = {v}\n" for k,v in sorted({
                **filament,"temperature":str(205+5*n),
                "first_layer_temperature":str(205+5*n)}.items())).encode()
            for n in range(count)])
        selected_rows=[*rows,extra]
        # Real variable-Z proof is needed only for native independent heads:
        # upstream MMU with layer ranges produced no output.
        if count==5:
            selected_rows[0]=({**selected_rows[0][0],
                "variable_layer_profile":{"version":1,"bands":[
                    {"from_mm":4,"to_mm":16,"layer_mm":.12}]}},
                selected_rows[0][1])
        independent=build_prusa_multi_colour_candidate(
            selected_rows,printer_ini=machine,colour_tool_indices=selected,
            bed_width=360,bed_depth=360)
        tools=sorted(selected.values())
        validate_prusa_offline_multi_colour_inputs(
            project=independent,printer=machine,filament=independent_palette,
            process=independent_process,tools=tools,tower=None)
        enc=lambda raw:base64.b64encode(raw).decode()
        receipt=_decode_payload({
            "job_id":str(uuid.uuid4()),"engine":"prusaslicer",
            "engine_version":"2.9.7","model_format":"3mf",
            "model":enc(independent),"printer_profile":enc(machine),
            "filament_profile":enc(independent_palette),
            "process_profile":enc(independent_process),
            "prusa_offline_multi_colour":{"tools":tools,"tower":None}})
        assert receipt["prusa_offline_multi_colour"]=={"tools":tools,"tower":None}
        with TemporaryDirectory(prefix="prusa-independent-head-paint-") as folder:
            work=Path(folder)
            for name,data in (("input.3mf",independent),("printer.ini",machine),
                              ("filament.ini",independent_palette),
                              ("process.ini",independent_process)):
                (work/name).write_bytes(data)
            (work/"prusa-offline-xl-colour.marker").write_text("v1")
            run_prusa(Path(binary),work,timeout_seconds=300)
            gcode=(work/"output.gcode").read_bytes()
            audit_prusa_positive_e(gcode)
            proof=audit_prusa_multi_colour_gcode(
                gcode,independent,printer_ini=machine,tower=None,
                process_ini=independent_process)
            assert not any(proof["tower_extrusion_moves"].values())
            print("PASS: independent native multi-model colour",count,proof,
                  hashlib.sha256(gcode).hexdigest(),flush=True)


    # Two different source-signed split masks on separate models.
    def split(paint):
        patches=[]
        for patch in paint["regions"][0]["patches"]:
            a,b,c=patch["polygon"]
            ac=[(a[i]+c[i])/2 for i in range(3)]
            patches.append({"face":patch["face"],"polygon":[a,b,ac]})
        return {**paint,"regions":[{"slot":paint["regions"][0]["slot"],
                 "patches":patches}]}
    split_rows=[({**item,"colour_paint":split(item["colour_paint"])},raw)
                for item,raw in rows]
    split_project=build_prusa_multi_colour_candidate(
        split_rows,printer_ini=printer,colour_tool_indices={1:1,2:2},
        bed_width=250,bed_depth=210)
    split_project=add_prusa_native_wipe_tower(
        split_project,x_mm=55,y_mm=150,rotation_deg=0,bed_width=250,bed_depth=210)
    tower=(55,150,0,250,210)
    assert all("mask" in entry for entry in inspect_prusa_multi_colour(
        split_project,printer_ini=printer,tower=tower))
    with TemporaryDirectory(prefix="prusa-multi-split-paint-") as folder:
        work=Path(folder)
        for name,data in (("input.3mf",split_project),("printer.ini",printer),
                          ("filament.ini",palette),("process.ini",process)):
            (work/name).write_bytes(data)
        (work/"prusa-offline-colour.marker").write_text("v1")
        _,gcode=run_prusa_mmu_with_numeric_recheck(
            run_prusa,Path(binary),work,timeout_seconds=300,max_bytes=64*1024*1024,
            output_audit=lambda candidate:audit_prusa_multi_colour_gcode(
                candidate,split_project,printer_ini=printer,
                tower=(55,150,0,250,210)))
        proof=audit_prusa_multi_colour_gcode(
            gcode,split_project,printer_ini=printer,tower=tower)
        print("PASS: native independently split painted walls",proof,flush=True)

    # Curved and planar models share a native project and source-scoped
    # 3D facet auditor; their paint assignments must remain independent.
    from scripts.prusa_native_indx_curved_smoke import cylinder_stl, mask_for
    curved_mesh=cylinder_stl()
    curved={"asset_id":"curved-independent","x_mm":-45,"y_mm":-45,
            "z_mm":0,"rotation_deg":0,"scale_percent":100,
            "colour_paint":mask_for(curved_mesh)}
    mixed=build_prusa_multi_colour_candidate(
        [(curved,curved_mesh),rows[1]],printer_ini=printer,
        colour_tool_indices={1:1,2:2},bed_width=250,bed_depth=210)
    mixed=add_prusa_native_wipe_tower(
        mixed,x_mm=55,y_mm=150,rotation_deg=0,bed_width=250,bed_depth=210)
    scoped=inspect_prusa_multi_colour(
        mixed,printer_ini=printer,tower=(55,150,0,250,210))
    assert "curved" in scoped[0] and "painted" in scoped[1]
    with TemporaryDirectory(prefix="prusa-multi-curved-") as folder:
        work=Path(folder)
        for name,data in (("input.3mf",mixed),("printer.ini",printer),
                          ("filament.ini",palette),("process.ini",process)):
            (work/name).write_bytes(data)
        (work/"prusa-offline-colour.marker").write_text("v1")
        _,gcode=run_prusa_mmu_with_numeric_recheck(
            run_prusa,Path(binary),work,timeout_seconds=300,max_bytes=64*1024*1024,
            output_audit=lambda candidate:audit_prusa_multi_colour_gcode(
                candidate,mixed,printer_ini=printer,
                tower=(55,150,0,250,210)))
        proof=audit_prusa_multi_colour_gcode(
            gcode,mixed,printer_ini=printer,tower=(55,150,0,250,210))
        print("PASS: native multi-object curved and planar paint",proof,flush=True)

    # The same XL5 signed 30-degree planar mask must retain its native
    # T1 material identity when sliced beside an independently painted cube.
    from slicer_worker.prusa_slanted_surface import inspect_prusa_slanted_surface
    slope_paint=left_paint["regions"][0]["patches"][0]
    a,b,c=slope_paint["polygon"]
    half=lambda p,q:[(p[i]+q[i])/2 for i in range(3)]
    slope={**left_paint,"regions":[{"slot":1,"patches":[{
        "face":slope_paint["face"],"polygon":[a,half(a,b),half(a,c)]}]}]}
    angled=({**rows[0][0],"asset_id":"angled-painted","x_mm":-45,
             "y_mm":-45,"rotation_xyz_deg":[30,0],"colour_paint":slope},stl)
    # Use the reviewed, text-G-code XL profile and no MMU tower.
    from scripts.prusa_native_indx_eight_tool_smoke import candidate_printer
    xl_profile=preset("printer","Original Prusa XL - 5T 0.4 nozzle")
    xl_profile=b"\n".join(
        b"binary_gcode = 0" if line.split(b"=",1)[0].strip()==b"binary_gcode" else line
        for line in xl_profile.splitlines())+b"\n"
    xl_project=build_prusa_multi_colour_candidate(
        [angled,rows[1]],printer_ini=xl_profile,colour_tool_indices={1:1,2:2},
        bed_width=360,bed_depth=360)
    angled_receipt=inspect_prusa_multi_colour(
        xl_project,printer_ini=xl_profile,tower=None)
    assert "slanted" in angled_receipt[0] and "painted" in angled_receipt[1]
    xl_filament=compile_prusa_filament_palette(xl_profile,[
        "".join(f"{k} = {v}\n" for k,v in sorted({
            **filament,"temperature":str(205+5*n),
            "first_layer_temperature":str(205+5*n)}.items())).encode()
        for n in range(5)])
    opts=validate_flat_prusa_preset(preset("print","0.20mm NORMAL"),kind="print")
    for key in ("wipe_tower","wipe_into_infill","wipe_into_objects"):
        opts[key]="0"
    xl_process=apply_prusa_process_overrides(
        "".join(f"{k} = {v}\n" for k,v in sorted(opts.items())).encode(),
        {"layer_height":.16,"wall_loops":3})
    # The shared painter already exports native layer ranges for an Object.
    # Qualify the single independent painted ModelPart against its genuine
    # source footprint and deposited Z intervals, not only 3MF metadata.
    from core.slicer_prusa_colour_project import build_prusa_colour_candidate
    from slicer_worker.prusa_offline_contract import validate_prusa_offline_xl_colour_inputs
    layered={**rows[0][0],"variable_layer_profile":{"version":1,
             "bands":[{"from_mm":4,"to_mm":16,"layer_mm":.12}]}}
    single_xl=build_prusa_colour_candidate(
        layered,rows[0][1],printer_ini=xl_profile,
        colour_tool_indices={1:4},bed_width=360,bed_depth=360)
    signed_xl=validate_prusa_offline_xl_colour_inputs(
        project=single_xl,printer=xl_profile,filament=xl_filament,
        process=xl_process,tool=4)
    assert signed_xl["painted_layers"],signed_xl
    with TemporaryDirectory(prefix="prusa-xl-single-painted-variable-z-") as folder:
        work=Path(folder)
        for name,data in (("input.3mf",single_xl),("printer.ini",xl_profile),
                          ("filament.ini",xl_filament),("process.ini",xl_process)):
            (work/name).write_bytes(data)
        (work/"prusa-offline-xl-colour.marker").write_text("v1")
        run_prusa(Path(binary),work,timeout_seconds=300)
        gcode=(work/"output.gcode").read_bytes()
        from slicer_worker.prusa_colour_gcode_audit import audit_prusa_xl_colour_gcode
        audit_prusa_xl_colour_gcode(
            gcode,single_xl,printer_ini=xl_profile,tool=4)
        proof=audit_prusa_multi_colour_gcode(
            gcode,single_xl,printer_ini=xl_profile,tower=None,
            process_ini=xl_process)
        print("PASS: native single XL painted ModelPart variable-Z schedule",
              proof,flush=True)

    # Independent heads should reuse the same qualified source-bound native
    # modifier/cavity ModelPart mapping as MMU, without inventing tower purges.
    # The real pinned XL5 CLI and regional G-code audit determine eligibility.
    xl_compound_rows=[({**rows[0][0],
        "modifier_volumes":[primitive("modifier",-41),
                             primitive("negative",-29)]},rows[0][1]),rows[1]]
    xl_compound=build_prusa_multi_colour_candidate(
        xl_compound_rows,printer_ini=xl_profile,
        colour_tool_indices={1:4,2:2},bed_width=360,bed_depth=360)
    xl_signed=validate_prusa_offline_multi_colour_inputs(
        project=xl_compound,printer=xl_profile,filament=xl_filament,
        process=xl_process,tools=[2,4],tower=None)
    assert xl_signed["offline_only"],xl_signed
    with TemporaryDirectory(prefix="prusa-xl-independent-colour-compound-") as folder:
        work=Path(folder)
        for name,data in (("input.3mf",xl_compound),("printer.ini",xl_profile),
                          ("filament.ini",xl_filament),("process.ini",xl_process)):
            (work/name).write_bytes(data)
        (work/"prusa-offline-xl-colour.marker").write_text("v1")
        run_prusa(Path(binary),work,timeout_seconds=300)
        gcode=(work/"output.gcode").read_bytes()
        proof=audit_prusa_multi_colour_gcode(
            gcode,xl_compound,printer_ini=xl_profile,tower=None,
            process_ini=xl_process)
        print("PASS: native XL5 independent painted modifier and cavity",
              proof,flush=True)

    # One independently painted XL5 ModelPart must retain the same native
    # signed modifier + negative body effect used by multi-object XL5.
    xl_solo=build_prusa_colour_candidate(
        {**rows[0][0],"modifier_volumes":[
            primitive("modifier",-41),primitive("negative",-29)]},
        rows[0][1],printer_ini=xl_profile,colour_tool_indices={1:1},
        bed_width=360,bed_depth=360,research_compound=True)
    solo_receipt=validate_prusa_offline_xl_colour_inputs(
        project=xl_solo,printer=xl_profile,filament=xl_filament,
        process=xl_process,tool=1)
    assert solo_receipt["offline_only"],solo_receipt
    with TemporaryDirectory(prefix="prusa-xl-single-painted-volume-pair-") as folder:
        work=Path(folder)
        for name,data in (("input.3mf",xl_solo),("printer.ini",xl_profile),
                          ("filament.ini",xl_filament),("process.ini",xl_process)):
            (work/name).write_bytes(data)
        (work/"prusa-offline-xl-colour.marker").write_text("v1")
        run_prusa(Path(binary),work,timeout_seconds=300)
        gcode=(work/"output.gcode").read_bytes()
        from slicer_worker.prusa_colour_compound import audit_prusa_painted_volume_effects
        volume_proof=audit_prusa_painted_volume_effects(gcode,xl_solo)
        from slicer_worker.prusa_colour_gcode_audit import audit_prusa_xl_colour_gcode
        paint_proof=audit_prusa_xl_colour_gcode(
            gcode,xl_solo,printer_ini=xl_profile,tool=1)
        print("PASS: single native XL5 painted modifier plus cavity",
              volume_proof,paint_proof,flush=True)

    # Test whether XL5 can compose a painted wall, native modifier/cavity
    # volumes AND a native per-Object variable-Z band in one project. This
    # is an exact-pinned native qualification, not merely an XML import.
    layered_pair=build_prusa_colour_candidate(
        {**rows[0][0],"variable_layer_profile":{"version":1,
             "bands":[{"from_mm":4,"to_mm":16,"layer_mm":.12}]},
         "modifier_volumes":[primitive("modifier",-41),
                             primitive("negative",-29)]},
        rows[0][1],printer_ini=xl_profile,colour_tool_indices={1:1},
        bed_width=360,bed_depth=360,research_compound=True)
    from slicer_worker.prusa_material_validation import validate_prusa_material_candidate
    validate_prusa_material_candidate(
        layered_pair,printer_ini=xl_profile,colour=True,
        independent_colour=True,compound_colour=True,painted_layers=True)
    with TemporaryDirectory(prefix="prusa-xl-painted-layer-and-volume-") as folder:
        work=Path(folder)
        for name,data in (("input.3mf",layered_pair),("printer.ini",xl_profile),
                          ("filament.ini",xl_filament),("process.ini",xl_process)):
            (work/name).write_bytes(data)
        (work/"prusa-offline-xl-colour.marker").write_text("v1")
        run_prusa(Path(binary),work,timeout_seconds=300)
        gcode=(work/"output.gcode").read_bytes()
        from slicer_worker.prusa_colour_compound import audit_prusa_painted_volume_effects
        compound_proof=audit_prusa_painted_volume_effects(gcode,layered_pair)
        layer_proof=audit_prusa_multi_colour_gcode(
            gcode,layered_pair,printer_ini=xl_profile,tower=None,
            process_ini=xl_process)
        print("PASS: native XL5 combined paint, modifier/cavity and layer schedule",
              compound_proof,layer_proof,flush=True)

    # A rotated vertical wall is still a native Prusa painted ModelPart.
    # The original XY-axis heuristic cannot classify its 30-degree face;
    # use the trusted triangle BVH and require real source-local T1 extrusion.
    rotated=build_prusa_colour_candidate(
        {**rows[0][0],"rotation_deg":30,
         "colour_paint":split(rows[0][0]["colour_paint"])},
        rows[0][1],printer_ini=xl_profile,colour_tool_indices={1:1},
        bed_width=360,bed_depth=360)
    from slicer_worker.prusa_offline_contract import validate_prusa_offline_xl_colour_inputs
    rotated_receipt=validate_prusa_offline_xl_colour_inputs(
        project=rotated,printer=xl_profile,filament=xl_filament,
        process=xl_process,tool=1)
    assert rotated_receipt["partial_planar_xy"],rotated_receipt
    with TemporaryDirectory(prefix="prusa-xl-rotated-vertical-colour-") as folder:
        work=Path(folder)
        for name,data in (("input.3mf",rotated),("printer.ini",xl_profile),
                          ("filament.ini",xl_filament),("process.ini",xl_process)):
            (work/name).write_bytes(data)
        (work/"prusa-offline-xl-colour.marker").write_text("v1")
        run_prusa(Path(binary),work,timeout_seconds=300)
        from slicer_worker.prusa_curved_surface import audit_prusa_curved_surface_gcode
        surface_proof=audit_prusa_curved_surface_gcode(
            (work/"output.gcode").read_bytes(),rotated,tool=1,allow_planar=True)
        print("PASS: XL5 rotated vertical full-wall 3-D facet colour",
              surface_proof,flush=True)

    # The same native signed arbitrary vertical brush should be exercised
    # against a shared-nozzle MMU with real wipe-tower purging. Keep MMU
    # admission blocked until this independent binary proof qualifies.
    # Genuine 2.9.7 MMU5/T1 output now proves rotated facets and
    # both independently audited moving-E wipe tower purges.
    rotated_mmu=build_prusa_colour_candidate(
        {**rows[0][0],"rotation_deg":30,
         "colour_paint":split(rows[0][0]["colour_paint"])},
        rows[0][1],printer_ini=printer,colour_tool_indices={1:1},
        bed_width=250,bed_depth=210)
    rotated_mmu=add_prusa_native_wipe_tower(
        rotated_mmu,x_mm=55,y_mm=150,rotation_deg=0,
        bed_width=250,bed_depth=210)
    with TemporaryDirectory(prefix="prusa-mmu-rotated-vertical-colour-") as folder:
        work=Path(folder)
        for name,data in (("input.3mf",rotated_mmu),("printer.ini",printer),
                          ("filament.ini",palette),("process.ini",process)):
            (work/name).write_bytes(data)
        (work/"prusa-offline-colour.marker").write_text("v1")
        _,gcode=run_prusa_mmu_with_numeric_recheck(
            run_prusa,Path(binary),work,timeout_seconds=300,
            max_bytes=64*1024*1024,
            retry_native_failure=True,
            output_audit=lambda candidate:audit_prusa_curved_surface_gcode(
                candidate,rotated_mmu,tool=1,tower=(55,150,0,250,210),
                allow_planar=True))
        proof=audit_prusa_curved_surface_gcode(
            gcode,rotated_mmu,tool=1,tower=(55,150,0,250,210),
            allow_planar=True)
        print("PASS: MMU5 rotated partial vertical facet and native purging",
              proof,flush=True)

    # A rotated partial face must retain its material ownership when placed
    # beside a differently painted model on the shared XL5 plate.
    xl_rotated_rows=[({**rows[0][0],"rotation_deg":30,
        "colour_paint":split(rows[0][0]["colour_paint"])},rows[0][1]),rows[1]]
    xl_rotated_plate=build_prusa_multi_colour_candidate(
        xl_rotated_rows,printer_ini=xl_profile,
        colour_tool_indices={1:4,2:2},bed_width=360,bed_depth=360)
    rotated_parts=inspect_prusa_multi_colour(
        xl_rotated_plate,printer_ini=xl_profile,tower=None)
    assert "planar_xy" in rotated_parts[0] and "painted" in rotated_parts[1]
    assert [part["tool"] for part in rotated_parts]==[4,2]
    with TemporaryDirectory(prefix="prusa-xl-multi-rotated-surface-") as folder:
        work=Path(folder)
        for name,data in (("input.3mf",xl_rotated_plate),
                          ("printer.ini",xl_profile),
                          ("filament.ini",xl_filament),("process.ini",xl_process)):
            (work/name).write_bytes(data)
        (work/"prusa-offline-xl-colour.marker").write_text("v1")
        run_prusa(Path(binary),work,timeout_seconds=300)
        two_paint_proof=audit_prusa_multi_colour_gcode(
            (work/"output.gcode").read_bytes(),xl_rotated_plate,
            printer_ini=xl_profile,tower=None)
        print("PASS: XL5 independent rotated split-surface colour with separate model",
              two_paint_proof,flush=True)

    with TemporaryDirectory(prefix="prusa-xl-multi-angled-") as folder:
        work=Path(folder)
        for name,data in (("input.3mf",xl_project),("printer.ini",xl_profile),
                          ("filament.ini",xl_filament),("process.ini",xl_process)):
            (work/name).write_bytes(data)
        (work/"prusa-offline-xl-colour.marker").write_text("v1")
        run_prusa(Path(binary),work,timeout_seconds=300)
        gcode=(work/"output.gcode").read_bytes()
        proof=audit_prusa_multi_colour_gcode(
            gcode,xl_project,printer_ini=xl_profile,tower=None)
        print("PASS: native XL5 multi-model angled colour",proof,flush=True)



if __name__=="__main__":
    main(*sys.argv[1:])
