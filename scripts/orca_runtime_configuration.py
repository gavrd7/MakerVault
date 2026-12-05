"""Collect configuration candidates from shipped Orca ELF/Python files without loading them."""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import re
import subprocess

FFMPEG = ("libavcodec", "libavformat", "libavutil", "libswscale")
PYTHON_KEYS = ("CONFIG_ARGS", "CC", "CFLAGS", "LDFLAGS", "VERSION", "SOABI",
               "Py_ENABLE_SHARED", "CONFIGURE_CFLAGS", "CONFIGURE_LDFLAGS")


def ffmpeg_candidates(lines, library):
    """Identify embedded upstream version/license literals and configure command candidates."""
    licenses, configurations, versions = set(), set(), set()
    for line in lines:
        line = line.strip()
        if line.startswith(library + " license: "):
            licenses.add(line.removeprefix(library + " license: "))
        if line.startswith("FFmpeg version "):
            versions.add(line.removeprefix("FFmpeg version "))
        if re.match(r"^['\"]?--[a-z]", line) and (
            "--prefix=" in line or "--enable-shared" in line
        ) and len(re.findall(r"--[a-z][a-z0-9-]*", line)) >= 2:
            configurations.add(line)
    return {
        "license_literals": sorted(licenses),
        "configure_candidates": sorted(configurations),
        "version_literals": sorted(versions),
        "status": "candidate" if len(licenses) == len(configurations) == 1 else "review-required",
    }


def sha256(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def python_config(path):
    """Read only literal metadata; never import or execute shipped Python code."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "build_time_vars"
            for target in node.targets
        ):
            values = ast.literal_eval(node.value)
            if not isinstance(values, dict):
                raise ValueError("build_time_vars is not a dictionary")
            return {key: values[key] for key in PYTHON_KEYS if key in values}
    raise ValueError("build_time_vars is missing")


def collect(root):
    result = {"scope": "Embedded configuration evidence only; not source or licence clearance.",
              "ffmpeg": {}, "python": []}
    runtime = root / "lib/orca-runtime"
    for library in FFMPEG:
        entries = []
        for path in sorted(runtime.glob(library + ".so.*")):
            if path.is_symlink() or not path.is_file():
                continue
            with path.open("rb") as handle:
                if handle.read(4) != b"\x7fELF":
                    continue
            proc = subprocess.run(["strings", "-a", "-n", "8", str(path)],
                                  check=True, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace")
            entries.append({"path": str(path.relative_to(root)), "sha256": sha256(path),
                            **ffmpeg_candidates(proc.stdout.splitlines(), library)})
        result["ffmpeg"][library] = entries
    for path in sorted((root / "lib/python").rglob("_sysconfigdata*.py")):
        if path.is_symlink() or not path.is_file():
            continue
        entry = {"path": str(path.relative_to(root)), "sha256": sha256(path)}
        try:
            entry["variables"] = python_config(path)
            entry["status"] = "candidate" if entry["variables"] else "review-required"
        except (ValueError, SyntaxError, UnicodeError) as exc:
            entry["status"] = "review-required"
            entry["error"] = type(exc).__name__
        result["python"].append(entry)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.write_text(json.dumps(collect(args.root), indent=2, sort_keys=True) + "\n",
                           encoding="utf-8")


if __name__ == "__main__":
    main()
