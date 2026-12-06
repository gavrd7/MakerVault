#!/usr/bin/env python3
"""Assemble REVIEW-ONLY community native evidence from one completed CI job.

Only invoke after successful exact-archive stage, single-STL worker run and
comprehensive feature fixture. No live engine-store mutation occurs here.
"""
import json
from pathlib import Path

from slicer_worker.anycubic_community_policy import REVIEWED_ARCHIVES, REVIEWED_NATIVE_ELF
from slicer_worker.anycubic_feature_suite_report import parse_feature_report
from slicer_worker.anycubic_native_effects import parse_effect_report
from slicer_worker.anycubic_offline_readiness import parse_extended_report
from slicer_worker.native_suite_evidence import native_suite_receipt
from slicer_worker.anycubic_community_inspection import native_manifest_sha256


def assemble_community_evidence(candidate, feature_raw, effect_raw, extended_raw, *,
                                provider, archive_sha, worker_passed):
    if (not isinstance(candidate, dict)
            or candidate.get("publisher_signature_verified") is not False
            or candidate.get("runtime_approved") is not False
            or worker_passed is not True):
        raise ValueError("Community evidence requires successful exact-native research steps.")
    version = candidate.get("application_version")
    if not isinstance(version, str) or REVIEWED_ARCHIVES.get(
            (provider, version), (None,))[0] != archive_sha:
        raise ValueError("Community research archive does not match reviewed source.")
    if (candidate.get("archive_sha256") != archive_sha
            or candidate.get("native_elf_sha256") != REVIEWED_NATIVE_ELF.get(
                (provider, version))):
        raise ValueError("Community stage archive or native ELF identity differs.")
    staged = candidate.get("staged_files")
    digest = candidate.get("launcher_sha256")
    if (not isinstance(staged, dict) or not isinstance(digest, str)
            or len(digest) != 64 or "AppRun" not in staged
            or staged["AppRun"].get("sha256") != digest
            or native_manifest_sha256(staged) != candidate.get("payload_manifest_sha256")
            or staged.get("bin/AnycubicSlicerNext", {}).get("sha256")
                != candidate.get("native_elf_sha256")):
        raise ValueError("Community staged executable and resource evidence is incomplete.")
    features = parse_feature_report(feature_raw, expected_version=version)
    effects = parse_effect_report(effect_raw, expected_version=version)
    extended = parse_extended_report(extended_raw, expected_version=version)
    capacity = extended["capacity"]
    capacity_suites = {
        "anycubic-expanded-materials-5-8": all(
            capacity[f"{count}-tools-tower-{tower}"] is True
            for count in range(5, 9) for tower in ("on", "off")),
        "anycubic-expanded-materials-9-16": all(
            capacity[f"{count}-tools-tower-{tower}"] is True
            for count in range(9, 17) for tower in ("on", "off")),
        "anycubic-two-model-support-masks": extended["independent_support"],
        "anycubic-native-tower-flush": all(
            extended["tower_flush_research"][key] is True
            for key in ("directional", "multiplier", "source_local_contract")),
    }
    suites = {"anycubic-kobra-x-worker-stl": True, **features, **effects, **capacity_suites}
    return {
        "qualification": native_suite_receipt(
            "anycubicslicernext", version, digest, suites),
        "suite_results": suites,
        "source_binary_sha256": candidate["native_elf_sha256"],
        "community_archive_sha256": archive_sha,
        "community_provider": provider,
        "payload_manifest_sha256": candidate["payload_manifest_sha256"],
        "installation_approved": False,
    }


def main():
    root = Path.cwd()
    candidate = json.loads((root / "community-candidate.json").read_text(encoding="utf-8"))
    report = assemble_community_evidence(
        candidate,
        (root / "anycubic-native-feature-results.json").read_bytes(),
        (root / "anycubic-native-effect-results.json").read_bytes(),
        (root / "anycubic-native-extended-results.json").read_bytes(),
        provider="MineTech13/anycubic-slicer-next",
        archive_sha="df56cbca6ff6a2b7c148b03e717e345ec2744285e4b841d7afc83ce8344ab5bf",
        worker_passed=True)
    target = root / "anycubic-community-native-review.json"
    with target.open("x", encoding="utf-8") as out:
        json.dump(report, out, sort_keys=True, indent=2)
    print("Community native review artifact written; no installer or printer approval.")


if __name__ == "__main__":
    main()
