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

from probe_anycubic_kobra_x_slice import find_exact, resolved_preset
from slicer_worker.material_gcode_audit import verify_multi_material_output
from slicer_worker.runner import WorkerError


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
