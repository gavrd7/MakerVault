"""Real bundled Kobra X catalogues in the checksum-pinned diagnostic runtime.

This verifies that our installed-resource index parser works with the vendor
bundle rather than with a synthetic hand-authored catalogue fixture.
"""
from pathlib import Path
from slicer_worker.anycubic_profile_bundle import search_installed_anycubic_profiles

def main():
    root = Path.cwd() / "squashfs-root"
    for kind in ("printer", "filament", "process"):
        result=search_installed_anycubic_profiles(
            root, version="2.0.0.7", kind=kind, query="Kobra X", offset=0)
        rows=result["profiles"]
        print("Anycubic genuine native catalogue:",kind,
              "matching Kobra X:",result["total_matches"],flush=True)
        if not rows or not any("Kobra X" in row["name"] for row in rows):
            raise RuntimeError("Genuine native Kobra X profile missing from versioned catalogue.")
        if not all(len(row["sha256"])==64 for row in rows):
            raise RuntimeError("Genuine native Kobra X preset identity is incomplete.")
    return 0

if __name__=="__main__":
    raise SystemExit(main())
