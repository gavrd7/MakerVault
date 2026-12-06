#!/usr/bin/env python3
"""Verify original upstream slicer dependency notices are distributed verbatim.

Git blob IDs were independently checked against FFmpeg n7.0.3 and CPython v3.12.13.
This checks packaging, not overall licensing or corresponding-source completeness.
"""
import hashlib
from check_orca_dependency_notices import verify_bundle
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
NOTICES = {
    "ffmpeg-7.0.3-LICENSE.md": "613070e1b631a919a74c862f2a75a0f249a631ff",
    "ffmpeg-7.0.3-COPYING.LGPLv2.1": "58af0d3787aec7d6f8d833535d64879156e7ec23",
    "ffmpeg-7.0.3-COPYING.GPLv2": "d159169d1050894d3ea3b98e1c965c4058208fe1",
    "python-3.12.13-LICENSE": "f26bcf4d2de6eb136e31006ca3ab447d5e488adf",
    "orca-openssl-1.1.1w-LICENSE": "9601ab43575f9719ca6d2731580ec31ca5dfb0e7",
    "orca-libjpeg-turbo-3.2.0-LICENSE.md": "37a489b245eeb16c9ad8fae217b54f07ca00a65c",
    "orca-libjpeg-turbo-3.2.0-README.ijg": "dbf8070cac812bcfd7eb4d407062919f69c777c8",
    "orca-libpng-1.6.59-LICENSE": "1b765ae9f96abea77d3d9a88c543e3b5f4725813",
    "orca-zlib-1.2.13-LICENSE": "ab8ee6f71428c3e4646b12b64ad387cde33462e5",
    "orca-wxwidgets-b44c39c-LICENCE": "0a25857e6c88e66a3c92e9db5573efb8c9d27a58",
    "orca-uv-LICENSE-MIT": "014835144877ea9c926d027ece3e1a26290cf481",
    "orca-blosc-1.17.0-LICENSE": "22a66d100c44cd404f537eaf8534b1f12bb376e7",
    "orca-uv-LICENSE-APACHE": "261eeb9e9f8b2b4b0d119366dda99c6fd7d35c64",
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
    verify_bundle()
    bundle_path = "docker/licenses/orca-dependency-notices/"
    for dockerfile in DOCKERFILES:
        if f"COPY {bundle_path} " not in (ROOT / dockerfile).read_text(encoding="utf-8"):
            raise SystemExit(f"Missing supplemental notice directory in {dockerfile}")
    ignore = (ROOT / "slicer_worker/Dockerfile.bundle.dockerignore").read_text(encoding="utf-8")
    if f"!{bundle_path}**" not in ignore or f"!{bundle_path}\n" not in ignore:
        raise SystemExit("Candidate bundle excludes supplemental notices")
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
    if not any(source in notices for source in ("OrcaSlicer 2.4.2", "OrcaSlicer v2.4.2")):
        raise SystemExit("Bed artwork acknowledgement missing from third-party notices")
    # Pin the shipped engine-logo bytes so upstream artwork changes cannot
    # silently bypass manual licence/trademark review on subsequent releases.
    # These Git blobs identify the reviewed local copies, not trademark grants.
    logo_blobs = {
        "bambustudio.svg": "b8781be37a94f0a6f67e978aada682399ce37f58",
        "crealityprint.svg": "013f17bb7768acd278f5a44ed496b3f5858a8c18",
        "orcaslicer.svg": "f8d677c55578547745ad87ccb99d936ab6b1b04b",
        "prusaslicer.svg": "927c3e70ba99b04792f432068c1474f1ca8d977f",
        "snapmakerorca.svg": "5af194dcfe1f51bb67406756ef76823c24442a29",
    }
    logo_dir = ROOT / "frontend/public/slicer-engines"
    actual_names = {item.name for item in logo_dir.iterdir() if item.is_file()}
    if actual_names != set(logo_blobs):
        raise SystemExit(
            "Slicer logo inventory changed; review rights, provenance and attribution "
            f"(expected {sorted(logo_blobs)}, found {sorted(actual_names)})"
        )
    for name, expected in logo_blobs.items():
        actual = git_blob_sha1((logo_dir / name).read_bytes())
        if actual != expected:
            raise SystemExit(
                f"Slicer logo {name} changed: {actual} != {expected}; "
                "perform asset rights review before updating this pin"
            )
    print("OK: five shipped slicer logo files match reviewed Git blob identities")
    print("OK: bundled font notice and K1/K2 plate provenance retained")
    print("All checked-in upstream licence texts are included in all three image recipes")


if __name__ == "__main__":
    main()
