#!/usr/bin/env python3
"""Inventory notice-like archive members without unpacking or executing files.

Names/size are evidence for review, not a determination of applicable terms.
An archive with no matching name remains visible in the report.
"""
import argparse
import json
from pathlib import Path, PurePosixPath
import re
import tarfile
import zipfile

NOTICE = re.compile(r"^(?:licen[cs]e|copying|copyright|notice|third[-_ ]party)(?:$|[._ -])", re.I)
SPDX_NOTICE_NAMES = frozenset(("lgpl-3.0-or-later.txt", "mpl-2.0.txt"))
ARCHIVE_SUFFIX = (".zip", ".tar.gz", ".tar.xz", ".tar.bz2", ".tgz")


def is_notice(name):
    path = PurePosixPath(name)
    return (not path.is_absolute() and ".." not in path.parts
            and (bool(NOTICE.match(path.name))
                 or path.name.lower() in SPDX_NOTICE_NAMES
                 or ("licenses" in (part.lower() for part in path.parts[:-1])
                     and path.suffix.lower() in (".txt", ".md", ".rst", ""))))


def inventory(path):
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            hits = [{"path": x.filename, "bytes": x.file_size}
                    for x in archive.infolist() if not x.is_dir() and is_notice(x.filename)]
    else:
        with tarfile.open(path, "r|*") as archive:
            hits = [{"path": x.name, "bytes": x.size}
                    for x in archive if x.isfile() and is_notice(x.name)]
    return sorted(hits, key=lambda x: (x["path"], x["bytes"]))


def collect(root):
    results = []
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.is_symlink() and path.name.endswith(ARCHIVE_SUFFIX):
            hits = inventory(path)
            results.append({"archive": str(path.relative_to(root)), "notices": hits,
                            "matching_nonempty_members": sum(x["bytes"] > 0 for x in hits)})
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    results = collect(args.root)
    if not results:
        parser.error("no supported source archives found")
    args.report.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    for entry in results:
        print(f"Notice inventory: {entry['archive']}: {entry['matching_nonempty_members']} nonempty matching paths")
    print(f"Inventoried {len(results)} source archives; zero matches remain review gaps, not clearance.")


if __name__ == "__main__":
    main()
