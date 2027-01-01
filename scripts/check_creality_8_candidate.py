"""Offline Creality 8.0 candidate smoke; never modifies the reviewed registry."""
import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from check_creality_plain_plate import box, load_profiles, LAYOUT, verify_gcode
from core.slicer_creality_plate import build_creality_plain_native_project
from core.slicer_creality_qualification import is_expanded_creality_version
from slicer_worker.creality_runner import run_creality

def check_candidate_project(binary, model, size, resources):
    # Candidate-only project construction. The direct CLI invocation below
    # measures native acceptance without modifying any application gate.
    machine, process, filament = load_profiles(resources / "Creality", model)
    process.update(wall_loops="5", layer_height="0.24", exclude_object="0", gcode_label_objects="0")
    filament.update(name="MakerVault acceptance PLA - Custom", nozzle_temperature=["214"],
                    nozzle_temperature_initial_layer=["213"], filament_colour=["#123456"])
    for profile in (machine, process, filament):
        profile.pop("different_settings_to_system", None)
    rows = [({"asset_id": str(i), "x_mm": x, "y_mm": y, "rotation_deg": a,
              "scale_percent": 100}, box(w, d))
            for i, (x, y, a, w, d) in enumerate(LAYOUT, 1)]
    project = build_creality_plain_native_project(
        rows, printer=json.dumps(machine).encode(), filament=json.dumps(filament).encode(),
        process=json.dumps(process).encode(), version="8.0.0", bed_width=size, bed_depth=size)
    with TemporaryDirectory(prefix="creality-candidate-project-") as directory:
        root = Path(directory)
        import base64
        import uuid
        from slicer_worker.service import _decode_payload
        payload = {"engine":"crealityprint","engine_version":"8.0.0","job_id":str(uuid.uuid4()),
                   "model_format":"3mf","creality_native_project":"plain-v1"}
        for key, raw in (("model", project), ("printer_profile", json.dumps(machine).encode()),
                         ("process_profile", json.dumps(process).encode()), ("filament_profile", json.dumps(filament).encode())):
            payload[key] = base64.b64encode(raw).decode()
        files = _decode_payload(payload)
        assert files["creality_native_project"] == "plain-v1:8.0.0"
        (root / "input.3mf").write_bytes(files["model"])
        for key, filename in (("printer_profile","printer.json"),("process_profile","process.json"),("filament_profile","filament.json")):
            (root / filename).write_bytes(files[key])
        (root / "creality-native-project.marker").write_text(files["creality_native_project"])
        result = run_creality(binary, root)
        raw = Path(result["gcode_path"]).read_bytes()
        verify_gcode(raw, size)
        print(f"Creality 8.0.0.7764 {model}: normal worker seven positioned models {len(raw)} bytes")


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
