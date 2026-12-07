#!/usr/bin/env python3
"""Real-archive Anycubic installer lifecycle acceptance in disposable CI store.

No live server, printer, Docker socket, network download or user data. This
exercises the production installation code against the same pinned release
whose native features were just probed, not a stubbed-out staging routine.
"""
import json
import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch

from slicer_worker import engine_installer_service as installer
from slicer_worker.anycubic_community_distribution import community_candidates
from slicer_worker.anycubic_community_policy import (
    REVIEWED_ARCHIVES, eligible_community_candidates,
)
from slicer_worker.anycubic_native_identity import verify_anycubic_native_elf
from slicer_worker.engine_compatibility_qualification import (
    installed_native_features_pass, read_qualification,
)
from slicer_worker.engine_store_admin import _manifest, _sha256
from slicer_worker.engine_store_lifecycle import (
    activate_installed, installed_versions, uninstall_engine,
)
from slicer_worker.native_suite_promotion import promote_reviewed_suite_evidence
from slicer_worker.anycubic_profile_service import read_installed_anycubic_catalogue

PROVIDER = "MineTech13/anycubic-slicer-next"
VERSION = "2.0.0.7"


def candidate():
    sha, size = REVIEWED_ARCHIVES[(PROVIDER, VERSION)]
    tag = "v" + VERSION
    name = f"AnycubicSlicer-{VERSION}-x86_64.AppImage"
    release = {
        "draft": False, "prerelease": False, "tag_name": tag,
        "assets": [{"name": name, "digest": "sha256:" + sha, "size": size,
                    "browser_download_url":
                        f"https://github.com/{PROVIDER}/releases/download/{tag}/{name}"}],
    }
    rows = eligible_community_candidates(community_candidates(PROVIDER, [release]))
    if len(rows) != 1:
        raise ValueError("Pinned release does not match community policy.")
    return rows[0]


