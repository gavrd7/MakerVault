"""Offline Creality 8.0 candidate smoke; never modifies the reviewed registry."""
import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from check_creality_plain_plate import box, load_profiles
from core.slicer_creality_qualification import is_expanded_creality_version
from slicer_worker.creality_runner import run_creality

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

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    main(parser.parse_args().binary.resolve(strict=True))
