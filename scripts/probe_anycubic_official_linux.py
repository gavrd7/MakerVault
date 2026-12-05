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

import json
from slicer_worker.native_suite_evidence import native_suite_receipt
from slicer_worker.anycubic_native_effects import parse_effect_report
from slicer_worker.anycubic_feature_suite_report import parse_feature_report
from slicer_worker.anycubic_offline_readiness import (
    parse_extended_report, full_offline_readiness,
)
from slicer_worker.anycubic_display_runtime import (
    anycubic_display_command, anycubic_display_environment,
)

from slicer_worker.anycubic_release_index import (
    parse_packages_index, select_official_package, validate_official_package_url,
)
from slicer_worker.anycubic_deb_inspection import inspect_official_deb
from slicer_worker.anycubic_official_distribution import (
    official_anycubic_releases, copy_verified_official_anycubic_cache,
    load_official_anycubic_release_snapshot,
)
from slicer_worker.anycubic_native_staging import stage_verified_official_deb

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


def acquire_verified_official_probe_deb(root, *, requested_sha256=None,
                                       snapshot=None, cache_dir=None, secret=None):
    """Get immutable official APT identity + unchanged DEB without bypassing provenance.

    The live vendor index is always preferred. When unavailable, a locally
    staged official index snapshot is accepted only if its installer HMAC and
    expiry checks pass. The original DEB can be downloaded or read from the
    SHA-named vendor cache; neither route authorizes feature support.
    """
    import urllib.error
    import urllib.parse
    from slicer_worker.anycubic_release_index import AnycubicReleaseIndexError
    if requested_sha256 is not None and not re.fullmatch(r"[0-9a-f]{64}", requested_sha256):
        raise ValueError("Invalid requested original official DEB digest.")
    entries = None
    try:
        request = urllib.request.Request(PACKAGES_URL, headers={
            "User-Agent": "MakerVault-Anycubic-Probe/1", "Accept": "text/plain"})
        with urllib.request.urlopen(request, timeout=35) as response:
            if response.geturl() != PACKAGES_URL:
                raise ValueError("APT index redirected.")
            raw = response.read(8 * 1024 * 1024 + 1)
        candidates = parse_packages_index(raw)
        selection = select_official_package(candidates, package_sha256=requested_sha256)
        entries = official_anycubic_releases(raw)
        matching = [row for row in entries if
                    row["bundle_sha256"] == selection["package_sha256"]
                    and row["package_version"] == selection["package_version"]
                    and row["asset_size"] == selection["size_bytes"]
                    and row["bundle_url"] == selection["download_url"]]
        if len(matching) != 1:
            raise ValueError("Selected official package has no supported application identity.")
        release = matching[0]
    except (OSError, urllib.error.URLError) as exc:
        if snapshot is None or secret is None:
            raise ValueError(
                "Publisher APT index unavailable and no authenticated local snapshot selected.") from exc
        entries = load_official_anycubic_release_snapshot(snapshot, secret=secret)
        if not entries:
            raise ValueError(
                "Publisher APT index unavailable and cached release identity is untrusted.") from exc
        matching = [row for row in entries if
                    requested_sha256 is None or row["bundle_sha256"] == requested_sha256]
        if len(matching) != 1:
            raise ValueError("Select one exact official package SHA-256 for cached native acceptance.")
        release = matching[0]

    deb = root / "official-anycubic.deb"
    if deb.exists() or deb.is_symlink():
        raise ValueError("Official probe package destination must be fresh.")
    try:
        download_exact(release["bundle_url"], deb, release["asset_size"],
                       release["bundle_sha256"])
    except (OSError, urllib.error.URLError) as exc:
        # No arbitrary local paths or mirror assets: the original vendor
        # package must match the selected official index SHA-256/byte count.
        deb.unlink(missing_ok=True)
        if cache_dir is None or not copy_verified_official_anycubic_cache(
                release, cache_dir, deb, lambda _: None):
            raise ValueError("Official DEB download unavailable and verified package not cached.") from exc
    return release, deb


