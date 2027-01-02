#!/usr/bin/env python3
"""Recheck the recovered publisher DEB against the reviewed community payload.

This is a source-specific diagnostic, NOT installation, activation or a feature
receipt. Run the independent official native suite before promoting features.
"""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from scripts.probe_anycubic_official_linux import acquire_verified_official_probe_deb
from probe_anycubic_kobra_x_slice import find_exact, resolved_preset
from probe_anycubic_kobra_x_3mf import probe_prime_tower_position
from slicer_worker.anycubic_community_inspection import (
    compare_native_payloads, inspect_appimage, inspect_tree, native_manifest_sha256,
)
from slicer_worker.anycubic_community_policy import REVIEWED_ARCHIVES
from slicer_worker.anycubic_community_review import REVIEWED_207
from slicer_worker.anycubic_display_runtime import (
    anycubic_display_command, anycubic_display_environment,
)
from slicer_worker.anycubic_native_staging import stage_verified_official_deb
from slicer_worker.anycubic_single_material_audit import verify_single_material_deposition
from slicer_worker.orca_runner import run_orca

VERSION = "2.0.0.7"
PACKAGE_SHA256 = "fd6c63718b6dc8aee080562f5697e47570fb6b36db1bd703620a7ddae69713a2"
PACKAGE_SIZE = 153651122
OFFICIAL_MANIFEST = "af0638c024c260d35b7760b01586537c60fcfaf6263309d09a67a68cebea9ba2"
OFFICIAL_EXTRAS = [
    "lib/cmake/spline/splineTargets.cmake",
    "lib/cmake/stb_dxt/stb_dxtTargets.cmake",
    "lib/libcommon_httpClient.a",
    "lib/libcommon_utils.a",
]


def verify_source_comparison(official, community, *, launcher_sha256):
    """Exact shared-file comparison, never a transfer of feature approval."""
    if native_manifest_sha256(official["files"]) != OFFICIAL_MANIFEST:
        raise ValueError("Official native-file manifest differs from the reviewed DEB")
    if (native_manifest_sha256(community["files"]) != REVIEWED_207["raw_payload_manifest_sha256"]
            or launcher_sha256 != REVIEWED_207["launcher_sha256"]):
        raise ValueError("Reviewed community payload or MakerVault launcher identity differs")
    report = compare_native_payloads(official, community)
    if (official["native_elf_sha256"] != REVIEWED_207["native_elf_sha256"]
            or not report["native_elf_matches"] or report["changed"]
            or report["only_right"] or report["only_left"] != OFFICIAL_EXTRAS
            or report["identical_native_files"] != 2419):
        raise ValueError("Official and reviewed community native files differ unexpectedly")
    return report


def native_smoke(home):
    """Run actual official headless CLI, single STL and relocated four-tool tower."""
    runtime = home / "squashfs-root/AppRun"
    vendor = home / "squashfs-root/resources/profiles/Anycubic"
    model = "Anycubic Kobra X 0.4 nozzle"
    machine, process, filament = (find_exact(vendor, kind, model)
                                  for kind in ("machine", "process", "filament"))
    candidates = sorted(p for p in (vendor / "filament").glob("*.json")
                        if "@Anycubic Kobra X 0.4 nozzle" in p.stem
                        and "PLA" in p.stem.upper())[:4]
    if len(candidates) != 4:
        raise ValueError("Missing four native Kobra X test presets")
    with tempfile.TemporaryDirectory(dir=home, prefix="worker-") as scratch:
        work = Path(scratch)
        env = anycubic_display_environment({
            "HOME": str(work), "XDG_CONFIG_HOME": str(work / "config"),
            "XDG_CACHE_HOME": str(work / "cache"), "PATH": "/usr/bin:/bin", "LC_ALL": "C",
        })
        result = subprocess.run(anycubic_display_command([str(runtime), "--help"], workdir=work),
                                cwd=work, env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                timeout=45, check=False)
        if result.returncode:
            raise ValueError("Official CLI startup failed")
        fixture = Path(__file__).resolve().parents[1] / "slicer_worker/fixtures/tetrahedron.stl"
        shutil.copyfile(fixture, work / "input.stl")
        for name, source in (("printer", machine), ("process", process), ("filament", filament)):
            (work / (name + ".json")).write_text(json.dumps(resolved_preset(source)))
        receipt = run_orca(runtime, work, timeout_seconds=150, native_family="anycubic")
        raw = (work / "output.gcode").read_bytes()
        deposition = verify_single_material_deposition(raw)
        if receipt["status"] != "completed":
            raise ValueError("Official worker slice failed")
    if not probe_prime_tower_position(home, machine, process, candidates, VERSION):
        raise ValueError("Official four-tool prime tower relocation failed")
    return {"cli_startup": "passed", "single_stl": "passed", "single_bytes": len(raw),
            "single_deposition": deposition, "four_tool_prime_tower_position": "passed"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--community", required=True, type=Path,
                        help="Exact reviewed MineTech13 2.0.0.7 AppImage")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    digest, size = REVIEWED_ARCHIVES[(REVIEWED_207["provider"], VERSION)]
    with tempfile.TemporaryDirectory(prefix="anycubic-official-recovery-") as directory:
        home = Path(directory)
        release, package = acquire_verified_official_probe_deb(home, requested_sha256=PACKAGE_SHA256)
        if (release["package_version"] != "1:2.0.0.7" or release["version"] != VERSION
                or release["asset_size"] != PACKAGE_SIZE):
            raise ValueError("Unexpected official indexed identity")
        runtime = home / "squashfs-root"
        candidate = stage_verified_official_deb(package, runtime, expected_sha256=PACKAGE_SHA256)
        official = inspect_tree(runtime, VERSION)
        community = inspect_appimage(args.community, expected_sha256=digest,
                                     expected_size=size, expected_version=VERSION)
        comparison = verify_source_comparison(official, community,
            launcher_sha256=candidate["candidate_entrypoint_sha256"])
        report = {
            "official_package_sha256": PACKAGE_SHA256,
            "official_package_size": PACKAGE_SIZE,
            "official_native_manifest_sha256": OFFICIAL_MANIFEST,
            "community_archive_sha256": digest,
            "comparison": comparison,
            "native_smoke": native_smoke(home),
            "runtime_approved": False,
            "publisher_signature_verified": False,
            "physical_printer_verified": False,
        }
        with args.output.open("x", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2, sort_keys=True)
        print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
