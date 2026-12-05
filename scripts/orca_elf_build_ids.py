#!/usr/bin/env python3
"""Inventory GNU build IDs and compiler comments of shipped Orca ELF libraries.

These are provenance leads, not source correspondence or licence decisions.
Never execute binaries from the extracted AppImage.
"""
import argparse
from pathlib import Path
import re
import subprocess


def inspect(binary: Path, *args: str) -> str:
    result = subprocess.run(
        ["readelf", *args, str(binary)],
        text=True, capture_output=True, check=False,
    )
    if result.returncode not in (0, 1):
        raise RuntimeError(f"readelf failed for {binary}: {result.stderr[:300]}")
    return result.stdout


def collect(root: Path) -> str:
    libdir = root / "lib" / "orca-runtime"
    if not libdir.is_dir():
        raise ValueError(f"missing packaged runtime libraries: {libdir}")
    rows = ["path\\tbuild_id\\tcompiler_comments"]
    for path in sorted(libdir.glob("*.so*")):
        if not path.is_file() or path.is_symlink():
            continue
        with path.open("rb") as handle:
            if handle.read(4) != b"\\x7fELF":
                raise ValueError(f"Unexpected non-ELF runtime library: {path}")
        notes = inspect(path, "-n")
        ids = re.findall(r"Build ID: ([0-9a-fA-F]+)", notes)
        if len(ids) > 1:
            raise ValueError(f"Ambiguous GNU build IDs in {path}")
        comments = inspect(path, "-p", ".comment")
        compiler = []
        for line in comments.splitlines():
            match = re.search(r"\\]\\s+(.+)$", line)
            if match:
                compiler.append(match.group(1).strip().replace("\\t", " "))
        rows.append(
            f"{path.relative_to(root)}\\t{ids[0] if ids else ''}\\t"
            + " | ".join(compiler)
        )
    if len(rows) < 2:
        raise ValueError("No regular runtime libraries examined")
    return "\\n".join(rows) + "\\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.write_text(collect(args.root), encoding="utf-8")
