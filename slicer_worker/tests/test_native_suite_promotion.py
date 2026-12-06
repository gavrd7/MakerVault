"""Reviewed suite promotion is restricted to installed exact-version runtimes."""
import hashlib
import json
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from slicer_worker.native_suite_evidence import native_suite_receipt
from slicer_worker.native_suite_promotion import promote_reviewed_suite_evidence
from slicer_worker.engine_compatibility_qualification import (
    read_qualification, qualification_record, write_qualification, FILENAME,
)
from slicer_worker.engine_store_lifecycle import IDENTITY


class ReviewedNativePromotionTests(TestCase):
    def make_version(self, store, engine="anycubicslicernext", version="2.0.0.8"):
        path = Path(store) / "versions" / engine / version
        path.mkdir(parents=True)
        binary = path / "AppRun"
        binary.write_bytes(b"#!/bin/sh\nexit 0\n")
        binary.chmod(0o755)
        digest = hashlib.sha256(binary.read_bytes()).hexdigest()
        (path / IDENTITY).write_text(json.dumps({
            "engine": engine, "version": version,
            "binary": str(binary), "binary_sha256": digest,
        }))
        write_qualification(path, qualification_record(
            engine, version, digest, cli_passed=True))
        if engine == "anycubicslicernext":
            native = path / "runtime/bin/AnycubicSlicerNext"
            native.parent.mkdir(parents=True)
            native.write_bytes(b"\x7fELFmock-official-native")
            (path / "anycubic-origin.json").write_text(json.dumps({
                "source": "official-anycubic-apt",
                "application_version": version,
                "native_elf_sha256": hashlib.sha256(native.read_bytes()).hexdigest(),
                "package_sha256": "c" * 64,
            }))
        return path, digest

    def report(self, version, digest):
        suites = {
            "anycubic-kobra-x-worker-stl": True,
            "anycubic-kobra-x-3mf": True,
            # The official 3MF suite alone proves only basic material output.
            # Colour painting needs an independent native facet-effect proof.
            "anycubic-colour-facets": True,
            "anycubic-painted-negative-cutout": False,
        }
        return {
            "qualification": native_suite_receipt(
                "anycubicslicernext", version, digest, suites),
            "suite_results": suites,
            "source_binary_sha256": hashlib.sha256(
                b"\x7fELFmock-official-native").hexdigest(),
            "official_package_sha256": "c" * 64,
            "installation_approved": False,
        }

    def test_explicit_review_updates_only_matching_installed_binary(self):
        with TemporaryDirectory() as directory:
            store = Path(directory)
            root, digest = self.make_version(store)
            report = self.report("2.0.0.8", digest)
            with patch("slicer_worker.native_suite_promotion.installed_versions",
                       return_value={"anycubicslicernext": [{
                           "version": "2.0.0.8", "binary_sha256": digest}]}):
                with self.assertRaisesRegex(ValueError, "explicit review"):
                    promote_reviewed_suite_evidence(store, report)
                result = promote_reviewed_suite_evidence(
                    store, report, reviewed=True)
            self.assertEqual(result["features"]["colour_painting"], "passed")
            self.assertEqual(result["features"]["negative_volumes"], "failed")
            self.assertEqual(result["features"]["combined_features"], "not_tested")
            self.assertEqual(result["features"]["flush_volume_effect"], "not_tested")
            self.assertFalse(result["complete_feature_parity"])
            self.assertEqual(
                read_qualification(store, "anycubicslicernext", "2.0.0.8", digest),
                result)
            self.assertTrue(stat.S_IMODE((root / FILENAME).stat().st_mode) & stat.S_IROTH)
            # Even after an authentic suite, a changed publisher ELF cannot
            # inherit its prior native feature qualification.
            (root / "runtime/bin/AnycubicSlicerNext").write_bytes(
                b"\x7fELFaltered-native-runtime")
            with patch("slicer_worker.native_suite_promotion.installed_versions",
                       return_value={"anycubicslicernext": [{
                           "version": "2.0.0.8", "binary_sha256": digest}]}):
                with self.assertRaisesRegex(ValueError, "vendor executable provenance"):
                    promote_reviewed_suite_evidence(store, report, reviewed=True)

    def test_forged_or_wrong_version_evidence_never_promotes(self):
        with TemporaryDirectory() as directory:
            store = Path(directory)
            root, digest = self.make_version(store)
            report = self.report("2.0.0.8", digest)
            inventory = {"anycubicslicernext": [{
                "version": "2.0.0.8", "binary_sha256": digest}]}
            with patch("slicer_worker.native_suite_promotion.installed_versions",
                       return_value=inventory):
                variations = []
                changes = json.loads(json.dumps(report))
                changes["qualification"]["features"]["flush_volume_effect"] = "passed"
                variations.append(changes)
                changes = json.loads(json.dumps(report))
                changes["source_binary_sha256"] = "d" * 64
                variations.append(changes)
                changes = json.loads(json.dumps(report))
                changes["qualification"]["version"] = "2.0.0.9"
                variations.append(changes)
                changes = json.loads(json.dumps(report))
                changes["suite_results"]["orca-native-stl"] = True
                variations.append(changes)
                for variation in variations:
                    with self.subTest(changed=variation), self.assertRaises(ValueError):
                        promote_reviewed_suite_evidence(
                            store, variation, reviewed=True)
            self.assertEqual(
                read_qualification(store, "anycubicslicernext", "2.0.0.8", digest)
                ["features"]["colour_painting"], "not_tested")

    def test_generic_engine_can_promote_a_real_extrusion_fixture_only(self):
        with TemporaryDirectory() as directory:
            store = Path(directory)
            _, digest = self.make_version(store, engine="orcaslicer", version="2.5.4")
            suites = {"orca-native-stl": True}
            report = {
                "qualification": native_suite_receipt(
                    "orcaslicer", "2.5.4", digest, suites),
                "suite_results": suites,
            }
            with patch("slicer_worker.native_suite_promotion.installed_versions",
                       return_value={"orcaslicer": [
                           {"version": "2.5.4", "binary_sha256": digest}]}):
                result = promote_reviewed_suite_evidence(
                    store, report, reviewed=True)
            self.assertEqual(result["features"]["single_material_gcode"], "passed")
            self.assertEqual(result["features"]["multi_material_gcode"], "not_tested")

    def test_community_promotion_requires_matching_full_payload(self):
        from slicer_worker.anycubic_community_inspection import inspect_tree, native_manifest_sha256
        with TemporaryDirectory() as directory:
            store = Path(directory)
            root, digest = self.make_version(store, version="2.0.0.7")
            native = root / "runtime/bin/AnycubicSlicerNext"
            (root / "runtime/lib").mkdir()
            (root / "runtime/resources/profiles").mkdir(parents=True)
            (root / "runtime/resources/build-version.txt").write_text("2.0.0.7")
            import struct
            original_native = bytearray(64)
            original_native[:7] = b"\x7fELF\x02\x01\x01"
            struct.pack_into("<H", original_native, 18, 62)
            native.write_bytes(original_native)
            manifest = native_manifest_sha256(inspect_tree(root / "runtime", "2.0.0.7")["files"])
            archive_sha = "df56cbca6ff6a2b7c148b03e717e345ec2744285e4b841d7afc83ce8344ab5bf"
            (root / "anycubic-origin.json").write_text(json.dumps({
                "source": "community-anycubic-appimage",
                "provider": "MineTech13/anycubic-slicer-next",
                "application_version": "2.0.0.7",
                "native_elf_sha256": hashlib.sha256(native.read_bytes()).hexdigest(),
                "archive_sha256": archive_sha, "archive_size": 144144888,
                "payload_manifest_sha256": manifest,
            }))
            suites = {"anycubic-kobra-x-worker-stl": True,
                      "anycubic-painted-negative-cutout": True,
                      "anycubic-directional-flush": False}
            report = {
                "qualification": native_suite_receipt(
                    "anycubicslicernext", "2.0.0.7", digest, suites),
                "suite_results": suites,
                "source_binary_sha256": hashlib.sha256(native.read_bytes()).hexdigest(),
                "community_archive_sha256": archive_sha,
                "community_provider": "MineTech13/anycubic-slicer-next",
                "payload_manifest_sha256": manifest,
                "installation_approved": False,
            }
            with patch.dict("slicer_worker.anycubic_community_policy.REVIEWED_NATIVE_ELF",
                            {("MineTech13/anycubic-slicer-next", "2.0.0.7"):
                             report["source_binary_sha256"]}), patch(
                       "slicer_worker.native_suite_promotion.installed_versions",
                       return_value={"anycubicslicernext": [{
                           "version": "2.0.0.7", "binary_sha256": digest}]}):
                result = promote_reviewed_suite_evidence(store, report, reviewed=True)
                self.assertEqual(result["features"]["negative_volumes"], "passed")
                self.assertEqual(result["features"]["flush_volume_effect"], "failed")
                (root / "runtime/resources/new-library.so").write_bytes(b"changed")
                with self.assertRaisesRegex(ValueError, "payload was modified"):
                    promote_reviewed_suite_evidence(store, report, reviewed=True)
