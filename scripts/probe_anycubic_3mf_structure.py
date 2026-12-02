"""Compare vendor-generated Anycubic 3MF structure to MakerVault's minimal project.

Diagnostic-only: no runtime activation or project import from arbitrary hosts.
Export is authored exclusively from MakerVault's fixed tetrahedron fixture.
"""
import os
from pathlib import Path
import subprocess
import tempfile
import zipfile
from xml.etree import ElementTree as ET

from probe_anycubic_kobra_x_slice import find_exact, resolved_preset
from probe_anycubic_kobra_x_3mf import project_four_tools

def summary(path):
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        model = next((n for n in names if n.endswith("3dmodel.model")), None)
        if not model: return {"entries":names[:30],"model":"missing"}
        root = ET.fromstring(z.read(model))
        ns = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
        build = root.find(ns + "build")
        resources = root.find(ns + "resources")
        return {
            "entries":names[:35], "model_bytes":len(z.read(model)),
            "model_attrs":dict(root.attrib),
            "meta_tags":[(x.tag,dict(x.attrib)) for x in list(root) if x.tag.endswith("metadata")][:12],
            "build_items":len(build) if build is not None else -1,
            "resources":len(resources) if resources is not None else -1,
        }

def main():
    root=Path.cwd()
    binary=root/"squashfs-root/AppRun"
    model=Path(os.environ["GITHUB_WORKSPACE"])/"slicer_worker/fixtures/tetrahedron.stl"
    vendor=root/"squashfs-root/resources/profiles/Anycubic"
    machine=find_exact(vendor,"machine","Anycubic Kobra X 0.4 nozzle")
    process=find_exact(vendor,"process","Anycubic Kobra X 0.4 nozzle")
    filament=find_exact(vendor,"filament","Anycubic Kobra X 0.4 nozzle")
    with tempfile.TemporaryDirectory(prefix="anycubic-3mf-layout-") as temp:
        work=Path(temp)
        paths=[]
        for index,profile in enumerate((process,machine,filament)):
            target=work/("profile-%s.json"%index)
            import json
            target.write_text(json.dumps(resolved_preset(profile),ensure_ascii=False))
            paths.append(target)
        output=work/"vendor-export.3mf"
        command=[
            str(binary),str(model),"--load-settings",
            str(paths[0])+";"+str(paths[1]),
            "--load-filaments",str(paths[2]),"--export-3mf",str(output),
        ]
        env=os.environ.copy()
        env.update({"QT_QPA_PLATFORM":"offscreen","QT_OPENGL":"software",
                    "LIBGL_ALWAYS_SOFTWARE":"1","HOME":str(work),
                    "XDG_CONFIG_HOME":str(work/"config"),"LC_ALL":"C"})
        try:
            proc=subprocess.run(command,cwd=work,env=env,timeout=75,check=False,
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            print("Native 3MF export timeout",flush=True)
            return 0
        print("Vendor 3MF export exit:",proc.returncode,flush=True)
        print("Vendor 3MF export exists:",output.is_file(),flush=True)
        authored=work/"makervault.3mf"
        authored.write_bytes(project_four_tools())
        print("MakerVault generated 3MF structure:",summary(authored),flush=True)
        if output.is_file() and output.stat().st_size<=32*1024*1024:
            try:
                print("Vendor-generated 3MF structure:",summary(output),flush=True)
                with zipfile.ZipFile(output) as archive:
                    # These documents are authored solely from our own fixed
                    # tetrahedron fixture in isolated CI, not user projects.
                    for filename in ("3D/3dmodel.model",
                                     "3D/_rels/3dmodel.model.rels",
                                     "Metadata/model_settings.config",
                                     "3D/Objects/tetrahedron.stl_1.model"):
                        if filename in archive.namelist():
                            raw = archive.read(filename)
                            print("Native 3MF reference", filename,
                                  raw[:3200].decode("utf-8", errors="replace"),
                                  flush=True)
                args=[str(binary),str(output),"--load-settings",
                      str(paths[0])+";"+str(paths[1]),
                      "--load-filaments",str(paths[2]),
                      "--slice","0","--arrange","1","--ensure-on-bed",
                      "--outputdir",str(work/"sliced")]
                proc2=subprocess.run(args,cwd=work,env=env,timeout=120,check=False,
                    stdout=subprocess.PIPE,stderr=subprocess.PIPE,stdin=subprocess.DEVNULL)
                print("Vendor-generated single-material 3MF reimport/slice exit:",
                      proc2.returncode,flush=True)
                print("Vendor 3MF reimport G-code present:",
                      any(p.stat().st_size>1000 for p in (work/"sliced").glob("*.gcode"))
                      if (work/"sliced").exists() else False,flush=True)
            except (zipfile.BadZipFile,ValueError,ET.ParseError) as exc:
                print("Vendor export inspection problem:",type(exc).__name__,flush=True)
        else:
            markers=[line[:180] for line in
                 (proc.stdout+b"\n"+proc.stderr).decode("utf-8","replace").splitlines()
                 if any(w in line.lower() for w in ("error","export","3mf","invalid"))]
            print("Native export markers:",markers[-10:],flush=True)
    return 0

if __name__=="__main__":
    raise SystemExit(main())
