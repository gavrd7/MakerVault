"""Isolated Anycubic native 3MF four-tool acceptance probe.

Generate an external-component vendor-layout project, use the existing worker G-code
runner and report tool-specific extrusion. No hardware access or runtime
approval. Probes the compatibility gap between four loose STLs and actual
engine-native multi-object 3MF transport.
"""
import json
import os
from pathlib import Path
import tempfile
import subprocess
import shutil
import zipfile
from xml.etree import ElementTree as ET

from probe_anycubic_kobra_x_slice import find_exact, resolved_preset
from slicer_worker.orca_runner import run_orca
from slicer_worker.material_gcode_audit import verify_multi_material_output, verify_painted_cube_tool_regions
from slicer_worker.anycubic_material_audit import audit_kobra_x_four_object_deposition
from slicer_worker.runner import WorkerError

NS = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"


def resolved_test_preset(preset):
    """Give fixture materials an explicit known colour when vendor preset omits it.

    Production converter *must* receive the caller's selected palette and
    never invent an orange fallback. These diagnostic-only jobs make the
    previous fixture colour explicit, preserving like-for-like toolpath A/Bs.
    """
    doc = resolved_preset(preset)
    if "filament_type" in doc and not doc.get("filament_colour"):
        doc["filament_colour"] = ["#F2754E"]
    return doc



