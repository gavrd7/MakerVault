"""Exercise U1 semantic plates and open/rotated cuts using the production exporters and runner."""
import argparse
import json
import tempfile
from pathlib import Path

from core.slicer_material_gcode_audit import MaterialGcodeAuditError
from core.slicer_modifier_3mf import export_modifier_3mf_fixture
from core.slicer_plate_3mf import build_plate_3mf
from core.slicer_snapmaker_semantic_process import apply_semantic_modes
from core.slicer_snapmaker_combined_audit import audit_snapmaker_support_fuzzy
from core.slicer_snapmaker_painted_project import add_snapmaker_painted_components
from core.slicer_snapmaker_seam_audit import audit_snapmaker_seam
from scripts.build_snapmaker_paint_fixture import build, build_painted_region
from scripts.probe_snapmaker_native import native_profiles
from scripts.build_snapmaker_semantic_fixture import make
from slicer_worker.modifier_gcode_audit import audit_modifier_positive_e
from slicer_worker.orca_runner import run_orca


def slice_plate(binary, presets, sources, *, colour, volume=False, assigned=False, omit_seam=False):
    objects = [item for item, _ in sources]
    printer, process, filament = [json.dumps(presets[key]).encode() for key in ("printer", "process", "filament")]
    mapped = json.loads(process)
    modes = {key for obj in objects for key in ("support_paint","seam_paint","fuzzy_skin_paint")
             if (obj.get(key) or {}).get("regions")}
    apply_semantic_modes(mapped, objects, modes)
    mapped["nozzle_diameter"] = presets["printer"]["nozzle_diameter"]
    process = json.dumps(mapped).encode()
    options = ({"native_tool_indices": [0]*len(sources), "native_colour_tools": [{1:1}]*len(sources)}
               if colour else {"preserve_native_object_placement": True})
    if volume and not colour:
        options = {}
    if assigned:
        options = {"native_tool_indices": list(range(len(sources)))}
    if omit_seam:
        sources = [({k: v for k, v in obj.items() if k != "seam_paint"}, mesh) for obj, mesh in sources]
    exporter = export_modifier_3mf_fixture if volume else build_plate_3mf
    project = exporter(sources, bed_width=220, bed_depth=220, **options)
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        if colour:
            project = add_snapmaker_painted_components(
                project, printer=printer, process=process, filaments=[filament]*2, colours=["#757575","#FFCC00"])
            (work/"snapmaker-painted-project.marker").write_bytes(b"v1")
            for i in range(2):
                (work/f"filament-{i}.json").write_bytes(filament)
        else:
            (work/"snapmaker-runtime.marker").write_bytes(b"v1")
            if volume:
                (work/"native-modifier-project.marker").write_bytes(b"v1")
        if assigned:
            for i in range(len(sources)):
                (work/f"filament-{i}.json").write_bytes(filament)
        for name, data in (("input.3mf",project),("printer.json",printer),("process.json",process),("filament.json",filament)):
            (work/name).write_bytes(data)
        output = Path(run_orca(binary, work, timeout_seconds=180)["gcode_path"]).read_bytes()
    return output, project


def qualify(binary, presets):
    bed = {"bed_width":220, "bed_depth":220}
    for colour, assigned in ((False,False), (False,True), (True,False)):
        for swap in (False, True):
            sources = []
            for i, mode in enumerate(("support-fuzzy","seam")):
                _, (item, mesh) = build(2, semantic=mode, return_source=True)
                if not colour:
                    item.pop("colour_paint")
                    item.pop("material_slot")
                item.update(instance_id=f"semantic-{i}", x_mm=35 if bool(i) != swap else -35)
                sources.append((item, mesh))
            raw, _ = slice_plate(binary, presets, sources, colour=colour, assigned=assigned)
            bracket = audit_snapmaker_support_fuzzy(raw, sources[0], **bed)
            cube = audit_snapmaker_seam(raw, sources[1], **bed, base_tool=1 if assigned else 0 if colour else None)
            print(json.dumps({"colour":colour,"assigned":assigned,"swap":swap,**bracket,**cube}), flush=True)
    # Two brackets receive independent support and texture masks. Two cubes
    # on the same plate request opposite seam faces.
    sources = []
    for index, (mode, side, x, y) in enumerate((
        ("support-fuzzy","front",-40,-35), ("support-fuzzy","front",40,-35),
        ("seam","front",-40,35), ("seam","back",40,35),
    )):
        _, (item, mesh) = make(mode, full_facet=True, preserve_native_placement=True,
                               seam_face=side, return_source=True)
        sources.append(({**item, "instance_id":f"independent-{index}", "x_mm":x, "y_mm":y}, mesh))
    output, _ = slice_plate(binary, presets, sources, colour=False)
    for source in sources[:2]:
        print(json.dumps(audit_snapmaker_support_fuzzy(output, source, **bed)), flush=True)
    for source in sources[2:]:
        print(json.dumps(audit_snapmaker_seam(output, source, **bed)), flush=True)
    # Removing only the second bracket's annotations must make its spatial
    # audit fail, even though its neighbour still has active paint channels.
    item, mesh = sources[1]
    plain = {key:value for key,value in item.items() if key not in ("support_paint","fuzzy_skin_paint")}
    control, _ = slice_plate(binary, presets, [sources[0], (plain, mesh), *sources[2:]], colour=False)
    audit_snapmaker_support_fuzzy(control, sources[0], **bed)
    try:
        audit_snapmaker_support_fuzzy(control, sources[1], **bed)
    except MaterialGcodeAuditError as exc:
        if "did not retain BOTH" not in str(exc):
            raise
    else:
        raise AssertionError("Painted neighbour satisfied the unpainted bracket's spatial audit.")
    for shift, angles in ((9,[0,0,0]), (0,[12,18,32]), (9,[12,18,32])):
        _, sources = build_painted_region("negative", semantic="seam", return_sources=True)
        item, mesh = sources[0]
        box = item["modifier_volumes"][0]
        box.update(x_mm=item["x_mm"] + shift, rotation_xyz_deg=angles)
        for colour in (True, False):
            if not colour:
                item.pop("colour_paint")
                item.pop("material_slot")
            raw, project = slice_plate(binary, presets, sources, colour=colour, volume=True)
            seam = audit_snapmaker_seam(raw, sources[0], **bed, base_tool=0 if colour else None)
            cut = audit_modifier_positive_e(raw, project, "snapmakerorca")
            print(json.dumps({"colour":colour,"cutter_offset":shift,"angles":angles,**cut,**seam}), flush=True)
            if shift == 9 and any(angles):
                control, _ = slice_plate(binary, presets, sources, colour=colour, volume=True, omit_seam=True)
                try:
                    audit_snapmaker_seam(control, sources[0], **bed, base_tool=0 if colour else None)
                except MaterialGcodeAuditError as exc:
                    if "did not move external-wall starts" not in str(exc):
                        raise
                else:
                    raise AssertionError("The unpainted open-cavity control satisfied the seam audit.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("apprun", type=Path)
    qualify(parser.parse_args().apprun.resolve(), native_profiles())
