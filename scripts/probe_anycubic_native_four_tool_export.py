"""Native Anycubic exporter experiment: four STL tools -> vendor 3MF -> G-code.

This is a diagnostic against the checksum-pinned *community repackaging* and
does not enable native 3MF imports in production. It tests whether Anycubic
accepts its own vendor 3MF format with per-object tool assignments.
"""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import zipfile
from xml.etree import ElementTree as ET

from slicer_worker.anycubic_material_audit import audit_kobra_x_four_object_deposition

from probe_anycubic_kobra_x_slice import find_exact, resolved_preset
from slicer_worker.material_gcode_audit import verify_multi_material_output
from slicer_worker.runner import WorkerError


def probe_native_layout_variants(output, work, command, env):
    """Use only locally exported fixtures; preserve all vendor metadata by default."""
    ns = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
    prod = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"
    ET.register_namespace("", ns[1:-1])
    ET.register_namespace("p", prod)
    with zipfile.ZipFile(output) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    model_name = "3D/3dmodel.model"
    config_name = "Metadata/model_settings.config"
    config = ET.fromstring(members[config_name])
    model = ET.fromstring(members[model_name])
    # Do not assume export order equals logical tool order.
    assignments = {}
    for obj in config.findall("object"):
        tool = obj.find("metadata[@key='extruder']")
        if tool is not None:
            assignments[obj.get("id")] = int(tool.get("value"))
    items = model.findall("./" + ns + "build/" + ns + "item")
    print("Vendor object/tool mapping:", assignments, flush=True)
    print("Vendor plate metadata:", [(n.get("key"), n.get("value"))
          for n in config.findall("./plate/metadata")], flush=True)
    print("Vendor build transforms:", [(n.get("objectid"), n.get("transform"))
          for n in items], flush=True)
    for name in ("Metadata/project_settings.config", "Metadata/slice_info.config"):
        print("Vendor sidecar", name, "bytes:", len(members.get(name, b"")), flush=True)
    variants = {"fixed-arrangement-control": members}
    project = json.loads(members["Metadata/project_settings.config"])
    # Source-reviewed CLI dereferences these before applying --load-settings.
    # Keep diagnostics to named config fields, not arbitrary native G-code.
    essential = ("printer_settings_id", "print_settings_id", "filament_settings_id",
                 "printer_model", "printable_height", "printable_area",
                 "bed_exclude_area", "inherits_group", "different_settings_to_system",
                 "upward_compatible_machine", "print_compatible_printers",
                 "filament_colour", "filament_type", "filament_diameter",
                 "filament_ids", "filament_self_index", "filament_extruder_variant",
                 "nozzle_diameter", "printer_technology", "version",
                 "filament_map", "filament_map_mode")
    print("Native project selected keys:", {key: project[key] for key in essential
          if key in project}, flush=True)
    # Replace only the project sidecar with a bounded source-derived subset
    # to determine which settings must precede the ordinary CLI overrides.
    minimal = {key: project[key] for key in essential if key in project}
    variants["minimal-project-settings"] = {
        **members, "Metadata/project_settings.config": json.dumps(minimal).encode()}

    if len(items) == 4 and sorted(assignments.values()) == [1, 2, 3, 4]:
        for item in items:
            tool = assignments[item.get("objectid")]
            transform = item.get("transform").split()
            transform[9:11] = [str((65, 105, 145, 185)[tool - 1]), "100"]
            item.set("transform", " ".join(transform))
        # ElementTree drops unused namespace declarations; preserve the
        # vendor application namespace named inside the metadata keys.
        model.set("xmlns:BambuStudio", "http://schemas.bambulab.com/package/2021")
        placed = {**members, model_name: ET.tostring(model, encoding="utf-8", xml_declaration=True)}
        variants["fixed-source-positions"] = placed
        variants["fixed-minimal-project-settings"] = {
            **placed, "Metadata/project_settings.config": json.dumps(minimal).encode()}
        # Test each sidecar independently to identify the minimal safe format.
        # Never use these altered archives in production.
        for name in ("Metadata/project_settings.config", "Metadata/slice_info.config"):
            variants["without-" + Path(name).stem] = {
                key: value for key, value in placed.items() if key != name}
    for label, parts in variants.items():
        target = work / (label + ".3mf")
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data in parts.items():
                archive.writestr(name, data)
        out = work / label
        args = list(command)
        args[1] = str(target)
        args[-1] = str(out)
        args += ["--arrange", "0"]
        result = subprocess.run(args, cwd=work, env=env, check=False,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, timeout=100)
        files = sorted(out.glob("*.gcode"))
        print("Native layout variant:", label, "exit:", result.returncode,
              "G-code files:", len(files), flush=True)
        if result.returncode == 0 and len(files) == 1:
            try:
                raw = files[0].read_bytes()
                moving = verify_multi_material_output(raw, {0, 1, 2, 3})
                print("Native layout variant moving extrusion:", label, moving, flush=True)
                if label not in ("fixed-arrangement-control", "minimal-project-settings"):
                    audit = audit_kobra_x_four_object_deposition(raw)
                    print("Native layout variant source-local deposits:", label,
                          audit["model_tool_positive_moves"], flush=True)
            except WorkerError as exc:
                print("Native layout variant audit rejected:", label, str(exc)[:200], flush=True)


