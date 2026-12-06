#!/usr/bin/env python3
"""Verify the checked-in supplemental notices and exact source evidence.

No source files are extracted or executed. A notice match is not a legal
determination, an assertion of historical linkage, or a publication approval.
"""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path, PurePosixPath
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parent.parent
BUNDLE = ROOT / "docker/licenses/orca-dependency-notices"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def safe_rel(value):
    p = PurePosixPath(value)
    return not p.is_absolute() and bool(p.parts) and ".." not in p.parts


def verify_bundle(bundle=BUNDLE):
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    rows = manifest["static"] + manifest["uv"]
    names = [r["file"] for r in rows]
    if not names or len(names) != len(set(names)):
        raise ValueError("Missing or duplicate notice entries")
    if any(not safe_rel(n) or "/" in n or n == "manifest.json" for n in names):
        raise ValueError("Unsafe notice filename")
    if {p.name for p in bundle.iterdir()} != set(names) | {"manifest.json"}:
        raise ValueError("Unexpected or missing notice files")
    for row in rows:
        path = bundle / row["file"]
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"Invalid notice file: {path}")
        data = path.read_bytes()
        if not data or digest(data) != row["sha256"]:
            raise ValueError(f"Notice checksum mismatch: {path}")
        blob = row.get("git_blob")
        if blob and hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest() != blob:
            raise ValueError(f"Upstream Git blob mismatch: {path}")
    return manifest


def verify_members(path, expected):
    """Check exact archive member names and bytes in one pass per archive."""
    seen = set()

    def check(name, data):
        if name in seen or digest(data) != expected[name]:
            raise ValueError(f"Duplicate or changed member: {path}: {name}")
        seen.add(name)

    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            for item in archive.infolist():
                if item.filename in expected and not item.is_dir():
                    check(item.filename, archive.read(item))
    else:
        with tarfile.open(path, "r|*") as archive:
            for item in archive:
                if item.name in expected and item.isfile():
                    with archive.extractfile(item) as f:
                        check(item.name, f.read())
    if seen != set(expected):
        raise ValueError(f"Missing members in {path}: {set(expected) - seen}")


def verify_static(manifest, roots):
    archives = defaultdict(dict)
    for row in manifest["static"]:
        archive, member = row["archive"], row["member"]
        if not safe_rel(archive) or not safe_rel(member):
            raise ValueError("Unsafe source archive or member path")
        if member in archives[archive]:
            raise ValueError("Duplicate static notice mapping")
        archives[archive][member] = row["sha256"]
    for archive, members in archives.items():
        paths = [root / archive for root in roots if (root / archive).is_file()]
        if len(paths) != 1:
            raise ValueError(f"Missing or ambiguous static source: {archive}")
        verify_members(paths[0], members)


def verify_uv(manifest, evidence, crates):
    graph = json.loads(evidence.read_text(encoding="utf-8"))
    registry = {(r["name"], r["version"]): r for r in graph["registry"]}
    flagged = {key for key, r in registry.items()
               if r["embedded_kind"] == "runtime" and not r["notice_members"]}
    covered = set()
    for row in manifest["uv"]:
        for crate in row["crates"]:
            key = (crate["name"], crate["version"])
            if key not in registry or registry[key]["embedded_kind"] != "runtime":
                continue  # the union includes both reviewed versions
            if registry[key]["sha256"] != crate["sha256"]:
                raise ValueError(f"Crate lock checksum mismatch: {key}")
            covered.add(key)
            path = crates / registry[key]["archive"]
            with path.open("rb") as source:
                if hashlib.file_digest(source, "sha256").hexdigest() != crate["sha256"]:
                    raise ValueError(f"Crate source checksum mismatch: {key}")
            if crate["vcs"]:
                with tarfile.open(path, "r:gz") as archive:
                    member = f"{key[0]}-{key[1]}/.cargo_vcs_info.json"
                    with archive.extractfile(member) as source:
                        if json.load(source)["git"]["sha1"] != crate["vcs"]:
                            raise ValueError(f"Crate upstream revision mismatch: {key}")
            if row["evidence"] == "verified-crate-member":
                verify_members(path, {row["member"]: row["sha256"]})
    if flagged - covered:
        raise ValueError(f"Unreviewed embedded runtime notice flags: {sorted(flagged - covered)}")
    print(f"All {len(flagged)} embedded runtime filename flags have pinned supplemental evidence "
          "(SeaHash upstream licence-only successor and Debian attribution retained)")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bundle", type=Path, default=BUNDLE)
    p.add_argument("--archive-root", type=Path, action="append", default=[])
    p.add_argument("--uv-evidence", type=Path)
    p.add_argument("--crates", type=Path)
    args = p.parse_args()
    manifest = verify_bundle(args.bundle)
    if args.archive_root:
        verify_static(manifest, args.archive_root)
    if args.uv_evidence or args.crates:
        if not args.uv_evidence or not args.crates:
            p.error("both --uv-evidence and --crates are required")
        verify_uv(manifest, args.uv_evidence, args.crates)
    print(f"Verified {len(manifest['static'])} static and {len(manifest['uv'])} uv supplemental notice files")


if __name__ == "__main__":
    main()
