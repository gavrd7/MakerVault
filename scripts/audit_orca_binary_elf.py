#!/usr/bin/env python3
"""Record ELF DT_NEEDED/RPATH/RUNPATH without executing inspected files."""
import argparse
from pathlib import Path
import subprocess


def collect(root: Path, output: Path) -> int:
    count = 0
    with output.open("w", encoding="utf-8") as stream:
        for path in sorted(root.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            try:
                with path.open("rb") as source:
                    if source.read(4) != b"\x7fELF":
                        continue
                result = subprocess.run(
                    ["readelf", "-d", str(path)],
                    capture_output=True, text=True, check=False,
                )
                if result.returncode not in (0, 1):
                    raise RuntimeError(
                        f"readelf failed ({result.returncode}): {result.stderr[:200]}"
                    )
                needed = [
                    line.strip() for line in result.stdout.splitlines()
                    if any(marker in line for marker in ("(NEEDED)", "(RPATH)", "(RUNPATH)"))
                ]
                if needed:
                    count += 1
                    stream.write(f"{path.relative_to(root)}\n")
                    for line in needed:
                        stream.write(f"  {line}\n")
            except (OSError, RuntimeError) as exc:
                raise RuntimeError(f"Failed to inspect {path}: {exc}") from exc
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if not args.root.is_dir():
        parser.error(f"not a directory: {args.root}")
    count = collect(args.root, args.output)
    if not count:
        parser.error("no dynamically linked ELF files found")
    print(f"Inventoried {count} ELF files")
