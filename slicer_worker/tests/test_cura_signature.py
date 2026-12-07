"""Candidate Cura AppImage detached-signature admission tests."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from slicer_worker.cura_signature import (
    CuraSignatureError, verify_official_cura_appimage,
)

SIGNER = "ABCDEF0123456789ABCDEF0123456789ABCDEF01"


class CuraSignatureTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.image = root / "UltiMaker-Cura-5.14.0-linux-X64.AppImage"
        self.image.write_bytes(b"fixture-appimage")
        self.signature = root / (self.image.name + ".asc")
        self.signature.write_bytes(b"fixture-detached-signature")
        self.keyring = root / "trusted-ultimaker.gpg"
        self.keyring.write_bytes(b"fixture-trusted-keyring")

    @patch("slicer_worker.cura_signature._GPGV")
    @patch("slicer_worker.cura_signature.subprocess.run")
    def test_valid_trusted_fingerprint_yields_exact_image_digest(self, run, gpgv):
        gpgv.is_file.return_value = True
        gpgv.__str__ = lambda _: "/usr/bin/gpgv"
        run.return_value = SimpleNamespace(
            returncode=0, stdout=("[GNUPG:] VALIDSIG " + SIGNER + " 0 0 0\n").encode(),
        )
        result = verify_official_cura_appimage(
            self.image, self.signature, self.keyring, SIGNER
        )
        self.assertEqual(result["sha256"], sha256(self.image.read_bytes()).hexdigest())
        self.assertEqual(result["signer"], SIGNER)
        self.assertIn("--keyring", run.call_args.args[0])
        self.assertNotIn("shell", run.call_args.kwargs)

    @patch("slicer_worker.cura_signature._GPGV")
    @patch("slicer_worker.cura_signature.subprocess.run")
    def test_untrusted_fingerprint_rejected_even_if_gpgv_exits_zero(self, run, gpgv):
        gpgv.is_file.return_value = True
        run.return_value = SimpleNamespace(
            returncode=0, stdout=b"[GNUPG:] VALIDSIG 0000000000000000000000000000000000000000\n",
        )
        with self.assertRaises(CuraSignatureError):
            verify_official_cura_appimage(
                self.image, self.signature, self.keyring, SIGNER
            )

    @patch("slicer_worker.cura_signature._GPGV")
    @patch("slicer_worker.cura_signature.subprocess.run")
    def test_verification_failure_rejected(self, run, gpgv):
        gpgv.is_file.return_value = True
        run.return_value = SimpleNamespace(returncode=1, stdout=b"")
        with self.assertRaises(CuraSignatureError):
            verify_official_cura_appimage(
                self.image, self.signature, self.keyring, SIGNER
            )

    def test_symlinked_image_and_absent_keyring_rejected(self):
        alias = self.image.with_name("alias.AppImage")
        alias.symlink_to(self.image)
        with self.assertRaises(CuraSignatureError):
            verify_official_cura_appimage(
                alias, self.signature, self.keyring, SIGNER
            )
        with self.assertRaises(CuraSignatureError):
            verify_official_cura_appimage(
                self.image, self.signature, self.keyring.with_name("missing"), SIGNER
            )

    def test_unpinned_or_invalid_fingerprint_rejected(self):
        for fingerprint in ("", "0" * 39, "latest", SIGNER.lower()):
            with self.subTest(fingerprint=fingerprint), self.assertRaises(CuraSignatureError):
                verify_official_cura_appimage(
                    self.image, self.signature, self.keyring, fingerprint
                )
