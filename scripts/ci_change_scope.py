"""Classify PR merge-tree changes; only plain, allowlisted docs qualify."""

import os
from pathlib import PurePosixPath
import subprocess
import sys

ROOT_DOCS = {
    "README.md", "CHANGELOG.md", "CONTRIBUTING.md", "SUPPORT.md",
    "SECURITY.md", "DEVELOPMENT_PARTNERS.md",
}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
REGULAR_MODES = {b"000000", b"100644"}


def allowlisted(path):
    parts = PurePosixPath(path).parts
    if any(part.startswith(".") for part in parts):
        return False
    return (
        path in ROOT_DOCS
        or (path.startswith("docs/") and path.endswith(".md"))
        or (
            path.startswith("docs/guide/assets/")
            and PurePosixPath(path).suffix.lower() in IMAGE_EXTENSIONS
        )
    )


def docs_only(raw):
    # --no-renames reports both old and new path for moves. NUL delimiters
    # prevent embedded whitespace/newlines from hiding a mixed change.
    if not raw or not raw.endswith(b"\0"):
        return False
    fields = raw[:-1].split(b"\0")
    if len(fields) % 2:
        return False
    for metadata, path in zip(fields[::2], fields[1::2]):
        tokens = metadata.split()
        if len(tokens) != 5 or not tokens[0].startswith(b":"):
            return False
        old_mode, new_mode = tokens[0][1:], tokens[1]
        if (
            old_mode not in REGULAR_MODES
            or new_mode not in REGULAR_MODES
            or tokens[4] not in {b"A", b"M", b"D"}
            or not allowlisted(os.fsdecode(path))
        ):
            return False
    return True


def git(*args):
    return subprocess.check_output(["git", *args])


def main():
    base = sys.argv[1]
    # Checkout is the synthetic PR merge commit, so this compares exactly
    # what would be merged, not a possibly stale branch or partial file list.
    if git("rev-parse", "HEAD^1").strip().decode() != base:
        raise SystemExit("PR merge commit first parent does not match its base SHA")
    raw = git("diff", "--raw", "--no-renames", "-z", base, "HEAD", "--")
    print("true" if docs_only(raw) else "false")


if __name__ == "__main__":
    main()
