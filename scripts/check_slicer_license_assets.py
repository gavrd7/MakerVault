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
    payload = b"blob " + str(len(data)).encode("ascii") + b"\\0" + data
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
    print("All checked-in upstream licence texts are included in all three image recipes")


if __name__ == "__main__":
    main()
