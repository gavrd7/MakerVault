"""Isolated qualification of signed Prusa 3.0 beta; never installs or activates an engine."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import subprocess

from slicer_worker.prusa_flatpak_native_acceptance import _cube
from slicer_worker.prusa_gcode_audit import audit_prusa_positive_e
from slicer_worker.prusa3_stock_profiles import run_stock_slice

STAGED_REVIEW = os.environ.get("PRUSA3_STAGE_REVIEW") == "1"
ROOT = Path("/opt/engine-store/versions/prusaslicer/3.0.0-beta1" if STAGED_REVIEW else "/candidate")
WORK = Path("/work")
APP = ROOT / "app"
RUNTIME = ROOT / "runtime"
BINARY = APP / "bin/slic3r-app-launcher"
DATA = WORK / "profile-data"

def run(*args):
    loaders = sorted(p for p in RUNTIME.rglob("ld-linux-x86-64.so.2")
                     if p.is_file() and not p.is_symlink())
    assert loaders
    loader = loaders[0]
    if os.environ.get("PRUSA3_RELOCATABLE_BUILD") == "1":
        copied = APP / "bin/ld-linux-x86-64.so.2"
        assert copied.is_file() and not copied.is_symlink()
        assert hashlib.sha256(copied.read_bytes()).digest() == hashlib.sha256(loader.read_bytes()).digest()
        loader = copied
    paths = [RUNTIME / "lib", RUNTIME / "lib/x86_64-linux-gnu",
             RUNTIME / "lib64", APP / "lib", APP / "lib64"]
    cmd = [str(loader), "--library-path", ":".join(map(str, paths)), str(BINARY),
           *map(str,args)]
    if STAGED_REVIEW:
        from slicer_worker.engine_registry import configured_engines
        from slicer_worker.prusa3_candidate_identity import CandidateReceipt
        from slicer_worker.prusa3_candidate_staging import reviewed_prusa3_exec_prefix
        selected = configured_engines()["prusaslicer"]
        assert selected["binary"] == BINARY and selected["version"] == "3.0.0-beta1"
        receipt = CandidateReceipt.parse({"archive_sha256":"6213d07863a19821557e734b7a17a1fed7d82037f191258782ca30d48f8aa82a","archive_size":551512942,"binary_sha256":"c5fbf870c5f3d2af5d395681ad0344eacc2b366b521a646474852104e460205e","loader_sha256":"87019dc07e5a5de97f4a39872e5168698605b5c6c38dff8210983ca910a259c4","recipe_commit":"5bc156ff320708c09ec622edd8c48527050b9aa6","recipe_patch_sha256":"63f8687422653e865db84b55bc5a8ea029e6dca7a21a17f2b37e6fca266f3578","runtime_commit":"18d6cb3c63a9e3578f1ae8607f67c8889bce00df7d7b57b60b282a9947a3bc1a","sdk_commit":"a85a0c893626c65b93e03268a8e869fc179315687d179f8d6807660f1cadc23f","source_commit":"e45e1e9d08781ef3aac1bfaed6af4be1e14b23fb","version":"3.0.0-beta1"})
        cmd = [*reviewed_prusa3_exec_prefix(BINARY, receipt, approved_digest="6213d07863a19821557e734b7a17a1fed7d82037f191258782ca30d48f8aa82a"), *map(str,args)]
    if os.environ.get('PRUSA3_DIAGNOSTIC_PROOT') == '1':
        # Candidate only: path mapping is not a security boundary; the
        # container remains networkless, read-only and cap-drop ALL.
        cmd = ['/usr/bin/proot', '-b', '/candidate/app:/app', *cmd]
    env={"HOME": "/work", "TMPDIR": "/tmp",
        "XDG_RUNTIME_DIR":str(WORK / ".runtime"), "LANG":"C.UTF-8", "LC_ALL":"C.UTF-8",
        "PATH":"/usr/bin:/bin"}
    if os.environ.get("PRUSA3_DIAGNOSTIC_PROOT") == "1":
        scratch = WORK / ".proot"
        scratch.mkdir(mode=0o700, exist_ok=True)
        env["PROOT_TMP_DIR"] = str(scratch)
        env["TMPDIR"] = str(scratch)
        if args == ("--version",):
            for checked in (Path("/tmp"), scratch):
                print("PRoot scratch", checked, "noexec", bool(os.statvfs(checked).f_flag & os.ST_NOEXEC), flush=True)
            sanity = subprocess.run(["/usr/bin/proot", "-b", "/candidate/app:/app", "/usr/bin/true"], cwd=WORK, env=env, capture_output=True, text=True, timeout=30)
            print("PRoot ordinary true", sanity.returncode, sanity.stderr[-1000:], flush=True)
    result = subprocess.run(cmd, cwd=WORK, env=env, capture_output=True, text=True, timeout=180)
    print("CLI", args, "exit", result.returncode, result.stdout[-1200:], result.stderr[-3000:], flush=True)
    result.check_returncode()
    return result.stdout + result.stderr

def names(rows):
    return [x for x in rows if isinstance(x,str) and x and len(x)<300 and "," not in x]

def read_json(path):
    assert path.is_file() and 0 < path.stat().st_size < 20*1024*1024, path
    return json.loads(path.read_text())

def main():
    assert BINARY.is_file() and not BINARY.is_symlink()
    assert not (APP/"bin/prusa-slicer").exists()
    assert "3.0.0-beta1" in run("--version")
    print("Beta ELF SHA256:",hashlib.sha256(BINARY.read_bytes()).hexdigest(), flush=True)
    (WORK / ".runtime").mkdir(mode=0o700)
    DATA.mkdir()
    model_file=WORK/"printers.json"
    run("--datadir",DATA,"--query-printer-models","--output",model_file)
    models=read_json(model_file)["printer_models"]
    candidates=[p["name"] for m in models if m["technology"]=="FFF"
                for v in m.get("variants",[]) for p in v.get("printer_profiles",[])
                if p.get("extruders_cnt")==1 and "MK4S" in p["name"] and "0.4" in p["name"]]
    print("MK4S candidates",candidates,flush=True)
    assert candidates,"No eligible stock MK4S 0.4mm profiles"
    printer=sorted(candidates,key=lambda x:("HF" in x or "HF" in x.upper(),len(x),x))[0]
    profiles=WORK/"profiles.json"
    run("--datadir",DATA,"--query-print-tool-filament-profiles","--printer-profile",printer,"--output",profiles)
    options=read_json(profiles)["print_profiles"]
    selected=None
    for process in options:
        tools=names(process["tool_print_profiles"])
        materials=names(process["filament_profiles"])
        if process["name"] == "0.20mm STRUCTURAL @MK4S 0.4" and tools and "Prusament PLA @MK4S 0.4" in materials:
            selected=(process["name"],tools[0],"Prusament PLA @MK4S 0.4")
            break
    assert selected,"No eligible stock 0.20mm process/tool/Prusament PLA combination"
    process,tool,material=selected
    print("Stock profile selection",printer,process,tool,material,flush=True)
    incoming=WORK/"input.stl"; incoming.write_bytes(_cube())
    saved=WORK/"stock.json"
    request={"version":"3.0.0-beta1","printer":printer,"process":process,"tool":tool,"material":material,
             "controls":{"layer_height":0.24,"perimeters":3,"fill_density":20}}
    result=run_stock_slice(run,WORK,read_json(model_file),read_json(profiles),request)
    config=read_json(saved)
    assert isinstance(config,dict) and set(config)=={"configuration","preset"}
    def describe(value, path=(), depth=0):
        if isinstance(value,dict):
            if depth<3:
                print("JSON keys", ".".join(path), sorted(value), flush=True)
            for key,item in value.items():
                if key in {"layer_height","nozzle_diameter","filament_diameter","filament_type","temperature","perimeters","fill_density","binary_gcode","printer_model"}:
                    print("JSON selected option", ".".join((*path,key)), type(item).__name__, str(item)[:300], flush=True)
                if depth<12:
                    describe(item,(*path,key),depth+1)
        elif isinstance(value,list) and depth<12:
            for idx,item in enumerate(value[:10]):
                describe(item,(*path,str(idx)),depth+1)
    describe(config)
    print("Native JSON top-level keys",sorted(config),flush=True)
    print("Native JSON SHA256",hashlib.sha256(saved.read_bytes()).hexdigest(),flush=True)
    assert result.is_file() and 0<result.stat().st_size<64*1024*1024
    raw=result.read_bytes()
    counts=audit_prusa_positive_e(raw)
    assert counts["positive_e_moves"]>=20, counts
    print("Qualified beta signed stock JSON extrusion", counts,flush=True)
    # Deliberately prove INI isn't silently accepted: no output from bad input.
    bad=WORK/"legacy.ini"; bad.write_text("layer_height = 0.2\n")
    refused=WORK/"legacy.gcode"
    try:
        run("--datadir",DATA,"--load",bad,"--export-gcode","--output",refused,incoming)
    except subprocess.CalledProcessError:
        assert not refused.exists()
    else:
        raise AssertionError("Legacy INI unexpectedly returned success")
if __name__=="__main__":
    main()
