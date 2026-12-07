#!/usr/bin/env python3
"""Generate source-bound, review-only bed artwork evidence from extracted native files."""
import json
from pathlib import Path
from slicer_worker.anycubic_community_artwork_audit import audit_native_bed_artwork

def main():
    root = Path("squashfs-root")
    evidence = audit_native_bed_artwork(root, expected_version="2.0.0.7")
    Path("anycubic-community-artwork-review.json").write_text(
        json.dumps(evidence, indent=2, sort_keys=True))
    print("Native bed artwork:",
          evidence["texture_count"], "textures,",
          evidence["geometry_count"], "geometries,",
          evidence["vendor_count"], "vendors; no runtime approval.")

if __name__ == "__main__":
    main()
