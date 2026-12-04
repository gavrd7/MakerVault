#!/usr/bin/env python3
"""Find byte-identical system package copies of bundled Orca shared libraries.

Compare extracted AppImage files against official Ubuntu runner's installed files.
An unmatched file is simply not identified by this method; a match records
binary provenance only and does not imply any particular licence exception.
"""
import argparse
import hashlib
from pathlib import Path
import subprocess


SEARCH_ROOTS = (Path("/usr/lib/x86_64-linux-gnu"), Path("/lib/x86_64-linux-gnu"))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for part in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(part)
    return digest.hexdigest()


def package_for(file: Path) -> str:
    result = subprocess.run(["dpkg-query", "-S", str(file)], capture_output=True, text=True, check=False)
    if result.returncode:
        # Ubuntu usrmerge: dpkg may record the pre-merge /lib path.
        alias = str(file).removeprefix("/usr") if str(file).startswith("/usr/lib/") else "/usr" + str(file)
        result = subprocess.run(["dpkg-query", "-S", alias], capture_output=True, text=True, check=False)
    if result.returncode:
        return ""
    # dpkg-query output is "package: path", potentially multiple matches.
    return result.stdout.splitlines()[0].rsplit(": ", 1)[0]


def package_version(name: str) -> str:
    if not name:
        return ""
    result = subprocess.run(["dpkg-query", "-W", "-f", "${Version}", name],
                            capture_output=True, text=True, check=False)
    return result.stdout.strip() if result.returncode == 0 else ""


def source_identity(name: str) -> str:
    if not name:
        return "\t"
    result = subprocess.run(
        ["dpkg-query", "-W", "-f", "${source:Package}\\t${source:Version}", name],
        capture_output=True, text=True, check=False,
    )
    return result.stdout if result.returncode == 0 else "\t"


def report(appdir: Path, output: Path) -> None:
    libs = sorted((appdir / "lib" / "orca-runtime").glob("*.so*"))
    libs = [x for x in libs if x.is_file() and not x.is_symlink()]
    if not libs:
        raise RuntimeError("No real bundled Orca runtime libraries found")
    rows = ["library\tbundled_sha256\tmatching_host_file\tpackage\tversion\tsource_package\tsource_version"]
    for lib in libs:
        binary_digest = sha256(lib)
        match = None
        for root in SEARCH_ROOTS:
            candidate = root / lib.name
            if candidate.is_file() and sha256(candidate) == binary_digest:
                match = candidate
                break
        if match is None:
            rows.append(f"{lib.name}\t{binary_digest}\t\t\t\t\t")
            continue
        package = package_for(match)
        rows.append(f"{lib.name}\t{binary_digest}\t{match}\t{package}\t{package_version(package)}\t{source_identity(package)}")
    output.write_text("\n".join(rows) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("appdir", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    report(args.appdir, args.output)
