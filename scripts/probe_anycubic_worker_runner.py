"""Real native Anycubic CLI through MakerVault's existing Orca worker runner.

Diagnostic-only: executable comes from the caller-selected staging runtime.
The official probe stages an unchanged checksum-verified vendor DEB; no
community binary qualifies the installer or approves printer submission.
"""
import json
import os
from pathlib import Path
import tempfile

from probe_anycubic_kobra_x_slice import find_exact, resolved_preset
from slicer_worker.orca_runner import run_orca
from slicer_worker.anycubic_single_material_audit import verify_single_material_deposition
from slicer_worker.runner import WorkerError


def main():
    root = Path.cwd()
    vendor = root / "squashfs-root/resources/profiles/Anycubic"
    model = "Anycubic Kobra X 0.4 nozzle"
    native = [
        find_exact(vendor, "machine", model),
        find_exact(vendor, "filament", model),
        find_exact(vendor, "process", model),
    ]
    with tempfile.TemporaryDirectory(prefix="anycubic-worker-") as directory:
        work = Path(directory)
        original_stl = Path(os.environ["GITHUB_WORKSPACE"]) / "slicer_worker/fixtures/tetrahedron.stl"
        (work / "input.stl").write_bytes(original_stl.read_bytes())
        for name, source in zip(("printer", "filament", "process"), native):
            resolved = resolved_preset(source)
            (work / (name + ".json")).write_text(
                json.dumps(resolved, ensure_ascii=False), encoding="utf-8")
        try:
            receipt = run_orca(
                root / "squashfs-root/AppRun", work,
                timeout_seconds=150, native_family="anycubic")
            output = (work / "output.gcode").read_bytes()
            proof = verify_single_material_deposition(output)
            valid = receipt.get("status") == "completed" and len(output) > 1024
            print("MakerVault native runner status:", receipt["status"], flush=True)
            print("Generated output bytes:", len(output), flush=True)
            print("Actual positive-E XY deposition:", proof, flush=True)
            print("Validated native G-code:", valid, flush=True)
        except (OSError, ValueError, WorkerError) as exc:
            outdir = work / "orca-output"
            if outdir.is_dir():
                # Only bounded leaf names/sizes are diagnostics; no G-code,
                # application stdout, profile values or file contents leak.
                entries = sorted((p.name[:90], p.stat().st_size if p.is_file() else -1)
                                 for p in list(outdir.iterdir())[:12])
                print("Anycubic native output layout:", entries, flush=True)
            print("MakerVault runner integration issue:", type(exc).__name__,
                  str(exc)[:200], flush=True)
            valid = False
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
            summary.write("### Anycubic native through shared MakerVault runner\n\n")
            summary.write("- Strict native runner accepted single STL: {}\n".format(valid))
            summary.write("- Production worker authorization: **not granted**\n")
        return 0 if valid else 1


if __name__ == "__main__":
    raise SystemExit(main())