def accept(archive, evidence, output):
    archive = Path(archive)
    report = json.loads(Path(evidence).read_text(encoding="utf-8"))
    release = candidate()
    with tempfile.TemporaryDirectory(prefix="anycubic-install-ci-") as tmp:
        store = Path(tmp) / "engine-store"
        store.mkdir()
        # The real installer will verify the copied archive digest and bytes.
        # Prevent any downloader, printer service or GitHub API access.
        def local_download(selected, destination, progress):
            if selected != release:
                raise ValueError("Installer selected a different source.")
            shutil.copyfile(archive, destination)
            progress(60)

        statuses = []
        with (patch.object(installer, "STORE", store),
              patch.object(installer, "_download", side_effect=local_download),
              patch.object(installer, "_write_operation",
                           side_effect=lambda op_id, **kw: statuses.append(kw))):
            installer._install_community_anycubic("disposable-test", release)

        if not statuses or statuses[-1].get("status") != "completed":
            raise ValueError("Production community installer did not complete.")
        versions = installed_versions(store).get("anycubicslicernext", [])
        if len(versions) != 1:
            raise ValueError("Community runtime not present in installed inventory.")
        installed = versions[0]
        if (installed.get("version") != VERSION
                or installed.get("source") != "community-anycubic-appimage"
                or installed.get("provider") != PROVIDER
                or installed.get("active") is not True):
            raise ValueError("Installed source identity or activation differs.")
        active = _manifest(store)["engines"]["anycubicslicernext"]
        launcher = store / "versions/anycubicslicernext" / VERSION / "runtime/AppRun"
        if _sha256(launcher) != active["binary_sha256"]:
            raise ValueError("Actual installed launch wrapper digest differs.")
        def digest_file(path, _size, _mtime, _inode):
            return _sha256(Path(path))
        if not verify_anycubic_native_elf(
                store, VERSION, launcher, digest_file=digest_file):
            raise ValueError("Installed native executable/profile identity failed.")
        # Verify the real installed source serves native printer models
        # through the same authenticated, read-only path used for bed artwork.
        vendors = read_installed_anycubic_catalogue(store, {
            "engine": "anycubicslicernext", "version": VERSION,
            "kind": "printer", "action": "vendors",
        })
        if (vendors.get("source") != "community-anycubic-appimage"
                or not isinstance(vendors.get("vendors"), list)
                or "Anycubic" not in vendors["vendors"]):
            raise ValueError("Installed Anycubic printer resources were not discoverable.")
        models = read_installed_anycubic_catalogue(store, {
            "engine": "anycubicslicernext", "version": VERSION,
            "kind": "printer", "action": "models", "vendor": "Anycubic",
        })
        if (models.get("source") != "community-anycubic-appimage"
                or not isinstance(models.get("models"), list)
                or not models["models"]):
            raise ValueError("Installed Anycubic native printer models were not discoverable.")
        qualification = read_qualification(
            store, "anycubicslicernext", VERSION, active["binary_sha256"])
        # For this exact pinned source the reviewed native fixture was
        # explicitly approved in source control. A new version or community
        # packager must not inherit these receipts. Full physical approval
        # and the known failed effects are still withheld.
        if (not qualification or
                qualification["features"]["multi_material_gcode"] != "passed"
                or qualification["features"]["negative_volumes"] != "passed"
                or qualification["features"]["semantic_paint_combinations"] != "passed"
                or qualification["features"]["two_model_painted_semantics"] != "passed"
                or qualification["features"]["two_model_painted_shared_layers"] != "passed"
                or qualification["features"]["two_model_painted_independent_layers"] != "passed"
                or qualification["features"]["combined_features"] != "failed"
                or qualification["features"]["flush_volume_effect"] != "failed"
                or qualification["features"]["printer_submission"] != "not_tested"):
            raise ValueError("Exact community software evidence was not correctly installed.")
        configured = {"anycubicslicernext": active}
        if not installed_native_features_pass(
                store, configured, "anycubicslicernext", VERSION,
                frozenset(("single_material_gcode", "multi_material_gcode"))):
            raise ValueError("Reviewed native software project was not admitted.")

        # Review promotion is exercised ONLY within this temporary test store
        # and does not imply any production approval or physical printer grant.
        result = promote_reviewed_suite_evidence(store, report, reviewed=True)
        if (result["binary_sha256"] != active["binary_sha256"]
                or result["features"]["printer_submission"] == "passed"):
            raise ValueError("Community promotion escaped its offline scope.")
        if not installed_native_features_pass(
                store, configured, "anycubicslicernext", VERSION,
                frozenset(("single_material_gcode", "multi_material_gcode"))):
            raise ValueError("Approved exact-native software features were not admitted.")
        if installed_native_features_pass(
                store, configured, "anycubicslicernext", VERSION, frozenset(("combined_features",))):
            raise ValueError("Unverified native feature combinations were admitted.")
        if installed_native_features_pass(
                store, configured, "anycubicslicernext", VERSION, frozenset(("printer_submission",))):
            raise ValueError("Community package incorrectly permits physical submission.")

        # A forged future version or archive identity cannot replace this install.
        try:
            activate_installed(store, "anycubicslicernext", "2.0.0.8")
        except ValueError:
            pass
        else:
            raise ValueError("Uninstalled future version was activated.")
        repeat = []
        with (patch.object(installer, "STORE", store),
              patch.object(installer, "_download",
                           side_effect=lambda *args: repeat.append(args)),
              patch.object(installer, "_write_operation",
                           side_effect=lambda op_id, **kw: statuses.append(kw))):
            installer._install_community_anycubic("duplicate-test", release)
        if repeat or statuses[-1].get("status") != "failed":
            raise ValueError("Installer overwrote an existing version.")
        uninstall_engine(store, "anycubicslicernext")
        if ("anycubicslicernext" in _manifest(store)["engines"]
                or installed_versions(store)["anycubicslicernext"]):
            raise ValueError("Installed community version not cleanly removed.")
        summary = {
            "release": VERSION, "source": PROVIDER,
            "archive_sha256": release["bundle_sha256"],
            "installed_launcher_sha256": active["binary_sha256"],
            "source_integrity": True, "installer_lifecycle": True,
            "installed_native_profile_vendors": len(vendors["vendors"]),
            "installed_native_printer_models": len(models["models"]),
            "offline_feature_receipt": True, "printer_submission_approved": False,
            "real_printer_tested": False,
        }
        Path(output).write_text(json.dumps(summary, indent=2, sort_keys=True))
        print("Community production-installer lifecycle passed in disposable store.")


def main():
    accept("slicer.AppImage", "anycubic-community-native-review.json",
           "anycubic-community-install-lifecycle.json")


if __name__ == "__main__":
    main()
