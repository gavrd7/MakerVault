"""Qualify the exact official OrcaSlicer 2.5.5 AppImage with stock K1/K2.

Prepare pinned factory presets and original MakerVault geometry before
testing in a disposable worker with network and printers disconnected.
Does not modify the persistent engine store, activate any engine, or print.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from slicer_worker.engine_installer_service import ORCA_255_VERSION, ORCA_255_SHA256, ORCA_255_SIZE
from slicer_worker.engine_store_admin import _sha256
from slicer_worker.probe import run_probe

SOURCE = "3c88cf761ea11187b6b7fb48b2e0dd85ddf8a49a"


def prepare(fixtures):
    from scripts import build_orca_253_reference_fixture as profiles

    fixtures.mkdir()
    profiles.SOURCE = (
        f"https://raw.githubusercontent.com/OrcaSlicer/OrcaSlicer/{SOURCE}/resources/profiles")
    for printer in ("k1", "k2"):
        profiles.generate(fixtures / printer, printer, preserve_official_values=True)
    calls = [
        ("build_slicer_multimodel_fixture.py", "--output", fixtures / "plate.3mf",
         "--material-output", fixtures / "two-tool.3mf"),
        ("build_slicer_colour_fixture.py", "--filament", fixtures / "k2/filament.json",
         "--output", fixtures / "black.json", "--colour", "#000000"),
        ("build_slicer_colour_fixture.py", "--filament", fixtures / "k2/filament.json",
         "--output", fixtures / "white.json", "--colour", "#FFFFFF"),
        ("build_slicer_flush_fixture.py", "--process", fixtures / "k2/process.json",
         "--output", fixtures / "flush.json", "--prime-tower", "enabled"),
    ]
    for script, *args in calls:
        subprocess.run([sys.executable, str(ROOT / "scripts" / script), *map(str, args)], check=True)


def run(fixtures, image):
    if (image.is_symlink() or not image.is_file() or not os.access(image, os.X_OK)
            or image.stat().st_size != ORCA_255_SIZE or _sha256(image) != ORCA_255_SHA256):
        raise ValueError("The official upstream OrcaSlicer 2.5.5 AppImage identity does not match.")
    k2 = json.loads((fixtures / "k2/printer.json").read_text())
    if k2.get("retraction_distances_when_cut") != "30":
        raise ValueError("The pinned stock K2 fixture must retain its 30 mm cut retraction.")
    with tempfile.TemporaryDirectory(prefix="mv-orca255-native-") as temp:
        # Run the same bounded, FUSE-free extraction used by the installer.
        subprocess.run([str(image), "--appimage-extract"], cwd=temp,
                       env={"HOME": temp, "TMPDIR": temp, "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, check=True, timeout=180)
        binary = Path(temp) / "squashfs-root/AppRun"
        for printer in ("k1", "k2"):
            f = fixtures / printer
            print(json.dumps(run_probe(engine="orcaslicer", version=ORCA_255_VERSION, binary=binary,
                                       printer=f / "printer.json", filament=f / "filament.json",
                                       process=f / "process.json"), sort_keys=True))
        f = fixtures / "k2"
        print(json.dumps(run_probe(engine="orcaslicer", version=ORCA_255_VERSION, binary=binary,
                                   printer=f / "printer.json", filament=fixtures / "black.json",
                                   process=fixtures / "flush.json", model=fixtures / "two-tool.3mf",
                                   expected_objects=2, second_filament=fixtures / "white.json",
                                   audit_changeovers=True), sort_keys=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    preparation = sub.add_parser("prepare")
    preparation.add_argument("fixtures", type=Path)
    qualification = sub.add_parser("run")
    qualification.add_argument("fixtures", type=Path)
    qualification.add_argument("image", type=Path)
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.fixtures.resolve())
    else:
        run(args.fixtures.resolve(), args.image.absolute())


if __name__ == "__main__":
    main()
