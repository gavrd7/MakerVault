"""Real Prusa 2.9.7 MMU: verify concurrent semantic channels on one ModelPart.

The original combined 3MF, not the read-only per-channel audit projections,
is passed to native PrusaSlicer. Each semantic operation must survive in
actual positive-E G-code, independently, or the required CI smoke fails.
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
from core.slicer_prusa_process_settings import (
    qualify_prusa_seam_process,enable_prusa_painted_support)
from scripts.prusa_generate_support_overhang import cantilever,support_mask
from scripts.prusa_native_mmu_colour_support_research import paint_front
from slicer_worker.prusa_vendor_profiles import (
    flatten_prusa_vendor_preset,validate_flat_prusa_preset)
from slicer_worker.prusa_offline_contract import validate_prusa_offline_colour_inputs
from slicer_worker.prusa_colour_gcode_audit import audit_prusa_offline_colour_gcode
from slicer_worker.prusa_colour_support import audit_prusa_colour_support_gcode
from slicer_worker.prusa_colour_seam import audit_prusa_colour_seam_gcode
from slicer_worker.prusa_colour_fuzzy import audit_prusa_colour_fuzzy_gcode
from slicer_worker.prusa_gcode_audit import (
    run_prusa_mmu_with_numeric_recheck,audit_prusa_positive_e)
from slicer_worker.runner import run_prusa


def opposite_wall(source):
    faces=list(_triangles(source))
    low=[min(p[i] for face in faces for p in face) for i in range(3)]
    high=[max(p[i] for face in faces for p in face) for i in range(3)]
    pivot=((low[0]+high[0])/2,(low[1]+high[1])/2,low[2])
    local=[[tuple(p[i]-pivot[i] for i in range(3)) for p in face]
           for face in faces]
    patches=[{"face":index,"polygon":[list(p) for p in tri]}
             for index,tri in enumerate(local)
             if all(abs(p[1]-(high[1]-pivot[1]))<1e-5 for p in tri)]
    if len(patches)<2:
        raise AssertionError("Cannot identify complete opposite native wall.")
    return {"version":2,"signature":_fingerprint(local),
            "regions":[{"slot":0,"patches":patches}]}


def main(binary,vendor):
    blob=Path(vendor).read_bytes()
    digest=hashlib.sha256(blob).hexdigest()
    def preset(kind,name):
        return flatten_prusa_vendor_preset(
            blob,kind=kind,name=name,expected_sha256=digest)
    printer=preset("printer","Original Prusa i3 MK3S & MK3S+ MMU3")
    filament=validate_flat_prusa_preset(
        preset("filament","Generic PLA"),kind="filament")
    palette=compile_prusa_filament_palette(printer,[
        "".join(f"{key} = {value}\n" for key,value in sorted({
            **filament,"temperature":str(205+5*i),
            "first_layer_temperature":str(205+5*i)}.items())).encode()
        for i in range(5)])
    native_process=enable_prusa_painted_support(
        preset("print","0.20mm NORMAL"),enforcers_only=True)
    native_process=qualify_prusa_seam_process(native_process,"random")
    native_process=compile_prusa_purge_matrix(
        printer,native_process,
        [[0 if i==j else 80 for j in range(5)] for i in range(5)])
    source=cantilever()
    paint=paint_front(source)
    support=support_mask(source)
    back=opposite_wall(source)
    variants=(
        ("colour-support-seam",{"support_paint":support,"seam_paint":back}),
        ("colour-seam-fuzzy",{"seam_paint":back,"fuzzy_skin_paint":back}),
        ("colour-support-seam-fuzzy",{
            "support_paint":support,"seam_paint":back,"fuzzy_skin_paint":back}),
    )
    for name,extra in variants:
        item={"asset_id":name,"x_mm":0,"y_mm":0,"z_mm":0,
              "rotation_deg":0,"scale_percent":100,
              "colour_paint":paint,**extra}
        project=build_prusa_colour_candidate(
            item,source,printer_ini=printer,colour_tool_indices={1:1},
            bed_width=250,bed_depth=210,research_compound=True)
        project=add_prusa_native_wipe_tower(
            project,x_mm=55,y_mm=150,rotation_deg=0,
            bed_width=250,bed_depth=210)
        tower=[55,150,0,250,210]
        receipt=validate_prusa_offline_colour_inputs(
            project=project,printer=printer,filament=palette,
            process=native_process,tool=1,tower=tower)
        for channel in ("support","seam","fuzzy"):
            assert receipt["colour_"+channel]==(
                {"support":"support_paint","seam":"seam_paint",
                 "fuzzy":"fuzzy_skin_paint"}[channel] in extra),receipt
        with TemporaryDirectory(prefix="prusa-semantic-composition-") as folder:
            work=Path(folder)
            for filename,raw in (
                    ("input.3mf",project),("printer.ini",printer),
                    ("filament.ini",palette),("process.ini",native_process)):
                (work/filename).write_bytes(raw)
            (work/"prusa-offline-colour.marker").write_text("v1")
            _,data=run_prusa_mmu_with_numeric_recheck(
                run_prusa,Path(binary),work,timeout_seconds=300,
                max_bytes=64*1024*1024)
            assert audit_prusa_positive_e(data)["positive_e_moves"]>100
            colour=audit_prusa_offline_colour_gcode(
                data,project,printer_ini=printer,tool=1,tower=tuple(tower))
            receipts={"colour":colour}
            if "support_paint" in extra:
                receipts["support"]=audit_prusa_colour_support_gcode(data,project)
            if "seam_paint" in extra:
                receipts["seam"]=audit_prusa_colour_seam_gcode(data,project)
            if "fuzzy_skin_paint" in extra:
                receipts["fuzzy"]=audit_prusa_colour_fuzzy_gcode(data,project)
            print("PASS: native Prusa simultaneous semantic paint",name,
                  receipts,hashlib.sha256(data).hexdigest(),flush=True)


if __name__=="__main__":
    main(*sys.argv[1:])