def main():
    base=Path.cwd()
    native=base/"squashfs-root/AppRun"
    vendor=base/"squashfs-root/resources/profiles/Anycubic"
    machine=find_exact(vendor,"machine","Anycubic Kobra X 0.4 nozzle")
    process=find_exact(vendor,"process","Anycubic Kobra X 0.4 nozzle")
    filaments=sorted((p for p in (vendor/"filament").glob("*.json")
                      if "PLA" in p.stem.upper() and
                      "@Anycubic Kobra X 0.4 nozzle" in p.stem),
                     key=lambda p:p.name)[:4]
    if len(filaments)!=4:
        print("Not enough native Kobra X PLA presets for this test",flush=True)
        return 0
    stl=Path(os.environ["GITHUB_WORKSPACE"])/"slicer_worker/fixtures/tetrahedron.stl"
    with tempfile.TemporaryDirectory(prefix="anycubic-native-3mf-") as tmp:
        work=Path(tmp)
        presets=[]
        for index,preset in enumerate((process,machine,*filaments)):
            file=work/("setting-"+str(index)+".json")
            file.write_text(json.dumps(resolved_preset(preset),ensure_ascii=False))
            presets.append(file)
        output=work/"four-material-native.3mf"
        materials=";".join(str(p) for p in presets[2:])
        env=os.environ.copy()
        env.update({"HOME":str(work),"XDG_CONFIG_HOME":str(work/"config"),
                    "XDG_CACHE_HOME":str(work/"cache"),"QT_QPA_PLATFORM":"offscreen",
                    "QT_OPENGL":"software","LIBGL_ALWAYS_SOFTWARE":"1","LC_ALL":"C"})
        args=[str(native),*[str(stl)]*4,
              "--load-settings",str(presets[0])+";"+str(presets[1]),
              "--load-filaments",materials,
              "--load-filament-ids","1,2,3,4","--allow-multicolor-oneplate",
              "--arrange","1","--ensure-on-bed",
              "--export-3mf",str(output)]
        try:
            export=subprocess.run(args,cwd=work,env=env,check=False,
                                  stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE,timeout=120)
            print("Native four-tool 3MF export exit:",export.returncode,flush=True)
            exists=output.is_file() and output.stat().st_size>1024
            print("Native four-tool 3MF output exists:",exists,flush=True)
            if not exists:
                snippets=(export.stdout+b"\n"+export.stderr).decode("utf-8","replace")
                print("Export diagnostic markers:",
                      [line[:180] for line in snippets.splitlines()
                       if any(q in line.lower() for q in ("error","3mf","invalid"))][-8:],
                      flush=True)
                return 0
            with zipfile.ZipFile(output) as archive:
                print("Native four-tool archive members:",archive.namelist()[:20],flush=True)
            outdir=work/"sliced"
            command=[str(native),str(output),
                     "--load-settings",str(presets[0])+";"+str(presets[1]),
                     "--load-filaments",materials,"--allow-multicolor-oneplate",
                     "--slice","0","--ensure-on-bed","--outputdir",str(outdir)]
            sliced=subprocess.run(command,cwd=work,env=env,check=False,
                                  stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE,timeout=140)
            files=sorted(outdir.glob("*.gcode")) if outdir.exists() else []
            print("Vendor project reimport/slice exit:",sliced.returncode,flush=True)
            print("Vendor project G-code count:",len(files),flush=True)
            if sliced.returncode==0 and len(files)==1:
                gcode=files[0].read_bytes()
                try:
                    passed=verify_multi_material_output(gcode,{0,1,2,3})
                except WorkerError:
                    passed=False
                print("Vendor-native 3MF four-tool real moving extrusion:",passed,flush=True)
                print("Vendor-native 3MF G-code bytes:",len(gcode),flush=True)
                if passed:
                    probe_native_layout_variants(output, work, command, env)
            else:
                messages=(sliced.stdout+b"\n"+sliced.stderr).decode("utf-8","replace")
                print("Native 3MF reimport markers:",
                      [line[:180] for line in messages.splitlines()
                       if any(q in line.lower() for q in ("error","3mf","invalid","filament"))][-10:],
                      flush=True)
        except (OSError,subprocess.TimeoutExpired,zipfile.BadZipFile) as exc:
            print("Native four-tool 3MF experiment unavailable:",
                  type(exc).__name__,flush=True)
    return 0


if __name__=="__main__":
    raise SystemExit(main())
