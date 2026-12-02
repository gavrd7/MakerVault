"""Real native acceptance before publishing a newly downloaded Prusa runtime.

Runs the unmodified publisher app with the official GNOME dynamic linker,
using three independently validated Prusa vendor profiles. No shell,
Flatpak sandbox, network operations or user-supplied CLI options.
"""
from __future__ import annotations

import json
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory

from .prusa_flatpak_launcher import LIBRARY_ROOTS, APP_LIBRARY_ROOTS, PROVENANCE
from .prusa_gcode_audit import audit_prusa_positive_e
from .prusa_vendor_profiles import (
    flatten_prusa_vendor_preset, validate_flat_prusa_preset)


def _cube() -> bytes:
    points = [(20,20,0),(40,20,0),(40,40,0),(20,40,0),
              (20,20,20),(40,20,20),(40,40,20),(20,40,20)]
    faces = [(0,2,1),(0,3,2),(4,5,6),(4,6,7),
             (0,1,5),(0,5,4),(1,2,6),(1,6,5),
             (2,3,7),(2,7,6),(3,0,4),(3,4,7)]
    raw=bytearray(b"Official upstream Prusa native verification".ljust(80, bytes([0])))
    raw.extend(struct.pack("<I",len(faces)))
    for triangle in faces:
        raw.extend(struct.pack("<12fH",0,0,0,
                     *(n for face in triangle for n in points[face]),0))
    return bytes(raw)


def verify_official_prusa_native(stage: Path) -> int:
    """Require real positive XY material deposition with native presets."""
    stage = Path(stage)
    identity = json.loads((stage / PROVENANCE).read_text(encoding="utf-8"))
    binary = stage / "flatpak-app/bin/prusa-slicer"
    runtime = stage / "flatpak-runtime"
    loader = runtime / identity["loader_relative"]
    vendor = stage / "flatpak-app/share/PrusaSlicer/profiles/PrusaResearch.ini"
    if vendor.is_symlink() or not vendor.is_file():
        raise ValueError("Official Prusa profiles are not available.")
    raw = vendor.read_bytes()
    if len(raw) > 4 * 1024 * 1024:
        raise ValueError("Official Prusa profile bundle is oversized.")
    library_paths = [str(runtime / path) for path in LIBRARY_ROOTS]
    library_paths.extend(str(stage / "flatpak-app" / path) for path in APP_LIBRARY_ROOTS)
    with TemporaryDirectory(prefix=".prusa-native-check-", dir=stage) as temporary:
        scratch = Path(temporary)
        (scratch / "input.stl").write_bytes(_cube())
        for kind,name,filename in (
                ("printer","Original Prusa i3 MK2S","printer.ini"),
                ("filament","Generic PLA","filament.ini"),
                ("print","0.20mm NORMAL","process.ini")):
            profile = flatten_prusa_vendor_preset(raw, kind=kind, name=name)
            validate_flat_prusa_preset(profile, kind=kind)
            (scratch / filename).write_bytes(profile)
        cmd = [str(loader), "--library-path", ":".join(library_paths),
               str(binary), "--load", str(scratch / "printer.ini"),
               "--load", str(scratch / "filament.ini"),
               "--load", str(scratch / "process.ini"),
               "--export-gcode", "--output", str(scratch / "output.gcode"),
               str(scratch / "input.stl")]
        try:
            result = subprocess.run(cmd, cwd=scratch,
                env={"HOME": str(scratch), "TMPDIR": str(scratch),
                     "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
                     "PATH": "/usr/bin:/bin"},
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, timeout=180, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ValueError("Official Prusa native CLI test could not run.") from exc
        if result.returncode != 0:
            raise ValueError("Official Prusa native CLI test failed.")
        output = scratch / "output.gcode"
        if not output.is_file() or output.is_symlink() or output.stat().st_size > 64 * 1024 * 1024:
            raise ValueError("Official Prusa G-code output is unsafe.")
        counts = audit_prusa_positive_e(output.read_bytes())
        if counts["positive_e_moves"] < 20:
            raise ValueError("Official Prusa runtime generated insufficient native extrusion.")
        return counts["positive_e_moves"]
