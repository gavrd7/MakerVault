"""Offline installer staging fixture: never execute a real AppImage in tests."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import subprocess
import unittest

from slicer_worker.cura_official_stage import (
    OFFICIAL_CURA_SIGNER, prepare_official_cura_staging,
)
from slicer_worker.cura_signature import CuraSignatureError
from slicer_worker.cura_runtime_libraries import REQUIRED_LIBRARIES
from slicer_worker.cura_runtime_manifest import read_staged_cura_runtime
from slicer_worker.cura_resource_manifest import read_cura_resource_manifest
from slicer_worker.runner import WorkerError
from slicer_worker.cura_provenance import (
    RECEIPT_NAME, verify_cura_source_receipt,
)


class CuraOfficialStageTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.appimage = self.base / "official.AppImage"
        self.appimage.write_bytes(b"fake offline signed Cura AppImage")
        self.signature = self.base / "official.asc"
        self.signature.write_bytes(b"fake detached signature fixture")
        self.keyring = self.base / "official.gpg"
        self.keyring.write_bytes(b"fake trusted public key fixture")
        self.digest = sha256(self.appimage.read_bytes()).hexdigest()
        self.target = self.base / "5.14.0"

    def _extract_fixture(self, args, *, cwd, **kwargs):
        self.assertEqual(args[1:], ["--appimage-extract"])
        root = Path(cwd) / "squashfs-root"
        root.mkdir()
        binary = root / "CuraEngine"
        binary.write_bytes(b"offline fake CuraEngine binary")
        binary.chmod(0o500)
        for library in REQUIRED_LIBRARIES:
            (root / library).write_bytes(("library:" + library).encode())
        definitions = root / "share" / "cura" / "resources" / "definitions"
        definitions.mkdir(parents=True)
        (definitions / "fdmprinter.def.json").write_text(
            json.dumps({"version": 2, "name": "Generic FDM printer"})
        )
        definitions.chmod(0o775)
        (definitions / "fdmprinter.def.json").chmod(0o664)
        extras = root / "share" / "cura" / "resources" / "extruders"
        extras.mkdir()
        (extras / "fdmextruder.def.json").write_text(
            json.dumps({"version": 2, "name": "Generic FDM extruder"})
        )
        return subprocess.CompletedProcess(args, 0)

    @patch("slicer_worker.cura_official_stage.subprocess.run")
    @patch("slicer_worker.cura_official_stage.verify_official_cura_appimage")
    def test_verified_bundle_produces_worker_staging_contract(self, verify, execute):
        verify.return_value = {
            "sha256": self.digest, "bytes": self.appimage.stat().st_size,
            "signer": OFFICIAL_CURA_SIGNER,
        }
        execute.side_effect = self._extract_fixture
        root = prepare_official_cura_staging(
            version="5.14.0", appimage=self.appimage,
            signature=self.signature, trusted_keyring=self.keyring,
            expected_appimage_sha256=self.digest, destination=self.target,
        )
        self.assertEqual(root, self.target)
        self.assertTrue((root / "CuraEngine").exists())
        definitions = root / "resources" / "definitions"
        self.assertTrue((definitions / "fdmprinter.def.json").exists())
        self.assertEqual(definitions.stat().st_mode & 0o777, 0o700)
        self.assertEqual((definitions / "fdmprinter.def.json").stat().st_mode & 0o777, 0o600)
        contract = read_staged_cura_runtime(root)
        self.assertEqual(contract.version, "5.14.0")
        self.assertEqual(contract.loader_mode, "system-elf")
        self.assertEqual(set(contract.library_hashes), set(REQUIRED_LIBRARIES))
        resources = read_cura_resource_manifest(root, "5.14.0")
        self.assertIn("definitions/fdmprinter.def.json", resources)
        self.assertIn("extruders/fdmextruder.def.json", resources)

        verify.assert_called_once_with(
            self.appimage, self.signature, self.keyring, OFFICIAL_CURA_SIGNER,
        )
        execute.assert_called_once()

    @patch("slicer_worker.cura_official_stage.subprocess.run")
    @patch("slicer_worker.cura_official_stage.verify_official_cura_appimage")
    def test_receipt_binds_signed_source_and_complete_staging_tree(self, verify, execute):
        verify.return_value = {"sha256": self.digest}
        execute.side_effect = self._extract_fixture
        root = prepare_official_cura_staging(
            version="5.14.0", appimage=self.appimage,
            signature=self.signature, trusted_keyring=self.keyring,
            expected_appimage_sha256=self.digest, destination=self.target,
        )
        receipt_path = root / RECEIPT_NAME
        receipt_sha = sha256(receipt_path.read_bytes()).hexdigest()
        receipt = verify_cura_source_receipt(
            root, "5.14.0", expected_receipt_sha256=receipt_sha,
        )
        self.assertEqual(receipt["appimage_sha256"], self.digest)
        self.assertEqual(receipt["signature_sha256"],
                         sha256(self.signature.read_bytes()).hexdigest())
        self.assertEqual(receipt["signer"], OFFICIAL_CURA_SIGNER)
        with self.assertRaises(WorkerError):
            verify_cura_source_receipt(root, "5.13.0", expected_receipt_sha256=receipt_sha)
        with self.assertRaises(WorkerError):
            verify_cura_source_receipt(root, "5.14.0", expected_receipt_sha256="0" * 64)
        # Every resource byte is covered, including unindexed native files.
        extra = root / "resources" / "extra.cfg"
        extra.write_text("unexpected")
        with self.assertRaises(WorkerError):
            verify_cura_source_receipt(root, "5.14.0", expected_receipt_sha256=receipt_sha)
        extra.unlink()
        native = root / "resources" / "extruders" / "fdmextruder.def.json"
        old = native.read_bytes()
        native.write_bytes(b"tampered")
        with self.assertRaises(WorkerError):
            verify_cura_source_receipt(root, "5.14.0", expected_receipt_sha256=receipt_sha)
        native.write_bytes(old)
        library = root / "libArcus.so"
        old = library.read_bytes()
        library.write_bytes(b"tampered")
        with self.assertRaises(WorkerError):
            verify_cura_source_receipt(root, "5.14.0", expected_receipt_sha256=receipt_sha)
        library.write_bytes(old)
        (root / "libUnexpected.so").write_bytes(b"injected")
        with self.assertRaises(WorkerError):
            verify_cura_source_receipt(root, "5.14.0", expected_receipt_sha256=receipt_sha)
        (root / "libUnexpected.so").unlink()
        self.assertEqual(verify_cura_source_receipt(
            root, "5.14.0", expected_receipt_sha256=receipt_sha), receipt)

    @patch("slicer_worker.cura_official_stage.subprocess.run")
    @patch("slicer_worker.cura_official_stage.verify_official_cura_appimage")
    def test_signature_changed_during_verification_never_extracts(self, verify, execute):
        def changed(*args):
            self.signature.write_bytes(b"changed")
            return {"sha256": self.digest}
        verify.side_effect = changed
        with self.assertRaises(WorkerError):
            prepare_official_cura_staging(
                version="5.14.0", appimage=self.appimage,
                signature=self.signature, trusted_keyring=self.keyring,
                expected_appimage_sha256=self.digest, destination=self.target,
            )
        execute.assert_not_called()
        self.assertFalse(self.target.exists())

    @patch("slicer_worker.cura_official_stage.subprocess.run")
    @patch("slicer_worker.cura_official_stage.verify_official_cura_appimage")
    def test_signature_failure_never_extracts(self, verify, execute):
        verify.side_effect = CuraSignatureError("bad signature")
        with self.assertRaises(WorkerError):
            prepare_official_cura_staging(
                version="5.14.0", appimage=self.appimage,
                signature=self.signature, trusted_keyring=self.keyring,
                expected_appimage_sha256=self.digest, destination=self.target,
            )
        execute.assert_not_called()
        self.assertFalse(self.target.exists())

    @patch("slicer_worker.cura_official_stage.subprocess.run")
    @patch("slicer_worker.cura_official_stage.verify_official_cura_appimage")
    def test_tampered_image_refused_before_verification(self, verify, execute):
        with self.assertRaises(WorkerError):
            prepare_official_cura_staging(
                version="5.14.0", appimage=self.appimage,
                signature=self.signature, trusted_keyring=self.keyring,
                expected_appimage_sha256="0" * 64, destination=self.target,
            )
        verify.assert_not_called()
        execute.assert_not_called()

    @patch("slicer_worker.cura_official_stage.subprocess.run")
    @patch("slicer_worker.cura_official_stage.verify_official_cura_appimage")
    def test_extraction_error_removes_temporary_directory(self, verify, execute):
        verify.return_value = {"sha256": self.digest}
        execute.return_value = subprocess.CompletedProcess([], 1)
        with self.assertRaises(WorkerError):
            prepare_official_cura_staging(
                version="5.14.0", appimage=self.appimage,
                signature=self.signature, trusted_keyring=self.keyring,
                expected_appimage_sha256=self.digest, destination=self.target,
            )
        self.assertFalse(self.target.exists())
        self.assertFalse(list(self.base.glob(".cura-verify-*")))

    @patch("slicer_worker.cura_official_stage.subprocess.run")
    @patch("slicer_worker.cura_official_stage.verify_official_cura_appimage")
    def test_cannot_overwrite_existing_qualified_stage(self, verify, execute):
        self.target.mkdir()
        with self.assertRaises(WorkerError):
            prepare_official_cura_staging(
                version="5.14.0", appimage=self.appimage,
                signature=self.signature, trusted_keyring=self.keyring,
                expected_appimage_sha256=self.digest, destination=self.target,
            )
        verify.assert_not_called()
        execute.assert_not_called()

    @patch("slicer_worker.cura_official_stage.subprocess.run")
    @patch("slicer_worker.cura_official_stage.verify_official_cura_appimage")
    def test_release_symlink_escape_fails_before_manifest(self, verify, execute):
        verify.return_value = {"sha256": self.digest}

        def bad_extract(args, *, cwd, **kwargs):
            self._extract_fixture(args, cwd=cwd, **kwargs)
            (Path(cwd) / "squashfs-root" / "share" / "cura" / "resources" / "outside").symlink_to(self.appimage)
            return subprocess.CompletedProcess(args, 0)

        execute.side_effect = bad_extract
        with self.assertRaises(WorkerError):
            prepare_official_cura_staging(
                version="5.14.0", appimage=self.appimage,
                signature=self.signature, trusted_keyring=self.keyring,
                expected_appimage_sha256=self.digest, destination=self.target,
            )
        self.assertFalse(self.target.exists())

    @patch("slicer_worker.cura_official_stage.subprocess.run")
    @patch("slicer_worker.cura_official_stage.verify_official_cura_appimage")
    def test_unused_internal_dangling_link_does_not_block_official_stage(
            self, verify, execute):
        verify.return_value = {"sha256": self.digest}

        def official_extract(args, *, cwd, **kwargs):
            self._extract_fixture(args, cwd=cwd, **kwargs)
            (Path(cwd) / "squashfs-root" / "optional-link").symlink_to(
                "unshipped-optional-component.so")
            return subprocess.CompletedProcess(args, 0)

        execute.side_effect = official_extract
        root = prepare_official_cura_staging(
            version="5.14.0", appimage=self.appimage,
            signature=self.signature, trusted_keyring=self.keyring,
            expected_appimage_sha256=self.digest, destination=self.target,
        )
        self.assertTrue((root / "CuraEngine").exists())
        self.assertEqual(read_staged_cura_runtime(root).version, "5.14.0")
