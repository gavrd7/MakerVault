"""Privileged, explicit promotion of reviewed exact-runtime compatibility evidence.

This module is not exposed over the installer HTTP API. A successful CI job
is a review artifact, not implicit authorization to execute vendor code or
submit G-code to real printers.
"""
import json
import os
from pathlib import Path
import tempfile

from .engine_compatibility_qualification import (
    FILENAME, read_qualification,
)
from .engine_store_lifecycle import installed_versions, IDENTITY
from .engine_store_admin import _sha256
from .native_suite_evidence import native_suite_receipt


def promote_reviewed_suite_evidence(store, report, *, reviewed=False):
    """Update per-version feature *reporting* after an operator reviews CI evidence.

    The supplied suites must reproduce exactly the reported feature outcomes,
    the active installer-managed executable must match its recorded SHA, and
    the installed runtime's initial qualification receipt must be valid.
    No browser API calls this function. Worker/backend feature gates remain
    independently enforced, especially for printer submission.
    """
    if reviewed is not True or not isinstance(report, dict):
        raise ValueError("Native suite promotion requires explicit review.")
    if set(report) not in (
        {"qualification", "suite_results"},
        {"qualification", "suite_results", "source_binary_sha256",
         "official_package_sha256", "installation_approved"},
        {"qualification", "suite_results", "source_binary_sha256",
         "community_archive_sha256", "community_provider",
         "payload_manifest_sha256", "installation_approved"}):
        raise ValueError("Unrecognized native suite review envelope.")
    candidate = report.get("qualification")
    suites = report.get("suite_results")
    if not isinstance(candidate, dict) or not isinstance(suites, dict):
        raise ValueError("Invalid native suite evidence.")
    engine, version, digest = (candidate.get("engine"), candidate.get("version"),
                               candidate.get("binary_sha256"))
    expected = native_suite_receipt(engine, version, digest, suites)
    if candidate != expected:
        raise ValueError("Native suite evidence does not match tested feature categories.")
    # An Anycubic review must bind exactly one independently checked source.
    official_envelope = {"qualification", "suite_results",
                         "source_binary_sha256", "official_package_sha256",
                         "installation_approved"}
    community_envelope = {"qualification", "suite_results",
                          "source_binary_sha256", "community_archive_sha256",
                          "community_provider", "payload_manifest_sha256",
                          "installation_approved"}
    if engine == "anycubicslicernext":
        if (set(report) not in (official_envelope, community_envelope)
                or report["installation_approved"] is not False):
            raise ValueError("Anycubic exact distribution provenance is required.")
    elif set(report) != {"qualification", "suite_results"}:
        raise ValueError("Unexpected native source identity for this engine.")

    base = Path(store) / "versions" / engine / version
    if any(path.is_symlink() for path in (
            Path(store), Path(store) / "versions",
            base.parent, base, base / IDENTITY, base / FILENAME)):
        raise ValueError("Unsafe native engine installation directory.")
    inventory = installed_versions(store).get(engine, [])
    if not any(row["version"] == version and row["binary_sha256"] == digest
               for row in inventory):
        raise ValueError("Native qualification does not match an installed version.")
    identity = base / IDENTITY
    if not identity.is_file():
        raise ValueError("Native qualification requires a managed engine identity.")
    row = json.loads(identity.read_text(encoding="utf-8"))
    executable = Path(row["binary"])
    if (_sha256(executable) != digest
            or not executable.resolve(strict=True).is_relative_to(base.resolve(strict=True))):
        raise ValueError("Installed native executable differs from reviewed evidence.")
    old = read_qualification(store, engine, version, digest)
    if old is None:
        raise ValueError("Missing baseline native qualification evidence.")

    if engine == "anycubicslicernext":
        origin = base / "anycubic-origin.json"
        if origin.is_symlink() or not origin.is_file() or origin.stat().st_size > 4096:
            raise ValueError("Original official Anycubic package evidence is absent.")
        provenance = json.loads(origin.read_text(encoding="utf-8"))
        native_elf = base / "runtime/bin/AnycubicSlicerNext"
        if (provenance.get("native_elf_sha256") != report["source_binary_sha256"]
                or provenance.get("application_version") != version
                or native_elf.is_symlink() or not native_elf.is_file()
                or not native_elf.resolve(strict=True).is_relative_to(base.resolve(strict=True))
                or _sha256(native_elf) != provenance.get("native_elf_sha256")):
            raise ValueError("Anycubic native vendor executable provenance does not match.")
        if set(report) == official_envelope:
            if (provenance.get("source") != "official-anycubic-apt"
                    or provenance.get("package_sha256") != report["official_package_sha256"]):
                raise ValueError("Official native vendor executable provenance does not match.")
        else:
            from .anycubic_community_policy import REVIEWED_ARCHIVES, REVIEWED_NATIVE_ELF
            from .anycubic_community_inspection import inspect_tree, native_manifest_sha256
            approved = REVIEWED_ARCHIVES.get((report["community_provider"], version))
            if (provenance.get("source") != "community-anycubic-appimage"
                    or approved is None
                    or report["community_archive_sha256"] != approved[0]
                    or report["source_binary_sha256"] != REVIEWED_NATIVE_ELF.get(
                        (report["community_provider"], version))
                    or provenance.get("archive_sha256") != approved[0]
                    or provenance.get("archive_size") != approved[1]
                    or provenance.get("provider") != report["community_provider"]
                    or provenance.get("payload_manifest_sha256") != report["payload_manifest_sha256"]):
                raise ValueError("Reviewed community archive identity does not match.")
            observed = inspect_tree(base / "runtime", version)
            if (native_manifest_sha256(observed["files"]) != report["payload_manifest_sha256"]
                    or observed["native_elf_sha256"] != report["source_binary_sha256"]):
                raise ValueError("Reviewed community native payload was modified.")

    # Never turn a prior failed test into passed without explicit new suite
    # evidence for that feature. A new report may cover only some categories.
    upgraded = dict(old["features"])
    for key, value in expected["features"].items():
        if value != "not_tested":
            upgraded[key] = value
    expected["features"] = upgraded
    expected["complete_feature_parity"] = all(
        value == "passed" for value in upgraded.values())
    filename = base / FILENAME
    fd, temp_name = tempfile.mkstemp(prefix=".native-compat-", dir=base)
    try:
        # Installer creates the reviewed receipt; the separate worker UID
        # needs read-only access to feature reporting, never write access.
        os.fchmod(fd, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            json.dump(expected, output, separators=(",", ":"), sort_keys=True)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temp_name, filename)
    finally:
        Path(temp_name).unlink(missing_ok=True)
    return expected


def main(argv=None):
    """Installer-UID command, intentionally not exposed as a web/API action."""
    import argparse
    parser = argparse.ArgumentParser(
        description="Apply manually reviewed real native-slicer CI evidence")
    parser.add_argument("--store", default="/opt/engine-store")
    parser.add_argument("--evidence", required=True,
                        help="Local downloaded official suite artifact JSON")
    parser.add_argument("--reviewed", action="store_true",
                        help="Explicitly attest that the exact-native fixture evidence was reviewed")
    options = parser.parse_args(argv)
    report_path = Path(options.evidence)
    if (report_path.is_symlink() or not report_path.is_file()
            or not 0 < report_path.stat().st_size <= 8192):
        parser.error("Missing or oversized native acceptance evidence.")
    report = json.loads(report_path.read_text(encoding="utf-8"))
    result = promote_reviewed_suite_evidence(
        options.store, report, reviewed=options.reviewed)
    # Do not output vendor paths, private G-code, per-user material presets,
    # or the whole binary identity to the console.
    print("Reviewed native compatibility evidence promoted:",
          result["engine"], result["version"])


if __name__ == "__main__":
    main()
