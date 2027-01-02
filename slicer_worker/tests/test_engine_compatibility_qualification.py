"""Seven-engine version-scoped compatibility reporting, not runtime admission."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from slicer_worker.engine_registry import SUPPORTED
from slicer_worker.engine_compatibility_qualification import (
    FEATURES, qualification_record, write_qualification,
    read_qualification, installed_qualification_reports, FILENAME,
    ANYCUBIC_REVIEWED_NATIVE_3MF, installed_native_features_pass,
)


class NativeEngineCompatibilityTests(TestCase):
    def test_every_engine_uses_identical_feature_categories_and_fail_closed_defaults(self):
        self.assertEqual(len(SUPPORTED), 7)
        for engine in SUPPORTED:
            with self.subTest(engine=engine):
                receipt = qualification_record(
                    engine, "2.0.0.7", "a" * 64, cli_passed=True)
                self.assertEqual(set(receipt["features"]), set(FEATURES))
                self.assertEqual(set(receipt["features"].values()), {"not_tested"})
                self.assertFalse(receipt["complete_feature_parity"])
                self.assertEqual(receipt["cli_startup"], "passed")

    def test_worker_admits_only_reviewed_active_version_binary(self):
        with TemporaryDirectory() as folder:
            store = Path(folder)
            version = "2.0.0.8"
            stage = store / "versions/anycubicslicernext" / version
            stage.mkdir(parents=True)
            receipt = qualification_record(
                "anycubicslicernext", version, "a" * 64,
                cli_passed=True, single_material_gcode=True,
                feature_results={feature: "passed"
                    for feature in ANYCUBIC_REVIEWED_NATIVE_3MF
                    if feature != "single_material_gcode"})
            write_qualification(stage, receipt)
            active = {"anycubicslicernext": {
                "version": version, "binary_sha256": "a" * 64}}
            self.assertTrue(installed_native_features_pass(
                store, active, "anycubicslicernext", version,
                ANYCUBIC_REVIEWED_NATIVE_3MF))
            self.assertFalse(installed_native_features_pass(
                store, active, "anycubicslicernext", "2.0.0.9",
                ANYCUBIC_REVIEWED_NATIVE_3MF))
            self.assertFalse(installed_native_features_pass(
                store, {"anycubicslicernext": {
                    "version": version, "binary_sha256": "b" * 64}},
                "anycubicslicernext", version, ANYCUBIC_REVIEWED_NATIVE_3MF))
            # A future official binary can qualify basic 3MF material
            # deposition independently of a failed negative cutout.
            # Requesting the negative feature itself must still fail closed.
            receipt["features"]["negative_volumes"] = "not_tested"
            (stage / FILENAME).write_text(json.dumps(receipt))
            self.assertTrue(installed_native_features_pass(
                store, active, "anycubicslicernext", version,
                ANYCUBIC_REVIEWED_NATIVE_3MF))
            self.assertFalse(installed_native_features_pass(
                store, active, "anycubicslicernext", version,
                ANYCUBIC_REVIEWED_NATIVE_3MF | {"negative_volumes"}))
            receipt["features"]["multi_material_gcode"] = "not_tested"
            (stage / FILENAME).write_text(json.dumps(receipt))
            self.assertFalse(installed_native_features_pass(
                store, active, "anycubicslicernext", version,
                ANYCUBIC_REVIEWED_NATIVE_3MF))

    def test_real_extrusion_requires_explicit_evidence(self):
        passed = qualification_record(
            "prusaslicer", "2.9.7", "b" * 64, cli_passed=True,
            single_material_gcode=True)
        self.assertEqual(passed["features"]["single_material_gcode"], "passed")
        self.assertEqual(passed["features"]["colour_painting"], "not_tested")
        self.assertFalse(passed["complete_feature_parity"])
        for kwargs in (
            {"cli_passed": False},
            {"cli_passed": True, "feature_results": {
                "single_material_gcode": "passed"}},
            {"cli_passed": True, "feature_results": {"unknown": "passed"}},
            {"cli_passed": True, "feature_results": {"colour_painting": "yes"}},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                qualification_record("orcaslicer", "2.5.3", "c" * 64, **kwargs)

    def test_report_is_bound_to_exact_version_and_binary_identity(self):
        with TemporaryDirectory() as folder:
            store = Path(folder)
            root = store / "versions/anycubicslicernext/2.0.0.7"
            root.mkdir(parents=True)
            receipt = qualification_record(
                "anycubicslicernext", "2.0.0.7", "a" * 64,
                cli_passed=True, feature_results={"colour_painting": "not_tested"})
            write_qualification(root, receipt)
            self.assertEqual(read_qualification(
                store, "anycubicslicernext", "2.0.0.7", "a" * 64), receipt)
            for engine, version, digest in (
                ("anycubicslicernext", "2.0.0.8", "a" * 64),
                ("anycubicslicernext", "2.0.0.7", "b" * 64),
                ("orcaslicer", "2.0.0.7", "a" * 64),
            ):
                self.assertIsNone(read_qualification(store, engine, version, digest))
            inventory = {"anycubicslicernext": [
                {"version": "2.0.0.7", "binary_sha256": "a" * 64, "active": True}]}
            self.assertEqual(
                installed_qualification_reports(store, inventory)
                ["anycubicslicernext"]["2.0.0.7"], receipt)

    def test_status_poll_survives_concurrent_version_rename_after_file_check(self):
        with TemporaryDirectory() as folder:
            store = Path(folder)
            version = "2.9.8"
            root = store / "versions/prusaslicer" / version
            root.mkdir(parents=True)
            write_qualification(root, qualification_record(
                "prusaslicer", version, "a" * 64, cli_passed=True,
                single_material_gcode=True))
            real_is_file = Path.is_file
            def remove_after_file_check(path):
                result = real_is_file(path)
                if path == root / FILENAME and result:
                    root.rename(root.with_name(".uninstalling"))
                return result
            inventory = {"prusaslicer": [
                {"version": version, "binary_sha256": "a" * 64, "active": False}]}
            with patch.object(Path, "is_file", remove_after_file_check):
                self.assertEqual(installed_qualification_reports(store, inventory),
                                 {"prusaslicer": {version: None}})

    def test_receipt_replaced_after_open_is_not_accepted(self):
        with TemporaryDirectory() as folder:
            store = Path(folder)
            root = store / "versions/prusaslicer/2.9.8"
            root.mkdir(parents=True)
            receipt = qualification_record("prusaslicer", "2.9.8", "a" * 64,
                                           cli_passed=True, single_material_gcode=True)
            write_qualification(root, receipt)
            import os
            real_fstat = os.fstat
            changed = False
            def replace_after_open(fd):
                nonlocal changed
                result = real_fstat(fd)
                if not changed:
                    changed = True
                    (root / FILENAME).rename(root / "old.json")
                    write_qualification(root, receipt)
                return result
            with patch("slicer_worker.engine_compatibility_qualification.os.fstat",
                       side_effect=replace_after_open):
                self.assertIsNone(read_qualification(store, "prusaslicer", "2.9.8", "a" * 64))
            self.assertEqual(read_qualification(store, "prusaslicer", "2.9.8", "a" * 64), receipt)

    def test_unknown_legacy_and_tampered_records_never_grant_support(self):
        with TemporaryDirectory() as folder:
            store = Path(folder)
            root = store / "versions/orcaslicer/2.5.3"
            root.mkdir(parents=True)
            self.assertIsNone(read_qualification(store, "orcaslicer", "2.5.3", "a" * 64))
            receipt = qualification_record(
                "orcaslicer", "2.5.3", "a" * 64, cli_passed=True)
            write_qualification(root, receipt)
            receipt["features"]["colour_painting"] = "passed"
            receipt["complete_feature_parity"] = True
            (root / FILENAME).write_text(json.dumps(receipt))
            self.assertIsNone(read_qualification(store, "orcaslicer", "2.5.3", "a" * 64))
            (root / FILENAME).unlink()
            (root / FILENAME).symlink_to("/etc/passwd")
            self.assertIsNone(read_qualification(store, "orcaslicer", "2.5.3", "a" * 64))

    def test_validated_all_features_explicitly_passed_only(self):
        values = {feature: "passed" for feature in FEATURES}
        receipt = qualification_record(
            "elegooslicer", "1.5.3.5", "f" * 64,
            cli_passed=True, single_material_gcode=True,
            feature_results=values)
        self.assertTrue(receipt["complete_feature_parity"])
        self.assertEqual(receipt["features"]["printer_submission"], "passed")
        # Passing every offline feature is not the same as qualified printer
        # submission, regardless of the number of native slicer versions.
        values["printer_submission"] = "not_tested"
        offline_only = qualification_record(
            "elegooslicer", "1.5.3.5", "f" * 64,
            cli_passed=True, single_material_gcode=True,
            feature_results=values)
        self.assertFalse(offline_only["complete_feature_parity"])
        values["printer_submission"] = "passed"
        values["flush_volume_effect"] = "failed"
        receipt = qualification_record(
            "elegooslicer", "1.5.3.5", "f" * 64,
            cli_passed=True, single_material_gcode=True,
            feature_results=values)
        self.assertFalse(receipt["complete_feature_parity"])


    def test_legacy_receipt_does_not_grant_expanded_tools(self):
        with TemporaryDirectory() as folder:
            store = Path(folder)
            version = "2.0.0.7"
            stage = store / "versions/anycubicslicernext" / version
            stage.mkdir(parents=True)
            receipt = qualification_record(
                "anycubicslicernext", version, "a" * 64, cli_passed=True,
                single_material_gcode=True, feature_results={"multi_material_gcode": "passed"})
            receipt["features"].pop("expanded_material_gcode")
            receipt["features"].pop("full_material_gcode")
            (stage / FILENAME).write_text(json.dumps(receipt))
            active = {"anycubicslicernext": {"version": version, "binary_sha256": "a" * 64}}
            self.assertTrue(installed_native_features_pass(
                store, active, "anycubicslicernext", version, ANYCUBIC_REVIEWED_NATIVE_3MF))
            self.assertFalse(installed_native_features_pass(
                store, active, "anycubicslicernext", version,
                ANYCUBIC_REVIEWED_NATIVE_3MF | {"expanded_material_gcode"}))
