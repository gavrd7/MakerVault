#!/usr/bin/env python3
"""Verify provenance archive candidates contain their upstream notices.

This is an archive-content gate, not a complete licence or static-linkage audit.
Archive members are inspected without extracting or executing third-party code.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import tarfile
import zipfile

# Archive path relative to the review/external-sources root, expected licence.
REQUIRED = {
    "ffmpeg-n7.0.3.tar.gz": "LICENSE.md",
    "Python-3.12.13.tar.xz": "LICENSE",
    "pip-25.0.1.tar.gz": "LICENSE.txt",
    "static-libraries/openssl-1.1.1w.tar.gz": "LICENSE",
    "static-libraries/libjpeg-turbo-3.2.0.zip": "LICENSE.md",
    "static-libraries/libpng-v1.6.59.zip": "LICENSE",
    "static-libraries/zlib-v1.2.13.zip": "LICENSE",
    "static-libraries/orca-wxwidgets-b44c39c.tar.gz": "docs/licence.txt",
    "static-candidates/Assimp-v5.3.1.tar.gz": "LICENSE",
    "static-candidates/Assimp-v5.4.3.tar.gz": "LICENSE",
    "static-libraries/libdatachannel-443f693.tar.gz": "LICENSE",
}


def matches_notice(member: str, expected: str) -> bool:
    # Source distributions may have a single enclosing directory. Do not
    # confuse vendored dependency notices with the distribution's own notice.
    while member.startswith("./"):
        member = member[2:]
    parts = member.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return False
    return member == expected or "/".join(parts[1:]) == expected


def inspect_archive(path: Path, expected: str) -> tuple[str, int]:
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            entries = [x for x in archive.infolist() if not x.is_dir()]
            matching = [x for x in entries if matches_notice(x.filename, expected)]
            if len(matching) != 1:
                raise ValueError(f"{path}: expected exactly one {expected}; found {len(matching)}")
            with archive.open(matching[0]) as source:
                data = source.read()
            return matching[0].filename, len(data)

    with tarfile.open(path, mode="r:*") as archive:
        entries = [x for x in archive.getmembers() if x.isfile()]
        matching = [x for x in entries if matches_notice(x.name, expected)]
        if len(matching) != 1:
            raise ValueError(f"{path}: expected exactly one {expected}; found {len(matching)}")
        stream = archive.extractfile(matching[0])
        if stream is None:
            raise ValueError(f"{path}: unreadable licence {expected}")
        with stream:
            data = stream.read()
        return matching[0].name, len(data)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("source_root", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--version", choices=("2.5.0", "2.5.3"), required=True)
    args = parser.parse_args()
    required = dict(REQUIRED)
    if args.version == "2.5.3":
        required["static-libraries/expat-2.10.0.tar.gz"] = "COPYING"
    rows = ["archive\tlicence_path\tlicence_bytes"]
    for name, notice in required.items():
        path = args.source_root / name
        if not path.is_file():
            parser.error(f"Missing pinned dependency source: {path}")
        found, size = inspect_archive(path, notice)
        if size < 100:
            parser.error(f"{path}: unexpectedly short licence {found} ({size} bytes)")
        rows.append(f"{name}\t{found}\t{size}")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text("\n".join(rows) + "\n", encoding="utf-8")
    print(f"Verified {len(required)} upstream source notice files")


if __name__ == "__main__":
    main()
