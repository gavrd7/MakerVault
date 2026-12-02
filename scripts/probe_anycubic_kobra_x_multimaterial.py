"""Diagnostic-only four-material Kobra X native CLI experiment.

The community-packaged executable is deliberately NOT approved for MakerVault
runtime installation. This fixture measures native tool switching and generated
G-code; it never sends commands to a printer or equates tools to ACE feeder slots.
"""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from probe_anycubic_kobra_x_slice import find_exact, resolved_preset
from slicer_worker.material_gcode_audit import verify_multi_material_output
from slicer_worker.runner import WorkerError

def main():
    root = Path.cwd()
    vendor = root / "squashfs-root/resources/profiles/Anycubic"
    machine = find_exact(vendor, "machine", "Anycubic Kobra X 0.4 nozzle")
    process = find_exact(vendor, "process", "Anycubic Kobra X 0.4 nozzle")
    # Select four distinct native Kobra X PLA-family candidates. This is
    # a CLI routing test, not a claim that their mix is print-safe.
    candidates = sorted((p for p in (vendor / "filament").glob("*.json")
                         if "@Anycubic Kobra X 0.4 nozzle" in p.stem
                         and re.search(r"(?i)\bPLA", p.stem)), key=lambda p:p.name)
    print("Kobra X PLA candidate count:", len(candidates), flush=True)
    if len(candidates) < 4:
        print("Four-material routing not testable with bundled PLA presets.", flush=True)
        return 0
    chosen = candidates[:4]
    with tempfile.TemporaryDirectory(prefix="anycubic-four-material-") as temp:
        work = Path(temp)
        native = []
        for index, source in enumerate([machine, process, *chosen]):
            target = work / ("preset-%d.json" % index)
            target.write_text(json.dumps(resolved_preset(source), ensure_ascii=False),
                              encoding="utf-8")
            native.append(target)
        model = (Path(os.environ["GITHUB_WORKSPACE"]) /
                 "slicer_worker/fixtures/tetrahedron.stl")
        command = [
            "xvfb-run", "-a", str(root / "squashfs-root/AppRun"),
            *([str(model)] * 4),
            "--load-settings", str(native[1]) + ";" + str(native[0]),
            "--load-filaments", ";".join(map(str, native[2:])),
            "--load-filament-ids", "1,2,3,4",
            "--allow-multicolor-oneplate",
            "--arrange", "1", "--ensure-on-bed", "--slice", "0",
            "--outputdir", str(work),
        ]
        env = os.environ.copy()
        env.update({"HOME": str(work), "XDG_CONFIG_HOME": str(work / "config"),
                    "XDG_CACHE_HOME": str(work / "cache"), "LC_ALL": "C"})
        try:
            process_result = subprocess.run(
                command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=160, stdin=subprocess.DEVNULL, env=env, check=False)
        except subprocess.TimeoutExpired:
            print("Four-material native CLI timed out.", flush=True)
            return 0
        print("Four-material CLI exit:", process_result.returncode, flush=True)
        print(process_result.stdout[-8000:].decode("utf-8", errors="replace"), flush=True)
        outputs = sorted(work.rglob("*.gcode"))
        gcode = b"".join(p.read_bytes() for p in outputs if p.stat().st_size < 64 * 1024 * 1024)
        # Some firmware dialects use vendor-specific material commands; we
        # report *only* observed T codes and do not infer ACE slot IDs.
        codes = sorted({int(n) for n in re.findall(rb"(?m)^T(\d+)\b", gcode)})
        print("Four-material native output bytes:", len(gcode), flush=True)
        print("Observed native T codes:", codes, flush=True)
        try:
            deposited = verify_multi_material_output(gcode, {0, 1, 2, 3})
        except WorkerError as exc:
            deposited = False
            print("Four-material moving-extrusion audit failed:", str(exc), flush=True)
        print("Four-material moving-extrusion audit:", deposited, flush=True)
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
            summary.write("### Anycubic four-material native CLI research (unapproved binary)\n\n")
            summary.write("- Native CLI exit: {}\n".format(process_result.returncode))
            summary.write("- G-code bytes: {}\n".format(len(gcode)))
            summary.write("- Observed T codes: {}\n".format(codes))
            summary.write("- Actual positive-E XY extrusion by all four tools: {}\n".format(deposited))
            summary.write("- Physical ACE routing: **unverified**\n")
        # Do not gate regular code CI on an unqualified material experiment.
        return 0

if __name__ == "__main__":
    raise SystemExit(main())
