"""Run a bounded official Anycubic native Linux CLI probe on disposable CI.

This does not install the package, modify MakerVault engine store, or approve
the engine. It checks exact APT SHA-256 and resolves executable dependencies.
"""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.request

from slicer_worker.anycubic_release_index import (
    parse_packages_index, select_official_package, validate_official_package_url,
)
from slicer_worker.anycubic_deb_inspection import inspect_official_deb

PACKAGES_URL = ("https://cdn-universe-slicer.anycubic.com/prod/"
                "dists/noble/main/binary-amd64/Packages")
MAX_BYTES = 1024 * 1024 * 1024


def download_exact(url, dest, count, sha):
    validate_official_package_url(url)
    request = urllib.request.Request(url, headers={"User-Agent": "MakerVault-Anycubic-Probe/1"})
    total = 0
    digest = hashlib.sha256()
    with urllib.request.urlopen(request, timeout=45) as response, dest.open("xb") as target:
        if response.geturl() != url:
            raise ValueError("Anycubic package redirected from the pinned official URL.")
        while block := response.read(1024 * 1024):
            total += len(block)
            if total > MAX_BYTES or total > count:
                raise ValueError("Anycubic DEB exceeded APT byte count.")
            digest.update(block)
            target.write(block)
    if total != count or digest.hexdigest() != sha:
        raise ValueError("Anycubic DEB mismatches its official APT package identity.")


def command_report(label, argv, *, cwd, env, timeout=30):
    try:
        outcome = subprocess.run(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 timeout=timeout, check=False)
        output = outcome.stdout[:12000].decode("utf-8", errors="replace")
        print("== {} (exit {}) ==\n{}".format(label, outcome.returncode, output), flush=True)
        return outcome.returncode, output
    except (OSError, subprocess.TimeoutExpired) as exc:
        print("== {} ({}) ==".format(label, type(exc).__name__), flush=True)
        return None, str(exc)


def main():
    root = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "makervault-anycubic-probe"
    root.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(PACKAGES_URL, headers={
        "User-Agent": "MakerVault-Anycubic-Probe/1", "Accept": "text/plain"})
    with urllib.request.urlopen(request, timeout=35) as response:
        if response.geturl() != PACKAGES_URL:
            raise ValueError("APT index redirected.")
        raw = response.read(8 * 1024 * 1024 + 1)
    candidates = parse_packages_index(raw)
    release = select_official_package(
        candidates, package_sha256=os.environ.get("ANYCUBIC_OFFICIAL_PACKAGE_SHA256") or None)
    print("APT candidates:", len(candidates), flush=True)
    print("Official package:", release["package_version"], release["filename"], flush=True)
    deb = root / "official-anycubic.deb"
    if deb.exists():
        deb.unlink()
    download_exact(release["download_url"], deb, release["size_bytes"],
                   release["package_sha256"])
    meta = inspect_official_deb(deb, expected_sha256=release["package_sha256"])
    extracted = root / "extracted"
    extracted.mkdir(exist_ok=True)
    subprocess.run(["dpkg-deb", "--extract", str(deb), str(extracted)],
                   timeout=90, check=True)
    resource_dir = extracted / "usr/share/AnycubicSlicerNext/resources"
    version_file = resource_dir / "build-version.txt"
    if not version_file.is_file():
        raise ValueError("Vendor package did not include required resources/build-version.txt.")
    app_version = version_file.read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+){2,4}", app_version):
        raise ValueError("Vendor resource version is malformed.")
    executable = extracted / "usr/bin/AnycubicSlicerNext"
    if not executable.is_file() or executable.is_symlink():
        raise ValueError("Vendor native executable missing.")
    print("Actual slicer application version:", app_version, flush=True)
    env = dict(os.environ)
    env.update({"HOME": str(root), "XDG_CONFIG_HOME": str(root / "config"),
                "XDG_CACHE_HOME": str(root / "cache"), "LC_ALL": "C",
                "GDK_BACKEND": "x11", "WEBKIT_DISABLE_DMABUF_RENDERER": "1"})
    libraries = [str(p) for p in (extracted / "usr/lib", extracted / "usr/lib/AnycubicSlicerNext",
                                  extracted / "usr/lib/x86_64-linux-gnu")
                 if p.is_dir()]
    env["LD_LIBRARY_PATH"] = ":".join(libraries + [env.get("LD_LIBRARY_PATH", "")])
    cwd = extracted / "usr/share/AnycubicSlicerNext"
    if not cwd.is_dir():
        cwd = executable.parent
    _, ldd = command_report("Shared-library dependencies", ["ldd", str(executable)],
                            cwd=root, env=env, timeout=15)
    code, cli = command_report("Native --help via virtual display",
                               ["xvfb-run", "-a", str(executable), "--help"],
                               cwd=cwd, env=env, timeout=40)
    print("Probe conclusion: package verified, CLI {} (not runtime approved).".format(
          "responded" if code == 0 else "requires further adaptation"), flush=True)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as report:
            report.write("### Anycubic Slicer Next official binary probe\n\n")
            report.write("- DEB: {} (SHA-256 verified)\n".format(meta["version"]))
            report.write("- Application: {}\n".format(app_version))
            report.write("- CLI exit: {}\n".format(code))
            report.write("- Missing libraries: {}\n".format(
                ", ".join(x for x in ldd.splitlines() if "not found" in x) or "none reported"))
            report.write("- Runtime activation: **not approved**\n")
    # This manual official-binary diagnostic must not report a green run when
    # the original publisher executable could not start. Never interpret a
    # community-packaged CLI result as a substitute.
    return 0 if code == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
