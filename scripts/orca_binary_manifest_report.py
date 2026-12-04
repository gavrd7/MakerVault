#!/usr/bin/env python3
"""Compare immutable Orca AppImage runtime inventories for licensing review.

Consumes the SHA-256 digests created by orca-binary-dependency-audit.yml.
This does not infer licences or claim corresponding-source completeness.
"""
from pathlib import Path
import argparse


def read_digests(path: Path) -> dict[str, str]:
    result = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        digest, filename = line.split(maxsplit=1)
        filename = filename.removeprefix("squashfs-root/")
        if filename in result:
            raise ValueError(f"Duplicate packaged file {filename} in {path}")
        if len(digest) != 64 or not all(c in "0123456789abcdef" for c in digest):
            raise ValueError(f"Invalid SHA-256 in {path}: {digest}")
        result[filename] = digest
    return result


def report(first: dict[str, str], second: dict[str, str]) -> str:
    paths = sorted(set(first) | set(second))
    libraries = [name for name in paths if name.startswith("lib/orca-runtime/")]
    if not libraries:
        raise ValueError("No packaged orca-runtime libraries to review")
    lines = [
        "# Orca binary library comparison",
        "",
        "These are actual shipped file identities, **not** licences or matching source proofs.",
        "",
        "| Bundled library | 2.5.0 | 2.5.3 | Digest comparison |",
        "| --- | --- | --- | --- |",
    ]
    for path in libraries:
        a, b = first.get(path), second.get(path)
        state = "identical" if a and b and a == b else ("different" if a and b else "one version only")
        lines.append(f"| \`{path}\` | {a or 'absent'} | {b or 'absent'} | {state} |")
    lines.extend([
        "",
        "The absence of an explicit licence-named file is **not** proof that a",
        "corresponding licence or copyright notice does not exist elsewhere.",
        "Review each component against its source, build options, notices, and",
        "any static linkage before source publication.",
        "",
    ])
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    d = args.evidence
    print(report(
        read_digests(d / "2.5.0-library-and-notice-digests.txt"),
        read_digests(d / "2.5.3-library-and-notice-digests.txt"),
    ))
