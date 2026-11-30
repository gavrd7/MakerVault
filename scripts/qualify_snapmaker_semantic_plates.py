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
    palette_size = max((len((obj.get("colour_paint") or {}).get("palette", [])) for obj in objects), default=0)
    options = ({"native_tool_indices": [0]*len(sources), "native_colour_tools": [{r["slot"]:r["slot"] for r in (obj.get("colour_paint") or {}).get("regions", [])}
                                                                                    for obj in objects]}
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
                project, printer=printer, process=process, filaments=[filament]*palette_size,
                colours=["#757575","#FFCC00","#00AACC","#EE44AA"][:palette_size])
            (work/"snapmaker-painted-project.marker").write_bytes(b"v1")
            for i in range(palette_size):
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
    from copy import deepcopy
    from core.slicer_plate_3mf import _triangles
    from core.slicer_variable_layers import audit_orca_variable_layers
    from core.slicer_prusa_spatial_layers import audit_prusa_multi_object_layer_ranges
    from core.slicer_snapmaker_semantic_audit import audit_snapmaker_semantic_output

    # Bed rotation makes the painted front/back patches oblique in machine coordinates.
    for mode in ("partial", "blocker", "partial-blocker", "opposed"):
        _, (obj, mesh) = make("seam", full_facet=True, preserve_native_placement=True,
                              return_source=True, seam_blocker=mode in ("blocker", "partial-blocker"))
        obj["rotation_deg"] = 31
        masks = obj["seam_paint"]["regions"]
        if mode in ("partial", "partial-blocker"):
            for patch in masks[0]["patches"]:
                points = patch["polygon"]
                centre = [sum(p[k] for p in points)/len(points) for k in range(3)]
                patch["polygon"] = [[centre[k]+.75*(p[k]-centre[k]) for k in range(3)]
                                    for p in points]
        if mode == "opposed":
            _, (opposite, _) = make("seam", full_facet=True, preserve_native_placement=True,
                                    return_source=True, seam_face="back", seam_blocker=True)
            masks.extend(opposite["seam_paint"]["regions"])
        source = (obj, mesh)
        output, _ = slice_plate(binary, presets, [source], colour=False)
        audit_snapmaker_seam(output, source, **bed)
        if mode in ("blocker", "partial-blocker"):
            enforced = deepcopy(obj)
            enforced["seam_paint"]["regions"][0]["slot"] = 0
            control, _ = slice_plate(binary, presets, [(enforced, mesh)], colour=False)
        else:
            control, _ = slice_plate(binary, presets, [source], colour=False, omit_seam=True)
        try:
            audit_snapmaker_seam(control, source, **bed)
        except MaterialGcodeAuditError as exc:
            if "did not follow the painted seam regions" not in str(exc):
                raise
        else:
            raise AssertionError("U1 negative control passed the rotated seam mask audit.")

    _, (bracket, mesh) = make("support-fuzzy", full_facet=True,
                               preserve_native_placement=True, return_source=True)
    seam = deepcopy(bracket["support_paint"])
    triangles = list(_triangles(mesh))
    seam["regions"][0]["patches"] = [
        {"face": index, "polygon": [list(point) for point in triangles[index]]} for index in (8, 9)]
    for omit in (None, "support_paint", "fuzzy_skin_paint"):
        obj = {key: value for key, value in bracket.items() if key != omit}
        source = ({**obj, "seam_paint": seam}, mesh)
        output, _ = slice_plate(binary, presets, [source], colour=False)
        audit_snapmaker_seam(output, source, **bed)
        if omit is None:
            audit_snapmaker_support_fuzzy(output, source, **bed)
        else:
            remaining = "support_paint" if omit == "fuzzy_skin_paint" else "fuzzy_skin_paint"
            audit_snapmaker_semantic_output(output, source, kind=remaining, **bed)

    for angle in (31, 90):
        source = ({**bracket, "rotation_deg":angle}, mesh)
        output, _ = slice_plate(binary, presets, [source], colour=False)
        audit_snapmaker_support_fuzzy(output, source, **bed)

    from scripts.build_snapmaker_u1_fixture import VARIABLE_LAYER_BANDS
    banded = {**bracket, "variable_layer_profile":{"version":1, "bands":VARIABLE_LAYER_BANDS}}
    output, _ = slice_plate(binary, presets, [(banded, mesh)], colour=False)
    audit_orca_variable_layers(output.decode(), VARIABLE_LAYER_BANDS)
    audit_snapmaker_support_fuzzy(output, (banded, mesh), **bed)

    _, (blocked, _) = make("support", support_blocker=True, full_facet=True,
                           preserve_native_placement=True, return_source=True)
    from slicer_worker.snapmaker_semantic_probe import native_support_spatial_evidence
    for swap in (False, True):
        masks = [{**bracket["support_paint"]["regions"][0], "slot":int(swap)},
                 {**blocked["support_paint"]["regions"][0], "slot":int(not swap)}]
        source = ({**blocked, "support_paint":{**blocked["support_paint"], "regions":masks}}, mesh)
        output, _ = slice_plate(binary, presets, [source], colour=False)
        audit_snapmaker_semantic_output(output, source, kind="support_paint", **bed)
        evidence = native_support_spatial_evidence(output)
        right, left = evidence["painted_right_support_e_moves"], evidence["plain_left_support_e_moves"]
        enforced, suppressed = (left, right) if swap else (right, left)
        if enforced < 40 or suppressed > enforced*.05:
            raise AssertionError("Swapped U1 support masks did not swap the generated support.")

    for colour in (False, True):
        _, sources = build_painted_region("layer_bands", semantic="seam", return_sources=True)
        obj, mesh = sources[0]
        if not colour:
            obj.pop("colour_paint")
            obj.pop("material_slot")
        output, _ = slice_plate(binary, presets, sources, colour=colour)
        audit_snapmaker_seam(output, sources[0], base_tool=0 if colour else None, **bed)
        audit_orca_variable_layers(output.decode(), obj["variable_layer_profile"]["bands"])
        for shape in ("box", "sphere", "cone", "cylinder", "disc", "torus", "pair"):
            _, sources = build_painted_region("negative", semantic="seam",
                shape="box" if shape == "pair" else shape, return_sources=True)
            item = sources[0][0]
            if not colour:
                item.pop("colour_paint")
                item.pop("material_slot")
            if shape == "pair":
                box = item["modifier_volumes"][0]
                box.update(width_mm=6, x_mm=item["x_mm"]-5)
                item["modifier_volumes"].append({**box, "shape":"cylinder",
                    "id":"12345678-0000-4000-a000-112233445566", "x_mm":item["x_mm"]+5})
            output, project = slice_plate(binary, presets, sources, colour=colour, volume=True)
            audit_snapmaker_seam(output, sources[0], base_tool=0 if colour else None, **bed)
            audit_modifier_positive_e(output, project, "snapmakerorca")

    _, sources = build_painted_region("layer_bands", return_sources=True)
    obj, mesh = sources[0]
    obj.pop("colour_paint")
    obj.pop("material_slot")
    neighbour = {k:v for k,v in obj.items() if k != "variable_layer_profile"}
    sources.append(({**neighbour, "instance_id":"ordinary-layers", "x_mm":35}, mesh))
    for assigned in (False, True):
        settings = deepcopy(presets)
        if assigned:
            settings["process"]["enable_prime_tower"] = "0"
        output, _ = slice_plate(binary, settings, sources, colour=False, assigned=assigned)
        audit_prusa_multi_object_layer_ranges(output, sources, base_layer_mm=.2, **bed)

    _, [(painted, mesh)] = build_painted_region("layer_bands", return_sources=True)
    plain = {key:value for key,value in painted.items()
             if key not in ("colour_paint", "variable_layer_profile")}
    sources = [(painted, mesh), ({**plain, "instance_id":"unpainted", "x_mm":35}, mesh)]
    independent_presets = deepcopy(presets)
    independent_presets["process"]["enable_prime_tower"] = "0"
    output, _ = slice_plate(binary, independent_presets, sources, colour=True)
    audit_prusa_multi_object_layer_ranges(output, sources, base_layer_mm=.2, **bed)
    from core.slicer_snapmaker_paint_audit import audit_snapmaker_painted_plate
    audit_snapmaker_painted_plate(output, sources, [{0, 1}, {0}], **bed)
    try:
        audit_snapmaker_painted_plate(output, sources, [{0, 1}, {0, 1}], **bed)
    except MaterialGcodeAuditError:
        pass
    else:
        raise AssertionError("The unpainted neighbour unexpectedly contained the second material.")

    # Exercise the same painted meshes with reversed native Object settings.
    from slicer_worker.probe import _verify_two_native_object_effects
    _, sources = build_painted_region("pair", return_sources=True)
    for reverse in (False, True):
        for index, (item, _) in enumerate(sources):
            high = bool(index) != reverse
            item["process_overrides"] = {"wall_loops":5 if high else 2,
                                         "sparse_infill_density":37 if high else 15}
        output, _ = slice_plate(binary, presets, sources, colour=True)
        audit_snapmaker_painted_plate(output, sources, [{0,1},{0,1}], **bed)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"painted-object-effects.gcode"
            path.write_bytes(output)
            _verify_two_native_object_effects(path, reverse=reverse)

    for colour in (False, True):
        _, sources = build_painted_region("modifier", return_sources=True)
        item = sources[0][0]
        if not colour:
            item.pop("colour_paint")
            item.pop("material_slot")
        volume = item["modifier_volumes"][0]
        volume.update(x_mm=item["x_mm"]+7, width_mm=12)
        regional_paths = []
        for wall_count in (1, 5):
            volume["settings"] = {"wall_loops":wall_count}
            output, project = slice_plate(binary, presets, sources, colour=colour, volume=True)
            evidence = audit_modifier_positive_e(output, project, "snapmakerorca")
            regional_paths.append(evidence["modifier_region_paths"][0])
        if regional_paths[1] < regional_paths[0]*1.3:
            raise AssertionError("Requested extra walls did not change deposition inside the modifier.")

    for mode in ("seam", "support-fuzzy"):
        _, sources = build_painted_region("negative", colours=4, semantic=mode, return_sources=True)
        obj, mesh = sources[0]
        if mode == "seam":
            # Leave the back seam on the base material. Paint bottom, top and front.
            triangles = list(_triangles(mesh))
            low = [min(p[k] for tri in triangles for p in tri) for k in range(3)]
            high = [max(p[k] for tri in triangles for p in tri) for k in range(3)]
            origin = [(low[0]+high[0])/2, (low[1]+high[1])/2, low[2]]
            for region, indices in zip(obj["colour_paint"]["regions"], ((0,1), (2,3), (4,5))):
                region["patches"] = [
                    {"face":i, "polygon":[[v[k]-origin[k] for k in range(3)] for v in triangles[i]]}
                    for i in indices]
        output, project = slice_plate(binary, presets, sources, colour=True, volume=True)
        audit_modifier_positive_e(output, project, "snapmakerorca")
        audit_snapmaker_painted_plate(output, sources, [{0, 1, 2, 3}], **bed)
        if mode == "seam":
            audit_snapmaker_seam(output, sources[0], base_tool=0, **bed)
        else:
            audit_snapmaker_support_fuzzy(output, sources[0], **bed)

    from slicer_worker.snapmaker_tower_probe import tower_extrusion_bounds
    _, sources = build_painted_region("negative", semantic="seam", return_sources=True)
    centres = []
    for x, y in ((15, 15), (45, 25)):
        shifted = deepcopy(presets)
        shifted["process"].update(wipe_tower_x=[str(x)], wipe_tower_y=[str(y)])
        output, project = slice_plate(binary, shifted, sources, colour=True, volume=True)
        audit_snapmaker_seam(output, sources[0], base_tool=0, **bed)
        audit_modifier_positive_e(output, project, "snapmakerorca")
        centres.append(tower_extrusion_bounds(output)["centroid_mm"])
    if any(abs(b-a-delta) > 2 for a, b, delta in zip(*centres, (30, 10))):
        raise AssertionError("Painted U1 job did not preserve prime tower positioning.")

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
    # Two painted objects, each with a distinct native non-printing cavity.
    # The exact worker also checks every material/region before this native
    # slice; never accept a successful CLI exit alone as feature parity.
    _, paired = build_painted_region("pair",return_sources=True)
    for i, (item, _mesh) in enumerate(paired):
        item["modifier_volumes"] = [{
            "id":f"40452d61-45ac-42c8-b5ce-93422f903ac{i}",
            "kind":"negative", "shape":"box", "coordinate_space":"world",
            "x_mm":item["x_mm"],"y_mm":item["y_mm"],"z_mm":10,
            "width_mm":6,"depth_mm":6,"height_mm":8,
            "rotation_xyz_deg":[0,0,0],"scale_xyz_percent":[100,100,100],
            "settings":{},
        }]
    output, project = slice_plate(binary, presets, paired, colour=True, volume=True)
    audit_modifier_positive_e(output,project,"snapmakerorca")
    audit_snapmaker_painted_plate(output,paired,[{0,1},{0,1}],**bed)
    # An independent world-space cutter crossing two sources must have its
    # effect retained in both native component parents, not only its owner.
    shared = paired[0][0]["modifier_volumes"][0]
    shared.update(x_mm=0,width_mm=96,depth_mm=6,height_mm=8)
    paired[1][0]["modifier_volumes"] = []
    output, project = slice_plate(binary, presets, paired, colour=True, volume=True)
    audit_modifier_positive_e(output,project,"snapmakerorca")
    audit_snapmaker_painted_plate(output,paired,[{0,1},{0,1}],**bed)

    # Per-object native support is independent of the plate-wide support
    # painter: identical ledge geometry, reverse the enabled object, and
    # demand localized real support extrusion rather than a JSON switch.
    from core.slicer_prusa_spatial_layers import _bounds
    import re
    def support_moves_in_region(raw, source):
        xmin,xmax,ymin,ymax,*_ = _bounds(source,220,220)
        x=y=None
        e=0.
        relative=False
        role=""
        count=0
        words=re.compile(r"(?:^|\\s)([XYE])\\s*([-+]?(?:\\d+(?:\\.\\d*)?|\\.\\d+))",re.I)
        for line in raw.decode("utf-8").splitlines():
            code,_,comment=line.partition(";")
            comment=comment.strip().lower()
            if comment.startswith(("feature:","type:")):
                role=comment.partition(":")[2]
            instruction=code.strip().upper()
            if instruction=="M83":
                relative=True
            elif instruction=="M82":
                relative=False
            elif instruction.startswith("G92"):
                values={k:float(v) for k,v in words.findall(instruction)}
                e=values.get("E",e)
            elif instruction.startswith(("G0 ","G1 ","G00 ","G01 ")):
                values={k:float(v) for k,v in words.findall(instruction)}
                x=values.get("X",x)
                y=values.get("Y",y)
                if "E" in values:
                    delta=values["E"] if relative else values["E"]-e
                    e=e+values["E"] if relative else values["E"]
                    if (instruction.startswith(("G1 ","G01 ")) and "support" in role
                            and delta>1e-6 and x is not None
                            and y is not None and xmin<=x<=xmax and ymin<=y<=ymax):
                        count+=1
        return count
    for reversed_support in (False,True):
        source_models=[]
        for index,x in enumerate((-40,40)):
            _,(item,mesh)=make("support",full_facet=True,
                                preserve_native_placement=True,return_source=True)
            item.pop("support_paint",None)
            item.update(x_mm=x,instance_id=f"support-{index}",
                        process_overrides={"enable_support":"1" if bool(index)==reversed_support else "0"})
            source_models.append((item,mesh))
        support_presets=deepcopy(presets)
        support_presets["process"].update(enable_support="1",support_type="normal(auto)")
        output,_=slice_plate(binary,support_presets,source_models,colour=False)
        hits=[support_moves_in_region(output,source) for source in source_models]
        enabled=hits[int(reversed_support)]
        disabled=hits[int(not reversed_support)]
        if enabled<20 or disabled>max(3,enabled*.03):
            raise AssertionError(f"Native U1 object support toggles did not isolate support paths: {hits}")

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
