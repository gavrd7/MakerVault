#!/usr/bin/env python3
"""Emit static candidate evidence, not an installation receipt."""
import argparse
import json
from pathlib import Path

from slicer_worker.anycubic_community_inspection import inspect_appimage, stage_community_candidate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive")
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--size", required=True, type=int)
    parser.add_argument("--version", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--stage", help="Fresh disposable candidate directory")
    args = parser.parse_args()
    identity = dict(expected_sha256=args.sha256, expected_size=args.size,
                    expected_version=args.version)
    report = (stage_community_candidate(args.archive, args.stage, **identity)
              if args.stage else inspect_appimage(args.archive, **identity))
    with Path(args.output).open("x", encoding="utf-8") as stream:
        json.dump(report, stream, sort_keys=True, indent=2)


if __name__ == "__main__":
    main()