def require_fresh_native_evidence(root):
    """A previous executable's reports cannot qualify a new native binary."""
    for name in ("anycubic-native-feature-results.json",
                 "anycubic-native-effect-results.json",
                 "anycubic-native-extended-results.json"):
        path = Path(root) / name
        if path.exists() or path.is_symlink():
            raise ValueError("Official native probe requires fresh feature evidence paths.")


def official_native_baseline_passes(cli_code, stl_code, project_code, suites):
    """A passing *baseline* still reports advanced failures independently.

    This function cannot promote an installed runtime or authorize ACE
    routing; the independent native suite evidence must be reviewed.
    """
    return (cli_code == 0 and stl_code == 0 and project_code == 0
            and isinstance(suites, dict)
            and suites.get("anycubic-kobra-x-3mf") is True)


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
    release, deb = acquire_verified_official_probe_deb(
        root, requested_sha256=os.environ.get("ANYCUBIC_OFFICIAL_PACKAGE_SHA256") or None,
        snapshot=os.environ.get("ANYCUBIC_OFFICIAL_INDEX_SNAPSHOT") or None,
        cache_dir=os.environ.get("ANYCUBIC_OFFICIAL_DEB_CACHE") or None,
        secret=os.environ.get("SLICER_INSTALLER_TOKEN") or None)
    print("Official package:", release["package_version"],
          release["bundle_url"], flush=True)
    # Exercise the very same immutable, unmodified-vendor candidate layout
    # that the managed installer would later use. Never approve activation
    # merely because this one manual diagnostic succeeds.
    meta = inspect_official_deb(deb, expected_sha256=release["bundle_sha256"])
    candidate_dir = root / "candidate"
    if candidate_dir.exists() or candidate_dir.is_symlink():
        raise ValueError("Candidate probe destination must be fresh.")
    candidate = stage_verified_official_deb(
        deb, candidate_dir, expected_sha256=release["bundle_sha256"])
    app_version = candidate["application_version"]
    executable = candidate_dir / "bin/AnycubicSlicerNext"
    launcher = candidate_dir / "AppRun"
    if not launcher.is_file() or not os.access(launcher, os.X_OK):
        raise ValueError("Official DEB candidate launcher is not executable.")
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+){3}", app_version):
        raise ValueError("Vendor resource version is incompatible with managed engine identity.")
    print("Actual slicer application version:", app_version, flush=True)
    print("Staged native binary SHA-256:", candidate["binary_sha256"], flush=True)
    env = dict(os.environ)
    env.update({"HOME": str(root), "XDG_CONFIG_HOME": str(root / "config"),
                "XDG_CACHE_HOME": str(root / "cache"), "LC_ALL": "C",
                "GDK_BACKEND": "x11", "WEBKIT_DISABLE_DMABUF_RENDERER": "1"})
    libraries = [str(p) for p in (
        candidate_dir / "lib", candidate_dir / "lib/AnycubicSlicerNext",
        candidate_dir / "lib/x86_64-linux-gnu", candidate_dir / "bin",
    ) if p.is_dir()]
    env["LD_LIBRARY_PATH"] = ":".join(libraries + [env.get("LD_LIBRARY_PATH", "")])
    env = anycubic_display_environment(env)
    cwd = candidate_dir
    _, ldd = command_report("Shared-library dependencies", ["ldd", str(executable)],
                            cwd=root, env=env, timeout=15)
    code, cli = command_report("Staged official native --help via virtual display",
                               anycubic_display_command(
                                   [str(launcher), "--help"], workdir=cwd),
                               cwd=cwd, env=env, timeout=40)
    # Unlike the community-repackaged feasibility run, this executes the
    # pristine *publisher* ELF through MakerVault's native worker runner with
    # native Kobra X presets. A successful --help is not slicing qualification.
    worker_code = None
    if code == 0:
        scratch_link = root / "squashfs-root"
        if scratch_link.exists() or scratch_link.is_symlink():
            raise ValueError("Official native qualification scratch is not fresh.")
        scratch_link.symlink_to(candidate_dir, target_is_directory=True)
        workspace = Path(os.environ.get(
            "GITHUB_WORKSPACE", str(Path(__file__).resolve().parent.parent)))
        fixture = workspace / "scripts/probe_anycubic_worker_runner.py"
        if not fixture.is_file():
            raise ValueError("MakerVault native runner acceptance fixture is missing.")
        native_env = dict(env)
        native_env["PYTHONPATH"] = str(workspace)
        native_env["GITHUB_WORKSPACE"] = str(workspace)
        # The native fixture suite writes an evidence summary. Reuse the
        # caller's GitHub summary when present; otherwise write to the
        # private local probe directory for an installer/operator audit.
        native_env.setdefault(
            "GITHUB_STEP_SUMMARY", str(root / "native-feature-summary.md"))
        worker_code, _ = command_report(
            "Original official Anycubic ELF via MakerVault worker and real G-code",
            [sys.executable, str(fixture)], cwd=root, env=native_env, timeout=235)
    feature_code = None
    if worker_code == 0:
        # Never permit a previous failed run's report to masquerade as
        # evidence produced by the presently verified official executable.
        # Remove nothing silently; stale or symlinked results mean this
        # acceptance scratch cannot be trusted and must be recreated.
        require_fresh_native_evidence(root)
        features = workspace / "scripts/probe_anycubic_kobra_x_3mf.py"
        if not features.is_file():
            raise ValueError("Anycubic comprehensive native feature fixtures are missing.")
        feature_code, _ = command_report(
            "Official Anycubic Kobra X four-colour, painting, region and layer acceptance",
            [sys.executable, str(features)], cwd=root,
            env=native_env, timeout=2700)
    # Treat each native spatial outcome independently. A broad CLI exit
    # cannot approve a painted negative cutter (the research fixture has
    # failed), multi-colour modifiers, seam blockers or flush overrides.
    feature_suites = {}
    effect_suites = {}
    extended = None
    if feature_code is not None:
        feature_file = root / "anycubic-native-feature-results.json"
        if feature_file.is_file() and not feature_file.is_symlink():
            feature_suites = parse_feature_report(
                feature_file.read_bytes(), expected_version=app_version)
        elif feature_code == 0:
            raise ValueError("Official CLI succeeded without per-feature effect evidence.")
        effect_file = root / "anycubic-native-effect-results.json"
        if effect_file.is_file() and not effect_file.is_symlink():
            effect_suites = parse_effect_report(
                effect_file.read_bytes(), expected_version=app_version)
        elif feature_code == 0:
            raise ValueError("Required Anycubic A/B effect report was not produced.")
        extended_file = root / "anycubic-native-extended-results.json"
        if extended_file.is_file() and not extended_file.is_symlink():
            extended = parse_extended_report(
                extended_file.read_bytes(), expected_version=app_version)
        elif feature_code == 0:
            raise ValueError("Required Anycubic expanded-tool/flush report was not produced.")
    baseline = official_native_baseline_passes(
        code, worker_code, feature_code, feature_suites)
    full = full_offline_readiness(
        baseline=baseline, feature_suites=feature_suites,
        effect_suites=effect_suites, extended=extended)
    capacity_suites = ({"anycubic-expanded-materials-5-8": all(
        extended["capacity"][f"{count}-tools-tower-{tower}"] is True
        for count in range(5, 9) for tower in ("on", "off")),
        "anycubic-expanded-materials-9-16": all(
            extended["capacity"][f"{count}-tools-tower-{tower}"] is True
            for count in range(9, 17) for tower in ("on", "off")),
        "anycubic-two-model-support-masks": extended["independent_support"],
        "anycubic-native-tower-flush": all(extended["tower_flush_research"][key] is True
            for key in ("directional", "multiplier", "source_local_contract"))}
        if extended is not None else {})
    # Emit a bounded, exact-runtime review artifact directly from subprocess
    # return codes. This file does not grant installer or worker feature access.
    if code == 0 and worker_code is not None:
        report = native_suite_receipt(
            "anycubicslicernext", app_version,
            candidate["candidate_entrypoint_sha256"], {
                "anycubic-kobra-x-worker-stl": worker_code == 0,
                **feature_suites,
                **effect_suites,
                **capacity_suites,
            })
        evidence_path = workspace / "anycubic-official-native-evidence.json"
        evidence_path.write_text(json.dumps({
            "qualification": report,
            "suite_results": {
                "anycubic-kobra-x-worker-stl": worker_code == 0,
                **feature_suites,
                **effect_suites,
                **capacity_suites,
            },
            "source_binary_sha256": candidate["binary_sha256"],
            "official_package_sha256": candidate["package_sha256"],
            "installation_approved": False,
        }, indent=2), encoding="utf-8")
        # Retain the individual expanded-tool legs and multiplier separately
        # from the summarized exact-runtime promotion envelope.
        readiness_path = workspace / "anycubic-official-offline-readiness.json"
        readiness_path.write_text(json.dumps({
            "official_package_sha256": candidate["package_sha256"],
            "source_binary_sha256": candidate["binary_sha256"],
            "baseline_passed": baseline,
            "offline_native_checks_passed": full,
            "extended": extended,
            "physical_printer_qualified": False,
        }, indent=2), encoding="utf-8")
        print("Exact-version native evidence report written (review only).", flush=True)
    print("Probe conclusion: native CLI {}, worker STL {}, advanced 3MF {}.".format(
          code, worker_code, feature_code), flush=True)

    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as report:
            report.write("### Anycubic Slicer Next official binary probe\n\n")
            report.write("- DEB: {} (SHA-256 verified)\n".format(meta["version"]))
            report.write("- Application: {}\n".format(app_version))
            report.write("- CLI exit: {}\n".format(code))
            report.write("- Verified worker fixture exit: {}\n".format(worker_code))
            report.write("- Advanced native 3MF feature suite exit: {}\n".format(feature_code))
            if feature_suites:
                report.write("- Independent native feature checks (not printer approval):\n")
                for name, passed in sorted(feature_suites.items()):
                    report.write("  - {}: {}\n".format(
                        name, "PASS" if passed else "FAIL"))
            if effect_suites:
                for name, passed in sorted(effect_suites.items()):
                    report.write("  - {}: {}\n".format(
                        name, "PASS" if passed else "FAIL"))
            report.write("- Missing libraries: {}\n".format(
                ", ".join(x for x in ldd.splitlines() if "not found" in x) or "none reported"))
            if extended:
                for name, passed in sorted(extended["capacity"].items()):
                    report.write("  - {}: {}\n".format(name, "PASS" if passed else "FAIL"))
                report.write("  - Independent two-model support: {}\n".format(
                    "PASS" if extended["independent_support"] else "FAIL"))
                report.write("  - Flush multiplier: {}\n".format(
                    "PASS" if extended["flush_multiplier"] else "FAIL"))
                for name, passed in sorted(extended["tower_flush_research"].items()):
                    report.write("  - Alternate native tower purge (research only), {}: {}\n".format(
                        name, "PASS" if passed else "FAIL"))
            report.write("- Native baseline: {}\n".format("PASS" if baseline else "FAIL"))
            report.write("- Full tested offline native checks: {}\n".format(
                "PASS" if full else "NOT QUALIFIED"))
            report.write("- Runtime activation: **not approved**\n")
    # A baseline-only pass remains useful review evidence, but is not a
    # successful full offline acceptance check for this open integration.
    return 0 if full else 1


if __name__ == "__main__":
    sys.exit(main())
