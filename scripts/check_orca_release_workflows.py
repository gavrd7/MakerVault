#!/usr/bin/env python3
"""Syntax-check bash blocks of controlled Orca release workflows.

This catches malformed shell caused by YAML text edits. It is deliberately a
syntax gate only, not a determination of licence or source completeness.
"""
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = [
    ".github/workflows/orca-source-review.yml",
    ".github/workflows/orca-source-publish.yml",
    ".github/workflows/orca-254-source-supplement.yml",
    ".github/workflows/orca-future-publish.yml",
]


def extract_blocks(content: str) -> list[str]:
    blocks = []
    current = None
    for line in content.splitlines():
        if line == "        run: |":
            if current is not None:
                blocks.append("\n".join(current) + "\n")
            current = []
        elif current is not None:
            if not line.strip():
                current.append("")
            elif line.startswith("          "):
                current.append(line[10:])
            else:
                blocks.append("\n".join(current) + "\n")
                current = None
    if current is not None:
        blocks.append("\n".join(current) + "\n")
    return blocks


def main() -> None:
    for name in WORKFLOWS:
        source = (ROOT / name).read_text(encoding="utf-8")
        blocks = extract_blocks(source)
        if not blocks:
            raise SystemExit(f"No bash run blocks in {name}")
        for index, script in enumerate(blocks, 1):
            result = subprocess.run(
                ["bash", "-n"], input=script, text=True, capture_output=True
            )
            if result.returncode:
                raise SystemExit(
                    f"{name} run block {index} has invalid shell syntax:\n"
                    f"{result.stderr}"
                )
        if name.endswith("orca-source-publish.yml"):
            if source.count("      - name: Publish dedicated source-only release") != 1:
                raise SystemExit("Source publication step must occur exactly once")
            if source.count("      - name: Validate review and download source candidates") != 1:
                raise SystemExit("Source validation step must occur exactly once")
        print(f"OK: {name} has {len(blocks)} syntactically valid bash block(s)")


if __name__ == "__main__":
    main()