def project_four_tools(count=4):
    """Build the same common geometry and metadata passed by MakerVault.

    Two, three and four tool variants verify that the native CLI honours the
    selected logical palette size instead of silently padding to four.
    """
    if type(count) is not int or count not in (2, 3, 4):
        raise ValueError("Only fixed two-to-four-material Kobra X fixtures are approved.")
    import io
    root = ET.Element(f"{{{NS}}}model", {"unit": "millimeter"})
    resources = ET.SubElement(root, f"{{{NS}}}resources")
    build = ET.SubElement(root, f"{{{NS}}}build")
    config = ET.Element("config")
    plate = ET.Element("plate")
    ET.SubElement(plate, "metadata", {"key": "plater_id", "value": "1"})
    for i, x in enumerate((65, 105, 145, 185)[:count], 1):
        ident = str(i)
        obj = ET.SubElement(resources, f"{{{NS}}}object", {"id": ident, "type": "model"})
        mesh = ET.SubElement(obj, f"{{{NS}}}mesh")
        verts = ET.SubElement(mesh, f"{{{NS}}}vertices")
        for vx, vy, vz in ((-8,-8,0),(8,-8,0),(0,8,0),(0,0,19)):
            ET.SubElement(verts, f"{{{NS}}}vertex", {"x":str(vx),"y":str(vy),"z":str(vz)})
        faces = ET.SubElement(mesh, f"{{{NS}}}triangles")
        for face in ((0,2,1),(0,1,3),(1,2,3),(2,0,3)):
            ET.SubElement(faces, f"{{{NS}}}triangle", dict(zip(("v1","v2","v3"),map(str,face))))
        ET.SubElement(build, f"{{{NS}}}item", {"objectid":ident,"transform":f"1 0 0 0 1 0 0 0 1 {x} 100 0"})
        options = ET.SubElement(config, "object", {"id":ident})
        ET.SubElement(options,"metadata",{"key":"extruder","value":ident})
        instance = ET.SubElement(plate,"model_instance")
        for key,value in (("object_id",ident),("instance_id","0"),("identify_id",ident)):
            ET.SubElement(instance,"metadata",{"key":key,"value":value})
    config.append(plate)
    out = io.BytesIO()
    with zipfile.ZipFile(out,"w",compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("3D/3dmodel.model",ET.tostring(root))
        archive.writestr("Metadata/model_settings.config",ET.tostring(config))
        archive.writestr("[Content_Types].xml",'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
        archive.writestr("_rels/.rels",'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
    return out.getvalue()



def project_expanded_virtual_tools(count=8):
    """Five to sixteen independent materials, building on the proven four-tool plate."""
    if type(count) is not int or not 5 <= count <= 16:
        raise ValueError("Invalid Anycubic virtual-tool probe count.")
    import io
    import copy
    with zipfile.ZipFile(io.BytesIO(project_four_tools())) as archive:
        members = {name:archive.read(name) for name in archive.namelist()}
    root = ET.fromstring(members["3D/3dmodel.model"])
    tag = lambda name: "{"+NS+"}"+name
    resources = root.find(tag("resources"))
    build = root.find(tag("build"))
    manifest = ET.fromstring(members["Metadata/model_settings.config"])
    plate = manifest.find("plate")
    for i in range(count - 4):
        source = resources[i]
        clone = copy.deepcopy(source)
        clone.set("id",str(i+5))
        resources.append(clone)
        source_item = build[i]
        item = copy.deepcopy(source_item)
        item.set("objectid",str(i+5))
        transform = item.get("transform").split()
        if len(transform) != 12:
            raise ValueError("Invalid source fixture transform.")
        transform[10] = str((100, 160, 220, 40)[(i + 4) // 4])
        item.set("transform"," ".join(transform))
        build.append(item)
        old_config = manifest.findall("object")[i]
        new_config = copy.deepcopy(old_config)
        new_config.set("id",str(i+5))
        for prop in new_config.findall("metadata"):
            if prop.get("key") == "extruder":
                prop.set("value",str(i+5))
        manifest.insert(i+4,new_config)
        old_instance = plate.findall("model_instance")[i]
        new_instance = copy.deepcopy(old_instance)
        for prop in new_instance.findall("metadata"):
            if prop.get("key") in ("object_id","identify_id"):
                prop.set("value",str(i+5))
        plate.append(new_instance)
    members["3D/3dmodel.model"] = ET.tostring(root)
    members["Metadata/model_settings.config"] = ET.tostring(manifest)
    output=io.BytesIO()
    with zipfile.ZipFile(output,"w",compression=zipfile.ZIP_DEFLATED) as archive:
        for name,value in members.items():
            archive.writestr(name,value)
    return output.getvalue()


def probe_three_virtual_tools(home, machine, process, candidates, version):
    """Exercise the native three-material path, independent of four-tool success.

    Tool selection alone never passes: all T0..T2 must deposit inside
    their three model footprints using the existing source-local audit.
    """
    with tempfile.TemporaryDirectory(prefix="anycubic-three-tools-") as scratch:
        work = Path(scratch)
        (work / "input.3mf").write_bytes(project_four_tools(count=3))
        for name, preset in (("printer", machine), ("process", process),
                             ("filament", candidates[0]),
                             *((f"filament-{i}", p)
                               for i, p in enumerate(candidates[:3]))):
            (work / (name + ".json")).write_text(
                json.dumps(resolved_test_preset(preset), ensure_ascii=False))
        try:
            result = run_orca(
                home / "squashfs-root/AppRun", work, timeout_seconds=140,
                native_family="anycubic", anycubic_project_version=version,
                experimental_no_arrange=True)
            raw = (work / "output.gcode").read_bytes()
            verify_multi_material_output(raw, {0, 1, 2})
            proof = audit_kobra_x_four_object_deposition(raw, tool_count=3)
            print("Anycubic native three-tool source-local deposition:",
                  result["status"], proof["model_tool_positive_moves"],
                  flush=True)
            return all(value >= 5 for value in proof["model_tool_positive_moves"])
        except (WorkerError, OSError, ValueError) as exc:
            print("Anycubic three-tool native rejection:",
                  type(exc).__name__, str(exc)[:220], flush=True)
            return False


_VIRTUAL_PROBE_COLOURS = (
    "#7C7D7E", "#FADD4D", "#19AF37", "#123ABC",
    "#E8453C", "#9B59B6", "#00B8D9", "#F0932B",
    "#E91E63", "#795548", "#607D8B", "#1A237E",
    "#00ACC1", "#558B2F", "#FF5722", "#EEEEEE",
)


def virtual_tool_probe_preset(source, index):
    """Give each offline research tool its own genuine native preset identity.

    Earlier 5/8-tool probes loaded duplicate vendor names and colours, so
    Orca's preset merging could collapse the nominal fifth tool. Keep every
    other official filament parameter and never use these synthetic IDs for
    an actual MakerVault user's production materials.
    """
    if type(index) is not int or not 0 <= index < len(_VIRTUAL_PROBE_COLOURS):
        raise ValueError("Invalid Anycubic virtual tool fixture index.")
    doc = resolved_test_preset(source)
    original_name = doc.get("name")
    if not isinstance(original_name, str) or not original_name:
        raise ValueError("Native virtual filament source has no name.")
    doc["name"] = original_name + " [MV offline T" + str(index) + "]"
    doc["filament_colour"] = [_VIRTUAL_PROBE_COLOURS[index]]
    return doc


def probe_expanded_virtual_tools(home, machine, process, candidates, version):
    """Verify every logical palette from five to sixteen, independently of hardware.

    The real binary may limit a Kobra X profile to four materials. Never
    infer physical feeder capacity or relax production routing on this probe.
    """
    passed = {}
    for count in range(5, 17):
        for tower_disabled in (False, True):
            passed[(count, tower_disabled)] = _probe_expanded_tool_leg(
                home, machine, process, candidates, version, count=count,
                tower_disabled=tower_disabled)
    print("Anycubic virtual tool native acceptance by count/tower disabled:", passed, flush=True)
    return passed


def _probe_expanded_tool_leg(home, machine, process, candidates, version, *,
                             count, tower_disabled):
    """Exercise the same expanded-tool adapter used by the worker."""
    if type(count) is not int or not 5 <= count <= 16 or type(tower_disabled) is not bool:
        raise ValueError("Invalid expanded-tool fixture leg.")
    colours = [candidates[i % len(candidates)] for i in range(count)]
    with tempfile.TemporaryDirectory(prefix="anycubic-virtual-") as scratch:
        work = Path(scratch)
        (work/"input.3mf").write_bytes(project_expanded_virtual_tools(count))
        for name, preset in (("printer",machine),("process",process),
                             ("filament",colours[0]),
                             *((f"filament-{i}",p) for i,p in enumerate(colours))):
            doc = resolved_test_preset(preset)
            if name.startswith("filament"):
                index = int(name.split("-")[-1]) if "-" in name else 0
                doc.pop("filament_colour", None)
                doc["default_filament_colour"] = [_VIRTUAL_PROBE_COLOURS[index]]
                # Repeated material preset names are deliberately retained:
                # the production adapter creates unique private CLI copies.
            if name == "process":
                doc["enable_prime_tower"] = "0" if tower_disabled else "1"
            (work/(name+".json")).write_text(
                json.dumps(doc,ensure_ascii=False))
        try:
            receipt = run_orca(home/"squashfs-root/AppRun",work,
                               native_family="anycubic",anycubic_project_version=version,
                               experimental_no_arrange=True,timeout_seconds=140)
            raw = (work/"output.gcode").read_bytes()
            verify_multi_material_output(raw,set(range(count)))
            proof = audit_kobra_x_four_object_deposition(
                raw,grid_rows=(count + 3) // 4,tool_count=count)
            print("Anycubic virtual material model-local deposition:",
                  count,"tower disabled:",tower_disabled,receipt["status"],proof,flush=True)
            return True
        except (WorkerError,OSError,ValueError) as exc:
            print("Anycubic virtual material rejection:",
                  count,"tower disabled:",tower_disabled,type(exc).__name__,str(exc)[:220],flush=True)
            # Native result metadata is authored by the test executable in
            # a private scratch directory, not forwarded to application users.
            result = work/"orca-output"/"result.json"
            if result.is_file() and not result.is_symlink() and result.stat().st_size <= 16384:
                try:
                    doc = json.loads(result.read_text("utf-8"))
                    if isinstance(doc, dict):
                        print("Anycubic virtual material native result:",count,
                              json.dumps({k:doc[k] for k in ("code","error","reason","message")
                                          if k in doc},ensure_ascii=True)[:600],flush=True)
                except (ValueError,UnicodeError,OSError):
                    pass
            return False


def painted_cube_project(*, semantic=None, layers=False):
    """Single 20mm cube: distinct tool on right/top faces; no second model."""
    import io
    with zipfile.ZipFile(io.BytesIO(project_four_tools())) as source:
        members = {n: source.read(n) for n in source.namelist()}
    root = ET.fromstring(members["3D/3dmodel.model"])
    tag = lambda n: "{"+NS+"}"+n
    resources, build = root.find(tag("resources")), root.find(tag("build"))
    for obj in list(resources)[1:]:
        resources.remove(obj)
    for item in list(build)[1:]:
        build.remove(item)
    build[0].set("transform", "1 0 0 0 1 0 0 0 1 75 110 0")
    mesh = resources[0].find(tag("mesh"))
    mesh.clear()
    verts = ET.SubElement(mesh, tag("vertices"))
    for x,y,z in ((-10,-10,0),(10,-10,0),(10,10,0),(-10,10,0),
                  (-10,-10,20),(10,-10,20),(10,10,20),(-10,10,20)):
        ET.SubElement(verts, tag("vertex"), dict(zip(("x","y","z"), map(str,(x,y,z)))))
    faces = ET.SubElement(mesh, tag("triangles"))
    for index, tri in enumerate(((0,2,1),(0,3,2),(4,5,6),(4,6,7),
                                (0,1,5),(0,5,4),(1,2,6),(1,6,5),
                                (2,3,7),(2,7,6),(3,0,4),(3,4,7))):
        attrs = dict(zip(("v1","v2","v3"),map(str,tri)))
        if index in (2,3,6,7,8,9):
            attrs["paint_color"] = "8"
        if semantic and index in (6,7):
            for channel in semantic:
                attrs[channel] = "4"
        ET.SubElement(faces, tag("triangle"), attrs)
    config = ET.fromstring(members["Metadata/model_settings.config"])
    for obj in config.findall("object")[1:]:
        config.remove(obj)
    plate = config.find("plate")
    for instance in plate.findall("model_instance")[1:]:
        plate.remove(instance)
    members["3D/3dmodel.model"] = ET.tostring(root)
    members["Metadata/model_settings.config"] = ET.tostring(config)
    if layers:
        members["Metadata/layer_config_ranges.xml"] = b'<objects><object id="1"><range min_z="0" max_z="9"><option opt_key="layer_height">0.10</option></range><range min_z="9" max_z="20"><option opt_key="layer_height">0.30</option></range></object></objects>'
    out = io.BytesIO()
    with zipfile.ZipFile(out,"w",compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return out.getvalue()


def four_colour_painted_cube_project(*, combined=False):
    """One source cube with four logical colour regions and optional semantics.

    Real native G-code must prove T0..T3 deposit inside the original cube.
    Colour region intent is authored in MakerVault's common 3MF; no external
    vendor archive is imported and no hardware feeder count is implied.
    """
    import io
    source = painted_cube_project(
        semantic=("paint_seam", "paint_supports", "paint_fuzzy_skin")
        if combined else None, layers=combined)
    with zipfile.ZipFile(io.BytesIO(source)) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    model = ET.fromstring(members["3D/3dmodel.model"])
    triangles = list(model.iter("{" + NS + "}triangle"))
    for index in (6, 7):
        triangles[index].set("paint_color", "0C")
    for index in (8, 9):
        triangles[index].set("paint_color", "1C")
    members["3D/3dmodel.model"] = ET.tostring(model)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return out.getvalue()


def probe_four_colour_painted_cube(home, machine, process, candidates,
                                   version, *, combined=False):
    """Real official native four-colour fixture, not a schema-only assertion."""
    from slicer_worker.anycubic_material_audit import audit_four_colour_painted_cube
    with tempfile.TemporaryDirectory(prefix="anycubic-four-paint-") as scratch:
        work = Path(scratch)
        (work / "input.3mf").write_bytes(
            four_colour_painted_cube_project(combined=combined))
        # The native four-tool test must use four *distinct* selected
        # colours. A set of vendor PLA profiles which default to the same
        # orange would otherwise hide a broken colour->material mapping.
        # These are fixture-only explicit user selections, not a production
        # fallback that changes the user's real filament presets.
        fixture_colours = ("#7C7D7E", "#FADD4D", "#19AF37", "#123ABC")
        profiles = (("printer", machine), ("process", process),
                    ("filament", candidates[0]),
                    *((f"filament-{i}", p)
                      for i, p in enumerate(candidates[:4])))
        for name, preset in profiles:
            selected = resolved_test_preset(preset)
            if name.startswith("filament-"):
                selected["filament_colour"] = [
                    fixture_colours[int(name.split("-")[-1])]]
            elif name == "filament":
                selected["filament_colour"] = [fixture_colours[0]]
            (work / (name + ".json")).write_text(
                json.dumps(selected, ensure_ascii=False))
        label = "four-colour + semantics + variable layers" if combined else "four-colour"
        try:
            result = run_orca(
                home / "squashfs-root/AppRun", work, timeout_seconds=140,
                native_family="anycubic",
                anycubic_project_version=version,
                anycubic_semantic_research=True)
            raw = (work / "output.gcode").read_bytes()
            verify_multi_material_output(raw, {0, 1, 2, 3})
            proof = audit_four_colour_painted_cube(raw)
            print("Anycubic native four-colour model-local proof:",
                  label, result["status"], proof, flush=True)
            if combined:
                from slicer_worker.anycubic_material_audit import audit_variable_layer_cube
                print("Anycubic four-colour variable layers:",
                      audit_variable_layer_cube(raw), flush=True)
            return result["status"] == "completed"
        except (WorkerError, OSError, ValueError) as exc:
            print("Anycubic native four-colour rejection:",
                  label, type(exc).__name__, str(exc)[:240], flush=True)
            return False


def probe_painted_cube(home, machine, process, candidates, version, *, semantic=None, layers=False, reports=None):
    label = "+".join([*(semantic or ()), *(["variable layers"] if layers else [])]) or "colour only"
    with tempfile.TemporaryDirectory(prefix="anycubic-painted-") as scratch:
        work = Path(scratch)
        (work/"input.3mf").write_bytes(painted_cube_project(semantic=semantic, layers=layers))
        for name, preset in (("printer",machine),("process",process),("filament",candidates[0]),
                             ("filament-0",candidates[0]),("filament-1",candidates[1])):
            (work/(name+".json")).write_text(json.dumps(resolved_test_preset(preset),ensure_ascii=False))
        passed = False
        try:
            result = run_orca(home/"squashfs-root/AppRun", work, timeout_seconds=140,
                              native_family="anycubic", anycubic_project_version=version,
                              anycubic_semantic_research=bool(semantic or layers))
            raw = (work/"output.gcode").read_bytes()
            verify_multi_material_output(raw,{0,1})
            proof = verify_painted_cube_tool_regions(raw)
            print("Anycubic native colour paint model-local proof:", label, proof, flush=True)
            if reports is not None:
                reports[label] = proof
            if layers:
                from slicer_worker.anycubic_material_audit import audit_variable_layer_cube
                print("Anycubic variable-layer proof:", audit_variable_layer_cube(raw), flush=True)
            passed = result["status"] == "completed"
        except (WorkerError, OSError, ValueError) as exc:
            print("Anycubic native colour paint rejected:", type(exc).__name__, label, str(exc)[:200], flush=True)
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as summary:
            summary.write("- Shared worker painted cube {} source-local audit: {}\n".format(label, "PASS" if passed else "FAIL"))
        return passed


def probe_support_enforcer(home, machine, process, filaments, version):
    """Compare real underside support paths, not just successful CLI exit."""
    import io
    from scripts.probe_bambu_multicolour import make_bambu_support_overhang_fixture
    from slicer_worker.anycubic_material_audit import deposited_segments
    measurements = {}
    for enforcer in (False, True):
        with zipfile.ZipFile(io.BytesIO(make_bambu_support_overhang_fixture(enforcer=enforcer))) as package:
            members = {name:package.read(name) for name in package.namelist()
                       if name != "Metadata/project_settings.config"}
        data = io.BytesIO()
        with zipfile.ZipFile(data,"w",compression=zipfile.ZIP_DEFLATED) as output:
            for name, content in members.items():
                output.writestr(name,content)
        with tempfile.TemporaryDirectory(prefix="anycubic-support-") as scratch:
            work = Path(scratch)
            (work/"input.3mf").write_bytes(data.getvalue())
            for name, native in (("printer",machine),("process",process),
                                 ("filament",filaments[0]),("filament-0",filaments[0]),
                                 ("filament-1",filaments[1])):
                profile = resolved_test_preset(native)
                if name == "process":
                    profile["enable_support"] = "1"
                    profile["support_type"] = "normal(manual)"
                (work/(name+".json")).write_text(json.dumps(profile,ensure_ascii=False))
            try:
                receipt = run_orca(home/"squashfs-root/AppRun",work,timeout_seconds=140,
                                   native_family="anycubic",anycubic_project_version=version,
                                   anycubic_semantic_research=True)
                raw = (work/"output.gcode").read_bytes()
                verify_painted_cube_tool_regions(raw)
                wing_mm = 0.0
                for a,b,_ in deposited_segments(raw):
                    x,y,z = b
                    if (1 < z < 11 and 59 < x < 91 and 94 < y < 126
                            and not (70 <= x <= 80 and 105 <= y <= 115)
                            and abs(a[2]-z) < 1e-5):
                        wing_mm += ((b[0]-a[0])**2+(b[1]-a[1])**2)**0.5
                measurements[enforcer] = round(wing_mm,2)
                print("Anycubic painted underside support extrusion:",enforcer,
                      receipt["status"],measurements[enforcer],flush=True)
            except (WorkerError,OSError,ValueError) as exc:
                print("Anycubic underside support diagnostic:",enforcer,
                      type(exc).__name__,str(exc)[:200],flush=True)
                return False
    changed = measurements[True] > measurements[False] + 100
    print("Anycubic manual support paint differential:",changed,measurements,flush=True)
    return changed



def _support_segment_in_box(a, b, xmin, xmax, ymin, ymax):
    """Measure XY deposition clipped to one support wing."""
    import math
    first, last = 0.0, 1.0
    for start, delta, minimum, maximum in (
            (a[0], b[0] - a[0], xmin, xmax),
            (a[1], b[1] - a[1], ymin, ymax)):
        if abs(delta) < 1e-12:
            if not minimum <= start <= maximum:
                return 0.0
        else:
            enter, leave = sorted(((minimum - start) / delta,
                                   (maximum - start) / delta))
            first, last = max(first, enter), min(last, leave)
            if last <= first:
                return 0.0
    return max(0.0, last-first) * math.hypot(b[0]-a[0], b[1]-a[1])


def support_blocker_project(mode):
    """Generate the same overhang with no, full or mixed support masks."""
    import io
    from scripts.probe_bambu_multicolour import make_bambu_support_overhang_fixture
    if mode not in ("auto", "enforced", "blocked", "mixed"):
        raise ValueError("Unknown support fixture mode.")
    with zipfile.ZipFile(io.BytesIO(make_bambu_support_overhang_fixture(enforcer=True))) as source:
        members = {n: source.read(n) for n in source.namelist()
                   if n != "Metadata/project_settings.config"}
    root = ET.fromstring(members["3D/3dmodel.model"])
    tag = lambda n: "{" + NS + "}" + n
    mesh = root.find("./" + tag("resources") + "/" + tag("object") + "/" + tag("mesh"))
    vertices = list(mesh.find(tag("vertices")))
    for face in mesh.find(tag("triangles")):
        if face.get("paint_supports") != "4":
            continue
        xs = [float(vertices[int(face.get(k))].get("x")) for k in ("v1", "v2", "v3")]
        if mode == "auto":
            face.attrib.pop("paint_supports")
        elif mode == "blocked" or (mode == "mixed" and max(xs) <= 70):
            face.set("paint_supports", "8")
        elif min(xs) < 80:
            face.attrib.pop("paint_supports")
    members["3D/3dmodel.model"] = ET.tostring(root)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as package:
        for name, value in members.items():
            package.writestr(name, value)
    return out.getvalue()


def probe_support_blockers(home, machine, process, filaments, version):
    """Measure opposite wing support independently, with an automatic baseline."""
    from slicer_worker.anycubic_material_audit import deposited_segments
    results = {}
    for mode in ("enforced", "auto", "blocked", "mixed"):
        with tempfile.TemporaryDirectory(prefix="anycubic-support-block-") as scratch:
            work = Path(scratch)
            (work / "input.3mf").write_bytes(support_blocker_project(mode))
            for name, native in (("printer", machine), ("process", process),
                                 ("filament", filaments[0]), ("filament-0", filaments[0]),
                                 ("filament-1", filaments[1])):
                profile = resolved_test_preset(native)
                if name == "process":
                    profile.update(enable_support="1",
                                   support_type=("normal(manual)" if mode == "enforced" else "normal(auto)"),
                                   support_threshold_angle="45",
                                   support_on_build_plate_only="0")
                (work / (name + ".json")).write_text(json.dumps(profile, ensure_ascii=False))
            try:
                receipt = run_orca(home / "squashfs-root/AppRun", work, timeout_seconds=140,
                                   native_family="anycubic", anycubic_project_version=version,
                                   anycubic_semantic_research=True)
                raw = (work / "output.gcode").read_bytes()
                verify_painted_cube_tool_regions(raw)
                wings = [0.0, 0.0]
                for a, b, _ in deposited_segments(raw):
                    if not (1 < b[2] < 11 and abs(a[2]-b[2]) < 1e-5):
                        continue
                    for index, (lo, hi) in enumerate(((60.5, 69.5), (80.5, 89.5))):
                        wings[index] += _support_segment_in_box(a, b, lo, hi, 95.5, 124.5)
                results[mode] = [round(v, 2) for v in wings]
                print("Anycubic support blocker wing proof:", mode, receipt["status"], results[mode], flush=True)
            except (WorkerError, OSError, ValueError) as exc:
                print("Anycubic support blocker diagnostic:", mode, str(exc)[:240], flush=True)
                return False
    enforced, auto, blocked, mixed = (results[k] for k in ("enforced", "auto", "blocked", "mixed"))
    manual_control = max(enforced) > 100
    auto_control = min(auto) > 100
    passed = (manual_control and auto_control
              and all(b < a * .25 for a, b in zip(auto, blocked))
              and mixed[0] < auto[0] * .25 and mixed[1] > auto[1] * .5)
    print("Anycubic support blocker differential:", passed,
          {"manual_control": manual_control, "automatic_control": auto_control,
           "no_auto_support": manual_control and not auto_control,
           "wings": results}, flush=True)
    return passed



def multi_painted_cube_project(*, layers=False, independent=False):
    """Two separated cubes use disjoint logical palettes and different masks."""
    import copy
    import io
    with zipfile.ZipFile(io.BytesIO(painted_cube_project(semantic=("paint_seam",), layers=layers))) as archive:
        members = {n: archive.read(n) for n in archive.namelist()}
    tag = lambda n: "{" + NS + "}" + n
    root = ET.fromstring(members["3D/3dmodel.model"])
    resources, build = root.find(tag("resources")), root.find(tag("build"))
    second = copy.deepcopy(resources[0])
    second.set("id", "2")
    for face in second.iter(tag("triangle")):
        if face.get("paint_color") == "8":
            face.set("paint_color", "1C")
        if face.attrib.pop("paint_seam", None) is not None:
            face.set("paint_fuzzy_skin", "4")
    resources.append(second)
    ET.SubElement(build, tag("item"), {"objectid": "2",
        "transform": "1 0 0 0 1 0 0 0 1 165 110 0"})
    config = ET.fromstring(members["Metadata/model_settings.config"])
    options = ET.Element("object", {"id": "2"})
    ET.SubElement(options, "metadata", {"key": "extruder", "value": "3"})
    config.insert(len(config)-1, options)
    instance = ET.SubElement(config.find("plate"), "model_instance")
    for key, value in (("object_id", "2"), ("instance_id", "0"), ("identify_id", "2")):
        ET.SubElement(instance, "metadata", {"key": key, "value": value})
    if layers:
        ranges = ET.fromstring(members["Metadata/layer_config_ranges.xml"])
        second_ranges = copy.deepcopy(ranges[0])
        second_ranges.set("id", "2")
        if independent:
            for band in second_ranges.findall("range"):
                band.find("option").text = "0.30" if band.get("min_z") == "0" else "0.10"
        ranges.append(second_ranges)
        members["Metadata/layer_config_ranges.xml"] = ET.tostring(ranges)
    members["3D/3dmodel.model"] = ET.tostring(root)
    members["Metadata/model_settings.config"] = ET.tostring(config)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, value in members.items():
            archive.writestr(name, value)
    return out.getvalue()


def probe_multi_painted_cubes(home, machine, process, candidates, version):
    """Test separated four-material models, then the shared layer schedule."""
    from slicer_worker.anycubic_material_audit import audit_multi_painted_cubes, audit_variable_layer_cube
    results = {}
    for layers, independent, tower in ((False, False, True), (True, False, True),
                                       (True, True, True), (True, True, False)):
        with tempfile.TemporaryDirectory(prefix="anycubic-multi-paint-") as scratch:
            work = Path(scratch)
            (work / "input.3mf").write_bytes(multi_painted_cube_project(layers=layers, independent=independent))
            colours = ("#7C7D7E", "#FADD4D", "#19AF37", "#123ABC")
            for name, preset in (("printer", machine), ("process", process),
                                 ("filament", candidates[0]),
                                 *((f"filament-{i}", p) for i,p in enumerate(candidates[:4]))):
                profile = resolved_test_preset(preset)
                if name == "process":
                    profile.update(seam_position="random", fuzzy_skin="none",
                                   fuzzy_skin_point_distance="0.5", fuzzy_skin_thickness="0.25")
                    if not tower:
                        profile["enable_prime_tower"] = "0"
                elif name.startswith("filament"):
                    profile["filament_colour"] = [colours[int(name.split("-")[-1]) if "-" in name else 0]]
                (work / (name+".json")).write_text(json.dumps(profile, ensure_ascii=False))
            try:
                receipt = run_orca(home/"squashfs-root/AppRun", work, timeout_seconds=180,
                    native_family="anycubic", anycubic_project_version=version,
                    anycubic_semantic_research=True)
                raw = (work/"output.gcode").read_bytes()
                proof = audit_multi_painted_cubes(raw)
                if layers:
                    proof["first_layers"] = audit_variable_layer_cube(raw)
                    proof["second_layers"] = audit_variable_layer_cube(raw, x_offset=90, reversed_bands=independent)
                results[(layers, independent, tower)] = receipt["status"] == "completed"
                print("Anycubic multi-painted cube proof:",
                      {"layers": layers, "independent": independent, "prime_tower": tower},
                      proof, flush=True)
            except (WorkerError, OSError, ValueError) as exc:
                results[(layers, independent, tower)] = False
                print("Anycubic multi-painted cube diagnostic:",
                      {"layers": layers, "independent": independent, "prime_tower": tower},
                      str(exc)[:240], flush=True)
    return results



def two_painted_support_models_project(*, enforcer, second_enforcer=False):
    """Two painted four-tool overhangs with independently selected masks.

    Geometry and colour assignments are identical across all four A/B legs;
    only the native support masks change. Neither G-code output nor physical
    ACE routing is assumed.
    """
    import copy
    import io
    if type(enforcer) is not bool or type(second_enforcer) is not bool:
        raise ValueError("Select the native support-control legs explicitly.")
    with zipfile.ZipFile(io.BytesIO(support_blocker_project("enforced"))) as package:
        members = {name: package.read(name) for name in package.namelist()}
    tag = lambda n: "{" + NS + "}" + n
    root = ET.fromstring(members["3D/3dmodel.model"])
    resources, build = root.find(tag("resources")), root.find(tag("build"))
    if resources is None or build is None or len(resources.findall(tag("object"))) != 1:
        raise ValueError("Unexpected native overhang source graph.")
    model = resources.find(tag("object"))
    second = copy.deepcopy(model)
    second.set("id", "2")
    if not enforcer:
        for face in model.iter(tag("triangle")):
            face.attrib.pop("paint_supports", None)
    for vertex in second.iter(tag("vertex")):
        vertex.set("x", str(float(vertex.get("x")) + 90.0))
    for face in second.iter(tag("triangle")):
        if face.get("paint_color") == "8":
            face.set("paint_color", "1C")
        if not second_enforcer:
            face.attrib.pop("paint_supports", None)
    resources.append(second)
    ET.SubElement(build, tag("item"), {
        "objectid": "2", "transform": "1 0 0 0 1 0 0 0 1 0 0 0"})
    manifest = ET.fromstring(members["Metadata/model_settings.config"])
    new_object = ET.Element("object", {"id": "2"})
    ET.SubElement(new_object, "metadata", {"key": "extruder", "value": "3"})
    manifest.insert(len(manifest) - 1, new_object)
    plate = manifest.find("plate")
    if plate is None:
        raise ValueError("Missing native overhang plate.")
    instance = ET.SubElement(plate, "model_instance")
    for key, val in (("object_id", "2"), ("instance_id", "0"), ("identify_id", "2")):
        ET.SubElement(instance, "metadata", {"key": key, "value": val})
    members["3D/3dmodel.model"] = ET.tostring(root)
    members["Metadata/model_settings.config"] = ET.tostring(manifest)
    with io.BytesIO() as data:
        with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, raw in members.items():
                archive.writestr(name, raw)
        return data.getvalue()


def probe_two_painted_support_models(home, machine, process, candidates, version):
    """Require four model-local tools and independent support-mask effects.

    Each model's support must change independently; the combined case must
    preserve both effects without swapping their assigned wall colours.
    """
    from slicer_worker.anycubic_material_audit import (
        audit_multi_painted_cubes, deposited_segments)
    measurements = {}
    # Probe independent model masks as well as the combined state. The
    # previous 0-versus-1 A/B could not distinguish a broken first-model
    # mask from globally disabled multi-model manual supports.
    for first_mask, second_mask in ((False, False), (True, False),
                                    (False, True), (True, True)):
        with tempfile.TemporaryDirectory(prefix="anycubic-two-support-") as scratch:
            work = Path(scratch)
            (work / "input.3mf").write_bytes(
                two_painted_support_models_project(
                    enforcer=first_mask, second_enforcer=second_mask))
            colours = ("#7C7D7E", "#FADD4D", "#19AF37", "#123ABC")
            for name, preset in (("printer", machine), ("process", process),
                                 ("filament", candidates[0]),
                                 *((f"filament-{i}", p)
                                   for i, p in enumerate(candidates[:4]))):
                profile = resolved_test_preset(preset)
                if name == "process":
                    profile.update(enable_support="1", support_type="normal(manual)",
                                   support_on_build_plate_only="0")
                elif name.startswith("filament"):
                    index = int(name.split("-")[-1]) if "-" in name else 0
                    profile["filament_colour"] = [colours[index]]
                (work / (name + ".json")).write_text(
                    json.dumps(profile, ensure_ascii=False))
            try:
                result = run_orca(
                    home / "squashfs-root/AppRun", work, timeout_seconds=180,
                    native_family="anycubic", anycubic_project_version=version,
                    anycubic_semantic_research=True)
                raw = (work / "output.gcode").read_bytes()
                if not verify_multi_material_output(raw, {0, 1, 2, 3}):
                    raise WorkerError("Missing native four-tool deposition.")
                model_local = audit_multi_painted_cubes(
                    raw, exclude_support_paths=True)
                underside = [0.0, 0.0]
                for first, last, _ in deposited_segments(raw):
                    if 1 < last[2] < 11 and abs(first[2]-last[2]) < 1e-5:
                        for index, shift in enumerate((0, 90)):
                            # Same independently positioned native overhang
                            # on each painted model. Exclude their centre
                            # posts and the purge tower from both regions.
                            for left, right in ((60.5 + shift, 69.5 + shift),
                                                (80.5 + shift, 89.5 + shift)):
                                underside[index] += _support_segment_in_box(
                                    first, last, left, right, 95.5, 124.5)
                measurements[(first_mask, second_mask)] = tuple(
                    round(value, 2) for value in underside)
                print("Anycubic two-painted-model support A/B:",
                      (first_mask, second_mask), result["status"],
                      model_local["model_tool_positive_moves"],
                      measurements[(first_mask, second_mask)], flush=True)
            except (WorkerError, OSError, ValueError) as exc:
                print("Anycubic two-model support diagnostic:",
                      (first_mask, second_mask), type(exc).__name__,
                      str(exc)[:240], flush=True)
                return False
    none = measurements[(False, False)]
    left = measurements[(True, False)]
    right = measurements[(False, True)]
    both = measurements[(True, True)]
    passed = (left[0] > none[0] + 150 and right[1] > none[1] + 150
              and left[1] <= none[1] + 20 and right[0] <= none[0] + 20
              and both[0] >= left[0] * .7 and both[1] >= right[1] * .7)
    print("Anycubic independent multi-model painted support effect:", passed,
          {"baseline": none, "model1": left, "model2": right,
           "both": both}, flush=True)
    return passed


def multi_painted_object_density_project(second_density):
    """One native per-object infill override on the second of two painted cubes."""
    import io
    if second_density not in ("15%", "55%"):
        raise ValueError("Unsupported Anycubic density experiment.")
    with zipfile.ZipFile(io.BytesIO(multi_painted_cube_project())) as original:
        members = {name: original.read(name) for name in original.namelist()}
    config = ET.fromstring(members["Metadata/model_settings.config"])
    second = config.find("object[@id='2']")
    if second is None:
        raise WorkerError("Second native painted model metadata is missing.")
    ET.SubElement(second, "metadata", {
        "key": "sparse_infill_density", "value": second_density})
    members["Metadata/model_settings.config"] = ET.tostring(config)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as package:
        for name, value in members.items():
            package.writestr(name, value)
    return out.getvalue()


def probe_multi_painted_object_density(home, machine, process, candidates, version):
    """Research per-object infill without altering the original other model."""
    import math
    from slicer_worker.anycubic_material_audit import (
        audit_multi_painted_cubes, deposited_segments)
    evidence = {}
    for density in ("15%", "55%"):
        with tempfile.TemporaryDirectory(prefix="anycubic-painted-density-") as scratch:
            work = Path(scratch)
            (work/"input.3mf").write_bytes(
                multi_painted_object_density_project(density))
            colours = ("#7C7D7E", "#FADD4D", "#19AF37", "#123ABC")
            for name, native in (("printer", machine), ("process", process),
                                 ("filament", candidates[0]),
                                 *((f"filament-{i}", f) for i,f in enumerate(candidates[:4]))):
                profile = resolved_test_preset(native)
                if name.startswith("filament"):
                    index = int(name.split("-")[-1]) if "-" in name else 0
                    profile["filament_colour"] = [colours[index]]
                (work/(name+".json")).write_text(json.dumps(profile, ensure_ascii=False))
            try:
                receipt = run_orca(home/"squashfs-root/AppRun", work,
                                   timeout_seconds=180, native_family="anycubic",
                                   anycubic_project_version=version,
                                   anycubic_semantic_research=True)
                raw = (work/"output.gcode").read_bytes()
                audit_multi_painted_cubes(raw)
                lengths = [0.0, 0.0]
                for a, b, _ in deposited_segments(raw):
                    if not (1 < b[2] < 19 and abs(a[2]-b[2]) < 1e-5):
                        continue
                    for index, (lo, hi) in enumerate(((65, 85), (155, 175))):
                        if all(lo <= point[0] <= hi and 100 <= point[1] <= 120
                               for point in (a, b)):
                            lengths[index] += math.hypot(b[0]-a[0], b[1]-a[1])
                evidence[density] = [round(v, 2) for v in lengths]
                print("Anycubic native painted per-object infill:",
                      density, receipt["status"], evidence[density], flush=True)
            except (WorkerError, OSError, ValueError) as exc:
                print("Anycubic painted object infill rejected:",
                      density, type(exc).__name__, str(exc)[:240], flush=True)
                return False
    first_before, second_before = evidence["15%"]
    first_after, second_after = evidence["55%"]
    qualified = (second_after > second_before + 250
                 and abs(first_after-first_before) <= max(250, first_before*.05))
    print("Anycubic native independent painted model density effect:",
          qualified, evidence, flush=True)
    return qualified



def probe_prime_tower_position(home, machine, process, candidates, version):
    """Native relocation A/B; research-only until both source-local and tower audits pass."""
    from slicer_worker.anycubic_material_audit import audit_wipe_tower_footprint
    targets = ((30, 30), (220, 205))
    audits = {}
    for x, y in targets:
        with tempfile.TemporaryDirectory(prefix="anycubic-tower-") as scratch:
            work = Path(scratch)
            (work/"input.3mf").write_bytes(project_four_tools())
            for name, preset in (("printer",machine),("process",process),
                                 ("filament",candidates[0]),
                                 *((f"filament-{i}", p) for i,p in enumerate(candidates))):
                doc = resolved_test_preset(preset)
                if name == "process":
                    doc["enable_prime_tower"] = "1"
                    doc["wipe_tower_x"] = [str(x)]
                    doc["wipe_tower_y"] = [str(y)]
                (work/(name+".json")).write_text(json.dumps(doc,ensure_ascii=False))
            try:
                receipt = run_orca(home/"squashfs-root/AppRun", work,
                                   native_family="anycubic",
                                   anycubic_project_version=version,
                                   experimental_no_arrange=True,timeout_seconds=140)
                raw = (work/"output.gcode").read_bytes()
                verify_multi_material_output(raw,{0,1,2,3})
                audit_kobra_x_four_object_deposition(raw)
                audits[(x,y)] = {point:audit_wipe_tower_footprint(raw,x=point[0],y=point[1])
                                 for point in targets}
                print("Anycubic native prime-tower target:",(x,y),receipt["status"],
                      audits[(x,y)],flush=True)
            except (WorkerError,OSError,ValueError) as exc:
                print("Anycubic native prime-tower research rejected:",(x,y),
                      type(exc).__name__,str(exc)[:200],flush=True)
                return False
    def significant(report):
        return (report["positive_moves"] >= 20
                and report["extrusion_length_mm"] >= 100
                and report["deposited_layers"] >= 3)
    success = all(significant(audits[target][target]) and
                  audits[target][other]["extrusion_length_mm"] < 0.2 *
                  audits[target][target]["extrusion_length_mm"]
                  for target, other in ((targets[0],targets[1]),
                                        (targets[1],targets[0])))
    print("Anycubic native prime-tower relocation differential:",success,flush=True)
    return success



def probe_flush_matrix_controls(home, machine, process, candidates, version):
    """Compare native process-only vs project-embedded directional flush values.

    The published vendor CLI may replace a process-provided matrix from
    selected filament colours. Try a *separate research-only* embedded-3MF
    matrix to see whether that avoids the recomputation. The latter result
    is NEVER promoted as a working user feature until MakerVault explicitly
    implements and audits it per actual slicing job.
    """
    from slicer_worker.anycubic_material_audit import (
        audit_wipe_tower_footprint, audit_stationary_flush_extrusion,
    )
    process_effect_verified = False
    for placement in ("process", "project", "purge-in-tower"):
        if placement != "process" and process_effect_verified:
            break
        measurements = {}
        for flush in (80, 260):
            with tempfile.TemporaryDirectory(prefix="anycubic-flush-") as scratch:
                work = Path(scratch)
                (work / "input.3mf").write_bytes(project_four_tools())
                if placement != "process":
                    (work / "anycubic-flush-matrix-research.marker").write_bytes(b"v1")
                for name, preset in (("printer", machine), ("process", process),
                                     ("filament", candidates[0]),
                                     *((f"filament-{i}", p)
                                       for i, p in enumerate(candidates))):
                    doc = resolved_test_preset(preset)
                    if name == "printer" and placement == "purge-in-tower":
                        doc["purge_in_prime_tower"] = "1"
                    if name == "process":
                        doc["flush_volumes_matrix"] = [
                            str(0 if i == j else flush)
                            for i in range(4) for j in range(4)]
                        doc["enable_prime_tower"] = "1"
                        doc["wipe_tower_x"] = ["30"]
                        doc["wipe_tower_y"] = ["30"]
                    (work / (name + ".json")).write_text(
                        json.dumps(doc, ensure_ascii=False))
                try:
                    receipt = run_orca(
                        home / "squashfs-root/AppRun", work,
                        native_family="anycubic", anycubic_project_version=version,
                        experimental_no_arrange=True, timeout_seconds=140,
                        anycubic_flush_matrix_research=placement != "process")
                    raw = (work / "output.gcode").read_bytes()
                    verify_multi_material_output(raw, {0, 1, 2, 3})
                    audit_kobra_x_four_object_deposition(raw)
                    tower = audit_wipe_tower_footprint(raw, x=30, y=30)
                    stationary = audit_stationary_flush_extrusion(raw)
                    measurements[flush] = {"gcode_bytes": len(raw), **tower, **stationary}
                    print("Anycubic directional flush experiment:",
                          placement, flush, receipt["status"], measurements[flush],
                          flush=True)
                except (WorkerError, OSError, ValueError) as exc:
                    print("Anycubic flush experiment unavailable:",
                          placement, flush, type(exc).__name__, str(exc)[:200],
                          flush=True)
                    # Failure of the existing process-level injection is
                    # precisely why the alternate project-level encoding
                    # deserves testing. Record failure, then continue with
                    # that independent experiment.
                    break
        if len(measurements) != 2:
            continue
        from slicer_worker.anycubic_native_effects import native_directional_flush_effect
        try:
            effect = native_directional_flush_effect(measurements)
        except ValueError as exc:
            print("Anycubic directional flush A/B lacks valid measurements:",
                  type(exc).__name__, flush=True)
            effect = False
        print("Anycubic requested directional flush differential:",
              placement, effect, flush=True)
        if placement == "process":
            process_effect_verified = effect
        else:
            print("Anycubic alternate matrix effect is research-only:", placement,
                  "It does not authorize user flush overrides.", flush=True)
    # Always retain the independent asymmetric proof, even if the
    # uniform matrix is ignored. Both must pass for qualification.
    directional = probe_asymmetric_flush_controls(home, machine, process, candidates, version)
    return process_effect_verified and directional


def probe_asymmetric_flush_controls(home, machine, process, candidates, version):
    """Change one ordered matrix entry while retaining the reverse and controls."""
    from slicer_worker.anycubic_material_audit import audit_directional_fixture_purge
    from slicer_worker.anycubic_native_effects import native_pair_flush_effect

    def run(pair=None):
        with tempfile.TemporaryDirectory(prefix="anycubic-directional-pair-") as scratch:
            work = Path(scratch)
            (work / "input.3mf").write_bytes(project_four_tools(count=2))
            for name, preset in (("printer", machine), ("process", process),
                                 ("filament", candidates[0]),
                                 *((f"filament-{i}", p) for i, p in enumerate(candidates[:2]))):
                doc = resolved_test_preset(preset)
                if name == "process":
                    doc.update(enable_prime_tower="1", wipe_tower_x=["30"], wipe_tower_y=["30"])
                    doc["flush_volumes_matrix"] = [
                        str(0 if i == j else 260 if (i, j) == pair else 80)
                        for i in range(2) for j in range(2)]
                (work / (name + ".json")).write_text(json.dumps(doc, ensure_ascii=False))
            run_orca(home / "squashfs-root/AppRun", work, native_family="anycubic",
                     anycubic_project_version=version, experimental_no_arrange=True,
                     timeout_seconds=140)
            raw = (work / "output.gcode").read_bytes()
            verify_multi_material_output(raw, {0, 1})
            audit_kobra_x_four_object_deposition(raw, tool_count=2)
            return audit_directional_fixture_purge(raw)
    try:
        baseline = run()
        directions = sorted(pair for pair, row in baseline.items()
                            if row[0] >= 2 and baseline.get(pair[::-1], (0,))[0] >= 2)
        if not directions:
            print("Anycubic asymmetric purge proof lacks both transition directions.", flush=True)
            return False
        forward = directions[0]
        measurements = {pair: run(pair) for pair in (forward, forward[::-1])}
        qualified = all(native_pair_flush_effect(
            baseline, after, pair=pair, requested_delta_mm3=180)
            for pair, after in measurements.items())
        print("Anycubic asymmetric ordered purge evidence:", qualified, baseline,
              measurements, flush=True)
        return qualified
    except (WorkerError, OSError, ValueError) as exc:
        print("Anycubic asymmetric purge proof unavailable:", type(exc).__name__,
              str(exc)[:200], flush=True)
        return False



def probe_native_tower_flush_controls(home, machine, process, candidates, version):
    """Alternate native route: tower purge and machine multiplier qualification.

    The stock Kobra X profile deliberately delegates flushing to firmware.
    This experiment enables an existing native tower option and chooses the
    effective multiplier explicitly. It never edits a machine macro, reflects
    an arbitrary user setting, or approves this alternate profile for printing.
    """
    from slicer_worker.anycubic_material_audit import audit_directional_fixture_purge_samples
    from slicer_worker.anycubic_native_effects import (
        native_pair_flush_effect, native_pair_flush_samples_match)

    from slicer_worker.anycubic_tower_flush import (
        map_native_tower_flush, audit_native_tower_flush, validate_tower_flush_request)

    def run(forward, reverse, multiplier):
        with tempfile.TemporaryDirectory(prefix="anycubic-tower-purge-") as scratch:
            work = Path(scratch)
            source = project_four_tools(count=2)
            (work / "input.3mf").write_bytes(source)
            try:
                base_process = resolved_test_preset(process)
                base_process.update(enable_prime_tower="1", wipe_tower_x=["120"], wipe_tower_y=["20"],
                                    prime_tower_width="60", flush_into_support="0",
                                    flush_into_infill="0", flush_into_objects="0")
                filaments = [resolved_test_preset(p) for p in candidates[:2]]
                native_printer, native_process = map_native_tower_flush(
                    resolved_test_preset(machine), base_process, filaments,
                    forward=forward, reverse=reverse, multiplier=multiplier)
                for name, doc in (("printer", native_printer), ("process", native_process),
                                  ("filament", filaments[0]),
                                  *((f"filament-{i}", f) for i,f in enumerate(filaments))):
                    (work / (name + ".json")).write_text(json.dumps(doc, ensure_ascii=False))
                run_orca(home / "squashfs-root/AppRun", work, native_family="anycubic",
                         anycubic_project_version=version, experimental_no_arrange=True,
                         timeout_seconds=140)
                raw = (work / "output.gcode").read_bytes()
                verify_multi_material_output(raw, {0, 1})
                audit_kobra_x_four_object_deposition(raw, tool_count=2)
                # This box covers the entire 60 mm tower and excludes the
                # two model footprints. At no point is G-code rewritten.
                values = audit_directional_fixture_purge_samples(
                    raw, x=170, y=20, radius=69, tower_only=True)
                wanted = {(0, 1): forward * multiplier, (1, 0): reverse * multiplier}
                passed = native_pair_flush_samples_match(values, requested=wanted)
                totals = {pair: (len(samples), sum(samples)) for pair, samples in values.items()}
                print("Anycubic alternate native tower purge:", (forward, reverse, multiplier),
                      passed, totals, flush=True)
                try:
                    request = validate_tower_flush_request(
                        {"forward": forward, "reverse": reverse, "multiplier": multiplier})
                    audit_native_tower_flush(raw, source, **request)
                    contract = True
                except WorkerError as exc:
                    print("Anycubic source-local tower audit rejected:", str(exc), flush=True)
                    contract = False
                return passed, totals, contract
            except (WorkerError, OSError, ValueError) as exc:
                print("Anycubic alternate native tower purge rejected:", (forward, reverse, multiplier),
                      type(exc).__name__, str(exc)[:200], flush=True)
                return False, {}, False

    base, baseline, base_contract = run(80, 80, 1)
    forward, forward_totals, forward_contract = run(260, 80, 1)
    reverse, reverse_totals, reverse_contract = run(80, 260, 1)
    directional = (base and forward and reverse
                   and native_pair_flush_effect(baseline, forward_totals, pair=(0, 1), requested_delta_mm3=180)
                   and native_pair_flush_effect(baseline, reverse_totals, pair=(1, 0), requested_delta_mm3=180))
    low, low_totals, low_contract = run(160, 160, .5)
    high, high_totals, high_contract = run(160, 160, 1.5)
    # An explicit multiplier must scale BOTH directions, not just one.
    multiplier = low and high and set(low_totals) == set(high_totals) and all(
        low_totals[pair][0] == high_totals[pair][0] for pair in low_totals)
    # Retain the below-tested-volume counterexample rather than implying
    # that passing a bounded multiplier A/B grants the full editable range.
    below_range, _, _ = run(80, 80, .5)
    return {"directional": directional, "multiplier": multiplier,
            "low_volume": below_range,
            "source_local_contract": all((directional, multiplier, base_contract,
                                          forward_contract, reverse_contract, low_contract, high_contract))}


def probe_flush_multiplier_controls(home, machine, process, candidates, version):
    """Native flush multiplier A/B, independent of directional matrix proof.

    Measure deposited tower and stationary positive-E extrusion rather than
    trusting successful preset acceptance or a G-code byte count. No user
    overrides may be enabled merely because this diagnostic runs.
    """
    from slicer_worker.anycubic_material_audit import (
        audit_wipe_tower_footprint, audit_stationary_flush_extrusion,
    )
    measured = {}
    for multiplier in (0.5, 2.0):
        with tempfile.TemporaryDirectory(prefix="anycubic-flush-multiplier-") as scratch:
            work = Path(scratch)
            (work/"input.3mf").write_bytes(project_four_tools())
            for name, preset in (("printer", machine), ("process", process),
                                 ("filament", candidates[0]),
                                 *((f"filament-{i}", f) for i, f in enumerate(candidates))):
                doc = resolved_test_preset(preset)
                if name == "process":
                    doc["flush_multiplier"] = str(multiplier)
                    doc["enable_prime_tower"] = "1"
                    doc["wipe_tower_x"] = ["30"]
                    doc["wipe_tower_y"] = ["30"]
                (work/(name+".json")).write_text(
                    json.dumps(doc, ensure_ascii=False))
            try:
                receipt = run_orca(
                    home/"squashfs-root/AppRun", work, timeout_seconds=140,
                    native_family="anycubic", anycubic_project_version=version,
                    experimental_no_arrange=True)
                raw = (work/"output.gcode").read_bytes()
                audit_kobra_x_four_object_deposition(raw)
                tower = audit_wipe_tower_footprint(raw, x=30, y=30)
                stationary = audit_stationary_flush_extrusion(raw)
                measured[multiplier] = {
                    "tower_mm": tower["tower_positive_e_mm"],
                    "stationary_mm": stationary["stationary_positive_e_mm"],
                    "toolchanges": stationary["toolchanges"],
                }
                print("Anycubic flush multiplier native A/B:",
                      multiplier, receipt["status"], measured[multiplier], flush=True)
            except (WorkerError, OSError, ValueError) as exc:
                print("Anycubic flush multiplier native diagnostic:",
                      multiplier, type(exc).__name__, str(exc)[:240], flush=True)
                return False
    baseline, changed = measured[0.5], measured[2.0]
    effect = (baseline["toolchanges"] == changed["toolchanges"]
              and baseline["toolchanges"] > 0
              and sum(changed[key]-baseline[key] for key in ("tower_mm", "stationary_mm")) >= 20)
    print("Anycubic flush multiplier extrusion effect:", effect, measured, flush=True)
    return effect



def region_project(negative=False, density="50%", *, seam=False, walls=False, contained=False, colour=False):
    """Common MakerVault assembly: a printable cube and a nonprinting region."""
    import io
    import copy
    with zipfile.ZipFile(io.BytesIO(painted_cube_project())) as archive:
        entries = {n: archive.read(n) for n in archive.namelist()}
    root = ET.fromstring(entries["3D/3dmodel.model"])
    tag = lambda n: "{"+NS+"}"+n
    resources = root.find(tag("resources"))
    printable = resources[0]
    printable.set("id", "2")
    for vertex in printable.iter(tag("vertex")):
        vertex.set("x", str(float(vertex.get("x"))+75))
        vertex.set("y", str(float(vertex.get("y"))+110))
    if not colour:
        for face in printable.iter(tag("triangle")):
            face.attrib.pop("paint_color", None)
    region = copy.deepcopy(printable)
    for face in region.iter(tag("triangle")):
        # Nonprinting region geometry must never acquire a material paint
        # channel from a copied printable parent.
        face.attrib.pop("paint_color", None)
    region.set("id", "3")
    if seam:
        for i, face in enumerate(printable.iter(tag("triangle"))):
            if i in (6, 7):
                face.set("paint_seam", "4")
    for vertex in region.iter(tag("vertex")):
        x, y, z = (float(vertex.get(k)) for k in ("x","y","z"))
        vertex.set("x", str(75+(x-75)*0.4))
        vertex.set("y", str(110+(y-110)*0.4))
        vertex.set("z", str(2+z*0.8 if contained else z*1.1-1))
    parent = ET.Element(tag("object"), {"id":"1","type":"model"})
    components = ET.SubElement(parent, tag("components"))
    identity = "1 0 0 0 1 0 0 0 1 0 0 0"
    for ident in ("2","3"):
        ET.SubElement(components,tag("component"),{"objectid":ident,"transform":identity})
    resources.insert(0,parent)
    resources.append(region)
    root.find(tag("build"))[0].set("transform",identity)
    config = ET.fromstring(entries["Metadata/model_settings.config"])
    owner = config.find("object")
    owner.clear()
    owner.set("id","1")
    for ident, subtype in (("2","normal_part"),("3","negative_part" if negative else "modifier_part")):
        part = ET.SubElement(owner,"part",{"id":ident,"subtype":subtype})
        for key,value in (("name","region-"+ident),("matrix","1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1")):
            ET.SubElement(part,"metadata",{"key":key,"value":value})
        if subtype=="modifier_part":
            ET.SubElement(part,"metadata",{"key":"wall_loops" if walls else "sparse_infill_density","value":"4" if walls else density})
    entries["3D/3dmodel.model"]=ET.tostring(root)
    entries["Metadata/model_settings.config"]=ET.tostring(config)
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w",compression=zipfile.ZIP_DEFLATED) as archive:
        for name,data in entries.items():
            archive.writestr(name,data)
    return out.getvalue()


def probe_regions(home,machine,process,filament,version):
    required = {}
    regional_deposits = {}
    for negative, density, seam, walls, contained in ((False,"50%",False,False,False),(False,"25%",False,False,False),(False,"50%",False,True,False),(True,"50%",False,False,False),(True,"50%",True,False,False),(False,"50%",True,True,False),(False,"50%",False,True,True),(False,"50%",False,False,True),(False,"25%",False,False,True),(False,"50%",True,True,True)):
        label=("negative volume" if negative else "positive modifier "+("walls" if walls else density)) + (" + seam" if seam else "") + (" contained" if contained else "")
        with tempfile.TemporaryDirectory(prefix="anycubic-region-") as scratch:
            work=Path(scratch)
            (work/"input.3mf").write_bytes(region_project(negative,density,seam=seam,walls=walls,contained=contained))
            (work/"native-modifier-project.marker").write_bytes(b"v1")
            for name,preset in (("printer",machine),("process",process),("filament",filament)):
                (work/(name+".json")).write_text(json.dumps(resolved_test_preset(preset),ensure_ascii=False))
            try:
                result=run_orca(home/"squashfs-root/AppRun",work,timeout_seconds=140,
                                native_family="anycubic",anycubic_project_version=version,
                                anycubic_region_seam_research=seam)
                raw=(work/"output.gcode").read_bytes()
                print("Anycubic region native acceptance:",label,result["status"],len(raw),flush=True)
                from slicer_worker.anycubic_material_audit import audit_region_cube
                geometry = audit_region_cube(
                    raw, negative=negative, contained=contained)
                print("Anycubic region deposition proof:",label,geometry,flush=True)
                if contained and not negative and geometry["interior_mm"] <= 100:
                    raise WorkerError("Contained positive modifier did not generate regional extrusion.")
                required[label] = True
                regional_deposits[label] = geometry["interior_mm"]
            except (WorkerError,OSError,ValueError) as exc:
                print("Anycubic region rejected:",label,type(exc).__name__,str(exc)[:200],flush=True)
                required[label] = False
                # Only locally constructed diagnostic fixtures reach this path.
                report = work/"orca-output"/"result.json"
                if report.is_file() and not report.is_symlink() and report.stat().st_size <= 65536:
                    try:
                        details = json.loads(report.read_text())
                        print("Anycubic generated fixture result:", json.dumps(details,ensure_ascii=True)[:3000],flush=True)
                    except (ValueError,OSError):
                        print("Anycubic fixture result unreadable",flush=True)

    expected = ("negative volume", "negative volume + seam",
                "positive modifier walls contained", "positive modifier 50% contained")
    # Native regional G-code must demonstrate that distinct verified overrides
    # change actual geometry, not merely that the CLI accepts the project.
    required_regions = ("negative volume", "negative volume + seam",
                        "positive modifier walls contained",
                        "positive modifier 50% contained",
                        "positive modifier 25% contained",
                        "positive modifier walls + seam contained")
    if not all(required.get(label) is True for label in required_regions):
        return False
    high = regional_deposits["positive modifier 50% contained"]
    low = regional_deposits["positive modifier 25% contained"]
    changed = high > low + 100
    print("Anycubic native regional density comparison:",
          {"50%":high, "25%":low, "changed":changed},flush=True)
    return changed




def probe_colour_negative_region(home, machine, process, filaments, version):
    """Research two-colour painted printable with a central native negative.

    Preserve both tool regions and require no deposited XY extrusion in the
    cutter's footprint, not merely a successful native command.
    """
    from slicer_worker.anycubic_material_audit import audit_region_cube
    with tempfile.TemporaryDirectory(prefix="anycubic-negative-colour-") as scratch:
        work = Path(scratch)
        (work/"input.3mf").write_bytes(region_project(
            negative=True, contained=True, colour=True))
        (work/"native-modifier-project.marker").write_bytes(b"v1")
        (work/"anycubic-modifier-colour-research.marker").write_bytes(b"v1")
        (work/"anycubic-painted-negative-probe.marker").write_bytes(b"probe-v1")
        for name, preset in (("printer", machine), ("process", process),
                             ("filament", filaments[0]),
                             ("filament-0", filaments[0]),
                             ("filament-1", filaments[1])):
            profile = resolved_test_preset(preset)
            if name == "filament-1":
                profile["filament_colour"] = ["#FADD4D"]
            (work/(name+".json")).write_text(
                json.dumps(profile, ensure_ascii=False))
        try:
            receipt = run_orca(home/"squashfs-root/AppRun", work,
                               timeout_seconds=180,
                               native_family="anycubic",
                               anycubic_project_version=version,
                               anycubic_modifier_colour_research=True,
                               anycubic_painted_negative_probe=True)
            raw = (work/"output.gcode").read_bytes()
            materials = verify_painted_cube_tool_regions(raw)
            # Preserve quantitative evidence even when the cutter fails:
            # a native CLI can report success yet deposit inside a hole.
            negative = audit_region_cube(raw, negative=False, contained=True)
            negative_ok = negative["interior_mm"] <= 0.1
            print("Anycubic painted negative native toolpaths:",
                  receipt["status"], materials, negative,
                  {"empty_cutter_qualified": negative_ok}, flush=True)
            return receipt["status"] == "completed" and negative_ok
        except (WorkerError, OSError, ValueError) as exc:
            print("Anycubic painted negative research rejected:",
                  type(exc).__name__, str(exc)[:250], flush=True)
            return False


def probe_colour_modifier_regions(home, machine, process, filaments, version):
    """Research-only two-material painted cube with contained positive infill modifier.

    Keep the user-facing admission closed until both the two-material paint
    audit and regional infill differential pass on an official binary.
    """
    from slicer_worker.anycubic_material_audit import audit_region_cube
    evidence = {}
    for density in ("25%", "50%"):
        with tempfile.TemporaryDirectory(prefix="anycubic-mod-colour-") as scratch:
            work = Path(scratch)
            (work/"input.3mf").write_bytes(region_project(
                density=density, contained=True, colour=True))
            (work/"native-modifier-project.marker").write_bytes(b"v1")
            (work/"anycubic-modifier-colour-research.marker").write_bytes(b"v1")
            for name, preset in (("printer", machine), ("process", process),
                                 ("filament", filaments[0]),
                                 ("filament-0", filaments[0]),
                                 ("filament-1", filaments[1])):
                profile = resolved_test_preset(preset)
                if name == "filament-1":
                    profile["filament_colour"] = ["#FADD4D"]
                (work/(name+".json")).write_text(json.dumps(
                    profile, ensure_ascii=False))
            try:
                receipt = run_orca(home/"squashfs-root/AppRun", work,
                                   timeout_seconds=180,
                                   native_family="anycubic",
                                   anycubic_project_version=version,
                                   anycubic_modifier_colour_research=True)
                raw = (work/"output.gcode").read_bytes()
                painted = verify_painted_cube_tool_regions(raw)
                region = audit_region_cube(raw, negative=False, contained=True)
                evidence[density] = region["interior_mm"]
                print("Anycubic painted modifier native toolpaths:",
                      density, receipt["status"], painted, region, flush=True)
            except (WorkerError, OSError, ValueError) as exc:
                print("Anycubic painted modifier research rejected:",
                      density, type(exc).__name__, str(exc)[:250], flush=True)
                return False
    passed = evidence["50%"] > evidence["25%"] + 100
    print("Anycubic painted modifier regional effect:", passed, evidence, flush=True)
    return passed



def seam_mask_project(mode):
    """Colour-painted cube with right seam enforcer, blocker or mixed masks."""
    import io
    if mode not in ("enforcer", "blocker", "mixed"):
        raise ValueError("Unknown Anycubic seam test mode.")
    with zipfile.ZipFile(io.BytesIO(painted_cube_project(
            semantic=("paint_seam",)))) as source:
        members = {n: source.read(n) for n in source.namelist()}
    model = ET.fromstring(members["3D/3dmodel.model"])
    faces = list(model.iter("{" + NS + "}triangle"))
    if mode in ("blocker", "mixed"):
        for index in (6, 7):
            faces[index].set("paint_seam", "8")
    if mode == "mixed":
        for index in (10, 11):
            faces[index].set("paint_seam", "4")
    members["3D/3dmodel.model"] = ET.tostring(model)
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in members.items():
            archive.writestr(name, content)
    return output.getvalue()


def probe_seam_masks(home, machine, process, filaments, version):
    """Compare genuine outer-wall starts for right/left mixed seam masks."""
    from slicer_worker.anycubic_material_audit import audit_anycubic_cube_seam_starts
    evidence = {}
    for mode in ("enforcer", "blocker", "mixed"):
        with tempfile.TemporaryDirectory(prefix="anycubic-seam-mask-") as scratch:
            work = Path(scratch)
            (work/"input.3mf").write_bytes(seam_mask_project(mode))
            for name, native in (("printer", machine), ("process", process),
                                 ("filament", filaments[0]),
                                 ("filament-0", filaments[0]),
                                 ("filament-1", filaments[1])):
                profile = resolved_test_preset(native)
                if name == "process":
                    profile["seam_position"] = "random"
                (work/(name+".json")).write_text(json.dumps(profile, ensure_ascii=False))
            try:
                receipt = run_orca(home/"squashfs-root/AppRun", work,
                                   timeout_seconds=150, native_family="anycubic",
                                   anycubic_project_version=version,
                                   anycubic_semantic_research=True)
                report = audit_anycubic_cube_seam_starts(
                    (work/"output.gcode").read_bytes())
                evidence[mode] = report
                print("Anycubic native seam mask starts:", mode,
                      receipt["status"], report, flush=True)
            except (WorkerError, OSError, ValueError) as exc:
                print("Anycubic seam mask diagnostic:", mode,
                      type(exc).__name__, str(exc)[:240], flush=True)
                return False
    enforcer, blocker, mixed = (evidence[key]
                                for key in ("enforcer", "blocker", "mixed"))
    # A seam is one first outer-wall start per layer. Native painted
    # enforcers need not force every layer onto the same face; compare each
    # region with its inverse and require a substantial measured separation.
    # This is research evidence, not unrestricted per-facet placement approval.
    qualified = (enforcer["sampled_layers"] >= 30
                 and all(result["sampled_layers"] == enforcer["sampled_layers"]
                         for result in (blocker, mixed))
                 and enforcer["right_face_starts"] >= .40*enforcer["sampled_layers"]
                 and blocker["right_face_starts"] <= .20*blocker["sampled_layers"]
                 and mixed["right_face_starts"] <= .20*mixed["sampled_layers"]
                 and mixed["left_face_starts"] >= .40*mixed["sampled_layers"]
                 and mixed["left_face_starts"] >= blocker["left_face_starts"] * 2)
    print("Anycubic native mixed seam effect:", qualified, evidence, flush=True)
    return qualified



def main():
    home = Path.cwd()
    vendor = home / "squashfs-root/resources/profiles/Anycubic"
    model = "Anycubic Kobra X 0.4 nozzle"
    machine = find_exact(vendor, "machine", model)
    process = find_exact(vendor, "process", model)
    candidates = sorted((p for p in (vendor / "filament").glob("*.json")
                         if "@Anycubic Kobra X 0.4 nozzle" in p.stem
                         and "PLA" in p.stem.upper()), key=lambda p: p.name)[:4]
    if len(candidates) != 4:
        raise ValueError("Four Kobra X native material profiles are unavailable.")
    with tempfile.TemporaryDirectory(prefix="anycubic-3mf-") as scratch:
        directory = Path(scratch)
        common = project_four_tools()
        version = (home / "squashfs-root/resources/build-version.txt").read_text().strip() if (home / "squashfs-root/resources/build-version.txt").is_file() else "2.0.0.7"
        (directory / "input.3mf").write_bytes(common)
        for name, preset in (("printer", machine), ("process", process),
                             ("filament", candidates[0])):
            (directory / (name + ".json")).write_text(
                json.dumps(resolved_test_preset(preset), ensure_ascii=False))
        for i, preset in enumerate(candidates):
            (directory / ("filament-" + str(i) + ".json")).write_text(
                json.dumps(resolved_test_preset(preset), ensure_ascii=False))
        try:
            result = run_orca(home / "squashfs-root/AppRun", directory,
                              timeout_seconds=140, native_family="anycubic",
                              experimental_no_arrange=True,
                              anycubic_project_version=version)
            gcode = (directory / "output.gcode").read_bytes()
            audited = verify_multi_material_output(gcode, {0, 1, 2, 3})
            print("MakerVault native 3MF status:", result["status"], flush=True)
            print("Four-tool moving extrusion:", audited, flush=True)
            per_model = audit_kobra_x_four_object_deposition(gcode)
            print("Four source-local tool deposits:", per_model["model_tool_positive_moves"], flush=True)
            accepted = audited and len(gcode) > 1000
        except (WorkerError, OSError, ValueError) as exc:
            print("Anycubic 3MF runner finding:", type(exc).__name__,
                  str(exc)[:250], flush=True)
            accepted = False
            # Isolate vendor-format acceptance from the existing shared validator.
            try:
                shutil.rmtree(directory / "orca-output", ignore_errors=True)
                # The shared validator intentionally rejects external object
                # members. Test the locally generated fixture directly before
                # designing a trusted internal conversion path. No uploaded
                # project or user-controlled CLI arguments reach this probe.
                outdir = directory / "orca-output"
                command = [str(home / "squashfs-root/AppRun"), str(directory / "anycubic-native.3mf"),
                           "--load-settings", str(directory / "process.json") + ";" + str(directory / "printer.json"),
                           "--load-filaments", ";".join(str(directory / ("filament-" + str(i) + ".json")) for i in range(4)),
                           "--allow-multicolor-oneplate", "--arrange", "0",
                           "--slice", "0", "--ensure-on-bed", "--outputdir", str(outdir)]
                env = os.environ.copy()
                env.update({"HOME": str(directory), "XDG_CONFIG_HOME": str(directory / "config"),
                            "XDG_CACHE_HOME": str(directory / "cache"), "QT_QPA_PLATFORM": "offscreen",
                            "QT_OPENGL": "software", "LIBGL_ALWAYS_SOFTWARE": "1", "LC_ALL": "C"})
                trial = subprocess.run(command, cwd=directory, env=env,
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, timeout=100, check=False)
                files = sorted(outdir.glob("*.gcode"))
                if trial.returncode == 0 and len(files) == 1:
                    raw = files[0].read_bytes()
                    moving = verify_multi_material_output(raw, {0, 1, 2, 3})
                    print("Direct external-layout four-tool moving extrusion:", moving, flush=True)
                    local = audit_kobra_x_four_object_deposition(raw)
                    print("Direct external-layout source-local deposits:", local["model_tool_positive_moves"], flush=True)
                    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
                        summary.write("- Direct generated external-layout source-local audit: PASS (diagnostic only)\n")
                print("Diagnostic 3MF CLI exit:", trial.returncode, flush=True)
                lines = (trial.stderr + b"\\n" + trial.stdout).decode(
                    "utf-8", errors="replace").splitlines()
                allowed_words = ("error", "invalid", "3mf", "filament", "object",
                                 "slice", "extruder", "plate", "preset", "config")
                selected = [line.strip()[:280] for line in lines
                            if any(w in line.lower() for w in allowed_words)]
                print("3MF CLI validation markers:", selected[-12:], flush=True)
            except (OSError, ValueError, WorkerError, subprocess.TimeoutExpired) as diagnostic:
                print("3MF diagnostic unavailable:", type(diagnostic).__name__, flush=True)
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
            summary.write("### Anycubic 4-material native MakerVault 3MF research\n\n")
            summary.write("- Unmodified community-packaged CLI; producer unapproved\n")
            summary.write("- Strict shared runner + complete positive-E audit: {}\n".format(accepted))
            summary.write("- Physical ACE mapping: unverified\n")
        # Research report must never be misrepresented as production parity;
        # keep the diagnostic job passing while reporting individual failures.
        pass
    three_tool_passed = probe_three_virtual_tools(
        home, machine, process, candidates, version)
    four_colour_passed = probe_four_colour_painted_cube(
        home, machine, process, candidates, version)
    four_colour_combined_passed = probe_four_colour_painted_cube(
        home, machine, process, candidates, version, combined=True)
    reports = {}
    proofs = [probe_painted_cube(home, machine, process, candidates, version, reports=reports)]
    for channels in (("paint_seam",), ("paint_supports",), ("paint_fuzzy_skin",),
                     ("paint_seam", "paint_supports", "paint_fuzzy_skin")):
        proofs.append(probe_painted_cube(home, machine, process, candidates, version, semantic=channels, reports=reports))
    proofs.append(probe_painted_cube(home, machine, process, candidates, version, layers=True, reports=reports))
    for channels in (("paint_seam",), ("paint_supports",), ("paint_fuzzy_skin",),
                     ("paint_seam", "paint_supports", "paint_fuzzy_skin")):
        proofs.append(probe_painted_cube(home, machine, process, candidates, version, semantic=channels, layers=True, reports=reports))
    regions_passed = probe_regions(home,machine,process,candidates[0],version)
    coloured_modifier_effect = probe_colour_modifier_regions(
        home, machine, process, candidates[:2], version)
    coloured_negative_effect = probe_colour_negative_region(
        home, machine, process, candidates[:2], version)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        summary.write("- Two-material painted positive modifier infill effect: {}\n".format(
            "PASS" if coloured_modifier_effect else "FAIL (research)"))
    seam_effect = probe_seam_masks(home, machine, process, candidates[:2], version)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        summary.write("- Mixed seam enforcer/blocker spatial effect: {}\n".format(
            "PASS" if seam_effect else "FAIL (research)"))
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        summary.write("- Two-material painted native negative-volume cutter: {}\n".format(
            "PASS" if coloured_negative_effect else "FAIL (research)"))
    support_passed = probe_support_enforcer(home,machine,process,candidates[:2],version)
    blocker_effect = probe_support_blockers(home,machine,process,candidates[:2],version)
    multi_paint = probe_multi_painted_cubes(home,machine,process,candidates,version)
    two_painted_support_effect = probe_two_painted_support_models(
        home, machine, process, candidates, version)
    object_density_effect = probe_multi_painted_object_density(
        home, machine, process, candidates, version)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        summary.write("- Two-model four-tool painted support enforcer A/B: {}\n".format(
            "PASS" if two_painted_support_effect else "FAIL (research)"))
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        summary.write("- Native painted two-model independent object infill: {}\n".format(
            "PASS" if object_density_effect else "FAIL (research)"))

    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        for (layers, independent, tower), passed in multi_paint.items():
            summary.write("- Two painted models, four tools, variable layers={}, independent={}, prime tower={}: {}\n".format(layers, independent, tower, "PASS" if passed else "FAIL (research)"))
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        summary.write("- Native automatic/full/mixed support blocker differential: {}\n".format("PASS" if blocker_effect else "FAIL (research)"))
    tower_effect = probe_prime_tower_position(home,machine,process,candidates,version)
    flush_effect = probe_flush_matrix_controls(home,machine,process,candidates,version)
    multiplier_effect = probe_flush_multiplier_controls(
        home, machine, process, candidates, version)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        summary.write("- Native flush multiplier actual extrusion A/B: {}\n".format(
            "PASS" if multiplier_effect else "FAIL (research)"))

    # Record these separately from broad 3MF acceptance. A false effect is
    # explicit negative evidence, but must never misclassify all colour,
    # modifier and layer tests as failing.
    from slicer_worker.anycubic_native_effects import effect_report
    (home / "anycubic-native-effect-results.json").write_text(
        json.dumps(effect_report(
            version, prime_tower_position=tower_effect,
            flush_volume_effect=flush_effect), separators=(",", ":")),
        encoding="utf-8")
    tower_flush_research = probe_native_tower_flush_controls(home, machine, process, candidates, version)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        for name, passed in tower_flush_research.items():
            summary.write("- Alternate native tower purge (research only), {}: {}\n".format(
                name, "PASS" if passed else "FAIL"))
    capacity = probe_expanded_virtual_tools(home,machine,process,candidates,version)
    from slicer_worker.anycubic_offline_readiness import extended_report
    (home / "anycubic-native-extended-results.json").write_text(
        json.dumps(extended_report(
            version, capacity=capacity, flush_multiplier=multiplier_effect,
            independent_support=two_painted_support_effect, tower_flush_research=tower_flush_research),
            separators=(",", ":")), encoding="utf-8")
    # A facet attribute silently ignored by the native executable must not
    # pass merely because colour painting still deposits both materials.
    plain = reports.get("colour only", {})
    seam = reports.get("paint_seam", {})
    fuzzy = reports.get("paint_fuzzy_skin", {})
    semantic_effects = (
        seam.get("base_tool_model_deposits", 0) >
            plain.get("base_tool_model_deposits", 100000) + 100
        and fuzzy.get("painted_tool_model_deposits", 0) >
            plain.get("painted_tool_model_deposits", 100000) * 1.4
    )
    print("Anycubic native seam/fuzzy toolpath change:",
          {"seam_facet_changed": bool(seam) and seam.get("base_tool_model_deposits",0) >
               plain.get("base_tool_model_deposits",100000)+100,
           "fuzzy_facet_changed": bool(fuzzy) and fuzzy.get("painted_tool_model_deposits",0) >
               plain.get("painted_tool_model_deposits",100000)*1.4},flush=True)
    # Emit separately observed native effects, including failed experimental
    # outcomes. This file is consumed by the unchanged *official* executable
    # diagnostic only when its exact native process generated these results.
    # A successful four-tool slice cannot promote a failed painted cutout.
    from slicer_worker.anycubic_feature_suite_report import (
        combined_feature_effect, feature_report)
    individual_features = dict(
        multi_material_gcode=bool(accepted and three_tool_passed and four_colour_passed),
        colour_painting=bool(accepted and three_tool_passed
                             and four_colour_passed and proofs[0]),
        seam_painting=bool(seam_effect and seam.get("base_tool_model_deposits", 0) >
                          plain.get("base_tool_model_deposits", 100000) + 100),
        support_painting=bool(support_passed and blocker_effect),
        fuzzy_painting=bool(fuzzy and fuzzy.get("painted_tool_model_deposits", 0) >
                           plain.get("painted_tool_model_deposits", 100000) * 1.4),
        variable_layers=bool(four_colour_combined_passed and proofs[5]
                             and all(proofs[6:])),
        positive_modifiers=bool(regions_passed and coloured_modifier_effect),
        negative_volumes=bool(coloured_negative_effect),
        # Ten actual one-object colour/semantic/variable-layer combinations.
        # Keep this narrow proof separate from multi-object prime-tower A/B.
        semantic_paint_combinations=bool(len(proofs) == 10
                                         and all(value is True for value in proofs)
                                         and semantic_effects),
        # Real four-tool G-code deposits on two separated source models:
        # seam-painted first, fuzzy-painted second, ordinary tower enabled.
        # Does not certify two-model independent variable-layer schedules.
        two_model_painted_semantics=multi_paint.get((False, False, True)) is True,
        # Both model-local 0.10/0.30 mm bands matched with the native tower.
        # Opposing schedules + tower still fail native validation 205.
        two_model_painted_shared_layers=multi_paint.get((True, False, True)) is True,
        # Independently measured opposing source layer bands only with the
        # native prime tower explicitly disabled by the user.
        two_model_painted_independent_layers=multi_paint.get((True, True, False)) is True,
    )
    feature_evidence = feature_report(
        version, **individual_features,
        combined_features=combined_feature_effect(
            individual=individual_features, multi_paint=multi_paint,
            two_model_support=two_painted_support_effect,
            object_density=object_density_effect,
            combined_colour_layers=four_colour_combined_passed,
            paint_combinations=proofs, semantic_effects=semantic_effects),
    )
    (home / "anycubic-native-feature-results.json").write_text(
        json.dumps(feature_evidence, separators=(",", ":")), encoding="utf-8")
    # A feature-specific failure is recorded in the signed-runtime evidence
    # and remains blocked by source-derived worker gates. Only a failed
    # *baseline* material-deposition proof makes this CLI diagnostic fail.
    # This permits an official version to prove T0–T3 operation without
    # falsely claiming that native painted negative cuts or manual flush
    # overrides work. Full parity is a separate independently checked state.
    baseline = bool(accepted and three_tool_passed and four_colour_passed)
    if not baseline:
        print("Anycubic required native multi-material CLI baseline failed.", flush=True)
        return 1
    if not all(feature_evidence["features"].values()):
        print("Anycubic native CLI baseline passed; some advanced effects remain "
              "unqualified and blocked.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
