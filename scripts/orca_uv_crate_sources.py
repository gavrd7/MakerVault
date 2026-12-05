#!/usr/bin/env python3
"""Collect Cargo.lock registry source candidates without compiling any code.

The lock describes the entire workspace (including development and non-Linux
packages), not the exact dependency graph compiled into a release executable.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import tarfile
import time
import tomllib
from urllib.request import urlopen

from orca_source_notice_inventory import is_notice

REGISTRY = "registry+https://github.com/rust-lang/crates.io-index"
SAFE_NAME = re.compile(r"[A-Za-z0-9_-]+")
SAFE_VERSION = re.compile(r"[A-Za-z0-9.+_-]+")
SHA256 = re.compile(r"[a-f0-9]{64}")
MAX_BYTES = 100 * 1024 * 1024


def locked_registry_packages(lock):
    packages = {}
    workspace = 0
    for entry in tomllib.loads(lock.read_text(encoding="utf-8"))["package"]:
        if "source" not in entry:
            workspace += 1
            continue
        name, version = entry["name"], entry["version"]
        digest = entry.get("checksum", "")
        if (entry["source"] != REGISTRY or not SAFE_NAME.fullmatch(name)
                or not SAFE_VERSION.fullmatch(version) or not SHA256.fullmatch(digest)):
            raise ValueError(f"Unsupported or unpinned dependency: {name} {version}")
        key = f"{name}-{version}.crate"
        if key in packages:
            raise ValueError(f"Duplicate crate filename: {key}")
        packages[key] = (name, version, digest)
    if not packages:
        raise ValueError("No registry packages in lock")
    return packages, workspace


def retrieve(path, name, version, digest):
    url = f"https://static.crates.io/crates/{name}/{name}-{version}.crate"
    for attempt in range(3):
        try:
            with urlopen(url, timeout=90) as source:
                data = source.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES or hashlib.sha256(data).hexdigest() != digest:
                raise ValueError(f"Invalid crate size or checksum: {path.name}")
            path.write_bytes(data)
            return
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def inspect(path, name, version, digest):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError(f"Checksum mismatch: {path.name}")
    root = f"{name}-{version}"
    with tarfile.open(path, "r:gz") as archive:
        members = archive.getmembers()
        manifest = [m for m in members if m.isfile() and m.name == f"{root}/Cargo.toml"]
        if len(manifest) != 1:
            raise ValueError(f"Missing or ambiguous manifest: {path.name}")
        with archive.extractfile(manifest[0]) as stream:
            package = tomllib.loads(stream.read().decode("utf-8"))["package"]
        if package["name"] != name or package["version"] != version:
            raise ValueError(f"Registry identity mismatch: {path.name}")
        notices = sorted(m.name for m in members if m.isfile() and m.size
                         and is_notice(m.name))
        license_file = package.get("license-file")
        declared_path = None
        if license_file:
            relative = PurePosixPath(license_file)
            if not relative.is_absolute() and ".." not in relative.parts:
                expected = f"{root}/{relative}"
                if any(m.isfile() and m.size and m.name == expected for m in members):
                    declared_path = expected
                    if expected not in notices:
                        notices.append(expected)
                        notices.sort()
    return {"archive": path.name, "name": name, "version": version,
            "sha256": digest, "declared_license": package.get("license"),
            "declared_license_file": license_file, "verified_license_file": declared_path,
            "notice_members": notices}


def collect(lock, directory, verify_only=False):
    packages, workspace = locked_registry_packages(lock)
    directory.mkdir(parents=True, exist_ok=True)

    def work(item):
        filename, (name, version, digest) = item
        path = directory / filename
        if not verify_only and not path.exists():
            retrieve(path, name, version, digest)
        return inspect(path, name, version, digest)

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(work, sorted(packages.items())))
    if {p.name for p in directory.iterdir()} != set(packages):
        raise ValueError("Unexpected crate files in candidate directory")
    return {"scope": "all registry Cargo.lock packages; not final binary linkage",
            "registry_packages": len(results), "workspace_packages": workspace,
            "missing_notice_named_members": sum(not p["notice_members"] for p in results),
            "packages": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lock", type=Path)
    parser.add_argument("directory", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    result = collect(args.lock, args.directory, args.verify_only)
    args.report.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Verified {result['registry_packages']} registry crate candidates; "
          f"{result['workspace_packages']} workspace packages; "
          f"{result['missing_notice_named_members']} candidates need notice-name review")


if __name__ == "__main__":
    main()
