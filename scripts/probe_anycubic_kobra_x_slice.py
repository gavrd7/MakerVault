"""Qualify a disposable Anycubic Kobra X single-material native G-code slice.

Only for the isolated GitHub Actions feasibility runner. The source executable
is a separately SHA-256-pinned community packaging of the native executable;
this cannot approve MakerVault's production engine installer or printer I/O.
"""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile


class NativeFixtureError(ValueError):
    pass


def load_native(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024 * 1024:
        raise NativeFixtureError("Native preset missing or oversized: " + path.name)
    doc = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(doc, dict):
        raise NativeFixtureError("Invalid native preset.")
    return doc


def resolved_preset(path, *, depth=0, seen=()):
    """Resolve parents within the exact official Anycubic vendor and preset kind."""
    if depth >= 12 or path in seen:
        raise NativeFixtureError("Native preset ancestry invalid.")
    obj = load_native(path)
    parent = obj.pop("inherits", None)
    if not parent:
        return obj
    if not isinstance(parent, str) or len(parent) > 200:
        raise NativeFixtureError("Invalid parent preset identity.")
    matches = [candidate for candidate in path.parent.glob("*.json")
               if candidate.stem == parent and not candidate.is_symlink()]
    if len(matches) != 1:
        raise NativeFixtureError("Cannot safely resolve exact native parent " + parent)
    base = resolved_preset(matches[0], depth=depth + 1, seen=(*seen, path))
    base.update(obj)
    return base


def find_exact(root, kind, model, *, preferred=None):
    folder = root / kind
    if not folder.is_dir():
        raise NativeFixtureError("No official " + kind + " presets included.")
    matches = [path for path in folder.glob("*.json")
               if model.casefold() in path.stem.casefold()
               and (preferred is None or preferred.casefold() in path.stem.casefold())]
    if not matches:
        raise NativeFixtureError("No matching native " + kind + " preset for Kobra X.")
    if kind == "machine":
        exact = [p for p in matches if p.stem.casefold() == model.casefold()]
    else:
        exact = [p for p in matches if "0.20mm standard" in p.stem.casefold()] if kind == "process" else [
            p for p in matches if p.stem.casefold().startswith("anycubic pla @")]
    if len(exact) != 1:
        raise NativeFixtureError("No unambiguous Kobra X native " + kind + " preset.")
    return exact[0]


def main():
    base = Path.cwd()
    resources = base / "squashfs-root/resources/profiles/Anycubic"
    model = "Anycubic Kobra X 0.4 nozzle"
    options = [
        find_exact(resources, "machine", model),
        find_exact(resources, "process", model),
        find_exact(resources, "filament", model),
    ]
    print("Pinned native candidate profiles:")
    for item in options:
        print(" -", item.relative_to(resources))
    with tempfile.TemporaryDirectory(prefix="anycubic-slice-") as temp:
        work = Path(temp)
        profiles = []
        for i, path in enumerate(options):
            merged = resolved_preset(path)
            target = work / ("preset%d.json" % i)
            target.write_text(json.dumps(merged, separators=(",", ":")), encoding="utf-8")
            profiles.append(target)
        model_file = Path(os.environ.get("GITHUB_WORKSPACE", "")) / "slicer_worker/fixtures/tetrahedron.stl"
        if not model_file.is_file():
            raise NativeFixtureError("MakerVault test STL unavailable.")
        runtime = base / "squashfs-root/AppRun"
        headless = os.environ.get("ANYCUBIC_PROBE_HEADLESS") == "offscreen"
        args = [
            *([] if headless else ["xvfb-run", "-a"]), str(runtime),
            "--slice", "0", "--arrange", "1", "--ensure-on-bed",
            "--load-settings", str(profiles[0]) + ";" + str(profiles[1]),
            "--load-filaments", str(profiles[2]),
            "--outputdir", str(work),
            "--export-3mf", "kobra-x-fixture.3mf",
            str(model_file),
        ]
        env = os.environ.copy()
        env.update({"HOME": str(work), "XDG_CONFIG_HOME": str(work / "config"),
                    "XDG_CACHE_HOME": str(work / "cache"), "LC_ALL": "C",
                    "WEBKIT_DISABLE_DMABUF_RENDERER": "1",
                    "QT_QPA_PLATFORM": "offscreen" if headless else "xcb",
                    "QT_OPENGL": "software", "LIBGL_ALWAYS_SOFTWARE": "1"})
        try:
            result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, timeout=150, check=False, env=env)
            output = result.stdout[-16000:].decode("utf-8", errors="replace")
            print(output, flush=True)
            print("Slice exit code:", result.returncode, flush=True)
        except subprocess.TimeoutExpired:
            print("Native candidate slice timed out", flush=True)
            return 2
        gcode = list(work.rglob("*.gcode"))
        projects = list(work.rglob("*.3mf"))
        valid = any(p.stat().st_size > 1024 and "G1" in p.read_text(
            encoding="utf-8", errors="replace") for p in gcode)
        if not valid:
            for proj in projects:
                if zipfile.is_zipfile(proj):
                    with zipfile.ZipFile(proj) as archive:
                        valid = any(name.endswith(".gcode") and
                                    b"G1" in archive.read(name) for name in archive.namelist()
                                    if name.lower().endswith(".gcode"))
                if valid:
                    break
        print("Native G-code detected:", valid, flush=True)
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as report:
            report.write("### Kobra X native single-material fixture (unapproved test runtime)\n\n")
            report.write("- Headless mode: {}\n".format("offscreen" if headless else "xvfb"))
            report.write("- CLI status: {}\n- G-code detected: {}\n".format(
                result.returncode, valid))
        return 0 if result.returncode == 0 and valid else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (NativeFixtureError, OSError, ValueError, json.JSONDecodeError) as exc:
        print("Native fixture requires follow-up:", str(exc), flush=True)
        sys.exit(1)
