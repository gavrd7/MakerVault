#!/usr/bin/env python3
"""Read the embedded cargo-auditable dependency data without executing uv.

The embedded graph is build-derived metadata (not proof of each linked object).
Classify notice-name flags against the metadata, retaining all lock candidates.
"""
import argparse
import json
from pathlib import Path
import re
import tarfile
import tomllib
import zlib

LIMIT = 8 * 1024 * 1024
HEADER = re.compile(r"SPDX-License-Identifier|copyright|licensed under|license terms", re.I)


def decode(section):
    decoder = zlib.decompressobj()
    data = decoder.decompress(section, LIMIT + 1)
    if len(data) > LIMIT or not decoder.eof or decoder.unconsumed_tail or decoder.unused_data:
        raise ValueError("Invalid or oversized cargo-auditable section")
    info = json.loads(data)
    if not isinstance(info, dict) or not isinstance(info.get("packages"), list) or not info["packages"]:
        raise ValueError("Invalid cargo-auditable package graph")
    return info


def classify(info, lock, inventory, uv_version):
    locked = {}
    for p in tomllib.loads(lock.read_text(encoding="utf-8"))["package"]:
        key = (p["name"], p["version"], "crates.io" if "source" in p else "local")
        if key in locked:
            raise ValueError(f"Ambiguous locked package {key}")
        locked[key] = p
    crates = {(p["name"], p["version"]): p for p in inventory["packages"]}
    if len(crates) != len(inventory["packages"]):
        raise ValueError("Duplicate registry inventory packages")
    expected = {key[:2] for key in locked if key[2] == "crates.io"}
    if set(crates) != expected:
        raise ValueError("Registry inventory differs from exact lock")
    for key, p in crates.items():
        if p["sha256"] != locked[(*key, "crates.io")]["checksum"]:
            raise ValueError(f"Registry checksum differs from lock: {key}")
    selected = {}
    roots = []
    for p in info["packages"]:
        source = p["source"]
        key = (p["name"], p["version"], source)
        if key not in locked or key in selected:
            raise ValueError(f"Unmatched or duplicate embedded package {key}")
        kind = p.get("kind", "runtime")
        if kind not in ("runtime", "build"):
            raise ValueError(f"Unknown embedded package kind {kind}")
        if p.get("root"):
            roots.append(key)
        for dependency in p.get("dependencies", []):
            if type(dependency) is not int or not 0 <= dependency < len(info["packages"]):
                raise ValueError("Invalid dependency index")
        selected[key] = kind
    if roots != [("uv", uv_version, "local")]:
        raise ValueError(f"Unexpected embedded root: {roots}")
    rows = []
    for key, p in sorted(crates.items()):
        rows.append({
            **p,
            "embedded_kind": selected.get((*key, "crates.io"), "not-listed"),
        })
    return {
        "scope": "cargo-auditable metadata from hash-verified official uv executable; not final object-level linkage proof",
        "format": info.get("format", 0),
        "embedded_package_count": len(selected),
        "embedded_registry_count": sum(r["embedded_kind"] != "not-listed" for r in rows),
        "embedded_runtime_registry_count": sum(r["embedded_kind"] == "runtime" for r in rows),
        "flagged": [r for r in rows if not r["notice_members"]],
        "registry": rows,
    }


def header_evidence(path):
    """Bounded samples of possible declarations, not notice completeness."""
    hits = []
    with tarfile.open(path, "r:gz") as archive:
        for member in archive:
            if not member.isfile() or member.size == 0 or member.size > 1024 * 1024:
                continue
            if not (member.name.lower().endswith((".rs", ".md", ".txt", ".toml", ".c", ".h"))):
                continue
            with archive.extractfile(member) as stream:
                data = stream.read(64 * 1024).decode("utf-8", errors="replace")
            for number, line in enumerate(data.splitlines(), 1):
                if HEADER.search(line):
                    hits.append({"path": member.name, "line": number, "sample": line.strip()[:200]})
                    if len(hits) == 12:
                        return hits
    return hits


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("section", type=Path)
    p.add_argument("lock", type=Path)
    p.add_argument("inventory", type=Path)
    p.add_argument("crates", type=Path)
    p.add_argument("uv_version")
    p.add_argument("output", type=Path)
    args = p.parse_args()
    result = classify(decode(args.section.read_bytes()), args.lock,
                      json.loads(args.inventory.read_text()), args.uv_version)
    for row in result["flagged"]:
        row["possible_header_evidence"] = header_evidence(args.crates / row["archive"])
        # One compact line per candidate for reviewers with only CI-log access.
        print("UV-NOTICE-REVIEW " + json.dumps({
            "name": row["name"], "version": row["version"],
            "embedded_kind": row["embedded_kind"], "license": row["declared_license"],
            "license_file": row["declared_license_file"],
            "possible_headers": len(row["possible_header_evidence"]),
        }, sort_keys=True))
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(f"UV embedded packages: {result['embedded_package_count']}; "
          f"registry: {result['embedded_registry_count']}; "
          f"runtime registry: {result['embedded_runtime_registry_count']}; "
          f"notice-name flags among embedded runtime registry packages: "
          f"{sum(r['embedded_kind'] == 'runtime' for r in result['flagged'])}")


if __name__ == "__main__":
    main()
