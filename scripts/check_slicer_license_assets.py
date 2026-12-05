#!/usr/bin/env python3
"""Verify original upstream slicer dependency notices are distributed verbatim.

Git blob IDs were independently checked against FFmpeg n7.0.3 and CPython v3.12.13.
This checks packaging, not overall licensing or corresponding-source completeness.
"""
import hashlib
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
NOTICES = {
    "ffmpeg-7.0.3-LICENSE.md": "613070e1b631a919a74c862f2a75a0f249a631ff",
    "ffmpeg-7.0.3-COPYING.LGPLv2.1": "58af0d3787aec7d6f8d833535d64879156e7ec23",
    "ffmpeg-7.0.3-COPYING.GPLv2": "d159169d1050894d3ea3b98e1c965c4058208fe1",
    "python-3.12.13-LICENSE": "f26bcf4d2de6eb136e31006ca3ab447d5e488adf",
}
DOCKERFILES = (
    "Dockerfile",
    "slicer_worker/Dockerfile.generic",
    "slicer_worker/Dockerfile.bundle",
)


def git_blob_sha1(data: bytes) -> str:
    payload = b"blob " + str(len(data)).encode("ascii") + b"\0" + data
    return hashlib.sha1(payload).hexdigest()


def main() -> None:
    for name, expected in NOTICES.items():
        path = f"docker/licenses/{name}"
        actual = git_blob_sha1((ROOT / path).read_bytes())
        if actual != expected:
            raise SystemExit(f"Upstream licence file changed: {path}: {actual} != {expected}")
        for dockerfile in DOCKERFILES:
            text = (ROOT / dockerfile).read_text(encoding="utf-8")
            if f"COPY {path} " not in text:
                raise SystemExit(f"Missing bundled licence {path} in {dockerfile}")
        ignore = (ROOT / "slicer_worker/Dockerfile.bundle.dockerignore").read_text(encoding="utf-8")
        if f"!{path}" not in ignore:
            raise SystemExit(f"Candidate bundle excludes required notice {path}")
        print(f"OK: {path} matches upstream Git blob {expected}")
    # The frontend bundles third-party typefaces and build-plate artwork.
    # Keep their notices accessible in the published image and source tree.
    font_notice = ROOT / "frontend/src/assets/slicer-fonts/LICENSE"
    font_text = font_notice.read_text(encoding="utf-8")
    if "MAGENTA Ltd." not in font_text or "Permission is hereby granted" not in font_text:
        raise SystemExit("Missing or incomplete bundled font distribution licence")
    app_dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    if "COPY frontend/src/assets/slicer-fonts/LICENSE /app/licenses/slicer-fonts-LICENSE" not in app_dockerfile:
        raise SystemExit("The application image does not package the font licence")
    bed_notice = ROOT / "frontend/public/slicer-bed-art/README.md"
    bed_text = bed_notice.read_text(encoding="utf-8")
    if "OrcaSlicer 2.4.2" not in bed_text or "creality_k1_buildplate_texture.svg" not in bed_text or "creality_k2_buildplate_texture.svg" not in bed_text:
        raise SystemExit("Missing bundled K1/K2 build-plate attribution")
    if "COPY frontend/ ./" not in app_dockerfile or "COPY --from=frontend-builder /frontend/dist/" not in app_dockerfile:
        raise SystemExit("Cannot verify that frontend bed assets are packaged")
    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    if "MAGENTA" not in notices and "slicer-fonts/LICENSE" not in notices:
        raise SystemExit("Font acknowledgement missing from third-party notices")
    if "OrcaSlicer 2.4.2" not in notices:
        raise SystemExit("Bed artwork acknowledgement missing from third-party notices")
    print("OK: bundled font notice and K1/K2 plate provenance retained")
    print("All checked-in upstream licence texts are included in all three image recipes")


if __name__ == "__main__":
    main()
