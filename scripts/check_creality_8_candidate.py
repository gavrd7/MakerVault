"""Offline Creality 8.0 candidate smoke; never modifies the reviewed registry."""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from check_creality_plain_plate import box, load_profiles, LAYOUT, verify_gcode
from core.slicer_creality_plate import build_creality_plain_native_project
from core import slicer_creality_qualification as qualification
from slicer_worker.headless_env import slicing_environment
from core.slicer_creality_qualification import is_expanded_creality_version
from slicer_worker.creality_runner import run_creality

def check_candidate_project(binary, model, size, resources):
    # Candidate-only process: enable fixture construction for an exact binary.
    # This never changes the deployed registry or worker validator; the
    # direct CLI invocation below deliberately measures native acceptance only.
    machine, process, filament = load_profiles(resources / "Creality", model)
    process.update(wall_loops="5", layer_height="0.24", exclude_object="0", gcode_label_objects="0")
    filament.update(name="MakerVault acceptance PLA - Custom", nozzle_temperature=["214"],
                    nozzle_temperature_initial_layer=["213"], filament_colour=["#123456"])
    for profile in (machine, process, filament):
        profile.pop("different_settings_to_system", None)
    rows = [({"asset_id": str(i), "x_mm": x, "y_mm": y, "rotation_deg": a,
              "scale_percent": 100}, box(w, d))
            for i, (x, y, a, w, d) in enumerate(LAYOUT, 1)]
    before = dict(qualification._REVIEWED_RELEASES)
    try:
        qualification._REVIEWED_RELEASES["8.0.0"] = (
            qualification._STOCK_73, (qualification.ReviewedCrealityAsset(
                "7764", "d947e33e993612fef1957eb62c30df22ebff8a9bc48808b9c6901a203fb987a4",
                "b5038d0cdf458dfb847f210cae8c8d957999c4454c50991da62bd4aad1ee29d4",
                "3676f37102798ccce0e3799909691dea8961f91b7db95e41271a2fdbe1810b1d"),))
        project = build_creality_plain_native_project(
            rows, printer=json.dumps(machine).encode(), filament=json.dumps(filament).encode(),
            process=json.dumps(process).encode(), version="8.0.0", bed_width=size, bed_depth=size)
    finally:
        qualification._REVIEWED_RELEASES.clear()
        qualification._REVIEWED_RELEASES.update(before)
    with TemporaryDirectory(prefix="creality-candidate-project-") as directory:
        root = Path(directory)
        model_path = root / "input.3mf"
        model_path.write_bytes(project)
        out = root / "output"
        completed = subprocess.run(
            [str(binary), "--cli", "--slice", "0", "--outputdir", str(out),
             "--need-gcode-file", str(model_path)], cwd=root, env=slicing_environment(root),
            capture_output=True, timeout=120)
        if completed.returncode:
            raise RuntimeError(f"Candidate direct project CLI exited {completed.returncode}.")
        results = list(out.rglob("*.gcode"))
        if len(results) != 1:
            raise RuntimeError("Expected one candidate G-code output.")
        raw = results[0].read_bytes()
        verify_gcode(raw, size)
        print(f"Creality 8.0.0.7764 {model}: direct CLI seven positioned models {len(raw)} bytes")


def main(binary):
    if is_expanded_creality_version("8.0.0"):
        raise RuntimeError("Candidate unexpectedly present in production qualification matrix.")
    resources = binary.parent / "resources/profiles"
    index = resources / "Creality.json"
    if hashlib.sha256(index.read_bytes()).hexdigest() != "26e7378888a4b294cb6c72da84f8b91ed56ef9d28d400fb7b0e74b7525f631b4":
        raise RuntimeError("Unexpected bundled candidate profile index.")
    for model in ("K1", "K2"):
        machine, process, filament = load_profiles(resources / "Creality", model)
        with TemporaryDirectory(prefix="creality-candidate-") as directory:
            root = Path(directory)
            (root / "input.stl").write_bytes(box(20, 20, 5))
            for name, value in (("printer", machine), ("process", process), ("filament", filament)):
                (root / (name + ".json")).write_text(json.dumps(value), encoding="utf-8")
            result = run_creality(binary, root)
            raw = Path(result["gcode_path"]).read_bytes()
            if len(raw) < 1000 or b"G1 " not in raw or b";" not in raw:
                raise RuntimeError("Candidate did not return usable G-code.")
            print(f"Creality 8.0.0.7764 {model}: baseline STL output {len(raw)} bytes")
        check_candidate_project(binary, model, 220 if model == "K1" else 260, resources)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    main(parser.parse_args().binary.resolve(strict=True))
