"""The existing installer may stage Cura evidence, but never advertise it."""
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

from slicer_worker import cura_installer_adapter as installer
from slicer_worker import engine_installer_service as shared_installer


VERSION = "5.14.0"
NAME = "UltiMaker-Cura-5.14.0-linux-X64.AppImage"
BASE = "https://github.com/Ultimaker/Cura/releases/download/5.14.0/"


def official_response():
    return {
        "tag_name": VERSION, "draft": False, "prerelease": False,
        "assets": [
            {"name": NAME, "id": 101, "size": 300,
             "digest": "sha256:" + "a" * 64,
             "browser_download_url": BASE + NAME},
            {"name": NAME + ".asc", "id": 102, "size": 90,
             "digest": "sha256:" + "b" * 64,
             "browser_download_url": BASE + NAME + ".asc"},
        ],
    }


class CuraInstallerAcquisitionTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.keyring = self.root / "trusted-official-signers.gpg"
        self.keyring.write_bytes(b"out-of-band provisioned keyring")

    @patch.object(installer, "prepare_official_cura_staging")
    @patch.object(installer, "_download")
    @patch.object(installer, "_request")
    def test_staging_uses_exact_official_pair_and_independent_keyring(
            self, upstream, download, prepare):
        upstream.return_value = BytesIO(json.dumps(official_response()).encode())
        prepare.return_value = self.root / VERSION
        stage = installer._stage_official_cura_candidate(
            VERSION, self.root / VERSION, trusted_keyring=self.keyring,
        )
        self.assertEqual(stage, self.root / VERSION)
        upstream.assert_called_once_with(
            "https://api.github.com/repos/Ultimaker/Cura/releases/tags/5.14.0"
        )
        self.assertEqual(download.call_count, 2)
        image = download.call_args_list[0].args[0]
        sig = download.call_args_list[1].args[0]
        self.assertEqual(image["bundle_url"], BASE + NAME)
        self.assertEqual(sig["bundle_url"], BASE + NAME + ".asc")
        self.assertEqual(image["bundle_sha256"], "a" * 64)
        self.assertEqual(sig["bundle_sha256"], "b" * 64)
        self.assertEqual(prepare.call_args.kwargs["trusted_keyring"], self.keyring)
        self.assertEqual(prepare.call_args.kwargs["expected_appimage_sha256"], "a" * 64)
        self.assertNotIn("cura", shared_installer.SUPPORTED)

    @patch.object(installer, "prepare_official_cura_staging")
    @patch.object(installer, "_download")
    @patch.object(installer, "_request")
    def test_mismatched_signature_refused_before_download(
            self, upstream, download, prepare):
        meta = official_response()
        meta["assets"][1]["browser_download_url"] = "https://evil.example/signature"
        upstream.return_value = BytesIO(json.dumps(meta).encode())
        with self.assertRaises(ValueError):
            installer._stage_official_cura_candidate(
                VERSION, self.root / VERSION, trusted_keyring=self.keyring,
            )
        download.assert_not_called()
        prepare.assert_not_called()

    @patch.object(installer, "_request")
    def test_invalid_version_refused_before_github_request(self, upstream):
        for version in ("latest", "../5.14.0", "5.14.0-rc", "v5.14.0"):
            with self.subTest(version=version), self.assertRaises(ValueError):
                installer._stage_official_cura_candidate(
                    version, self.root / version, trusted_keyring=self.keyring,
                )
        upstream.assert_not_called()

    @patch.object(installer, "_request")
    def test_missing_out_of_band_key_refused_before_download(self, upstream):
        upstream.return_value = BytesIO(json.dumps(official_response()).encode())
        with self.assertRaises(ValueError):
            installer._stage_official_cura_candidate(
                VERSION, self.root / VERSION,
                trusted_keyring=self.root / "not-present.gpg",
            )

    @patch("slicer_worker.combined_service.block_worker_outbound_connections")
    @patch.object(installer, "prepare_official_cura_staging")
    @patch.object(installer, "_download")
    @patch.object(installer, "_request")
    def test_managed_native_processes_only_start_after_network_filter(
            self, upstream, download, prepare, filter_network):
        from unittest.mock import Mock
        calls = Mock()
        calls.attach_mock(download, "download")
        calls.attach_mock(prepare, "prepare")
        calls.attach_mock(filter_network, "filter_network")
        upstream.return_value = BytesIO(json.dumps(official_response()).encode())
        installer._stage_official_cura_candidate(
            VERSION, self.root / VERSION, trusted_keyring=self.keyring,
            restrict_native_network=True,
        )
        self.assertEqual([entry[0] for entry in calls.mock_calls],
                         ["download", "download", "filter_network", "prepare"])
        filter_network.side_effect = OSError("filter failed")
        upstream.return_value = BytesIO(json.dumps(official_response()).encode())
        prepare.reset_mock()
        with self.assertRaises(OSError):
            installer._stage_official_cura_candidate(
                VERSION, self.root / VERSION, trusted_keyring=self.keyring,
                restrict_native_network=True,
            )
        prepare.assert_not_called()

    @patch.object(installer, "managed_cura_preview_available", return_value=True)
    @patch.object(installer, "_request")
    def test_recent_release_picker_uses_only_stable_signed_pairs(self, upstream, available):
        malformed = official_response()
        malformed["assets"][0]["name"] = []
        missing_signature = official_response()
        missing_signature["assets"].pop()
        newer = json.loads(json.dumps(official_response()).replace("5.14.0", "5.15.0"))
        upstream.return_value = BytesIO(json.dumps([
            official_response(), malformed, missing_signature,
            dict(newer, prerelease=True), newer, official_response(),
        ]).encode())
        self.assertEqual(installer.list_official_cura_preview_releases(), ["5.15.0", "5.14.0"])
        upstream.assert_called_once_with(
            "https://api.github.com/repos/Ultimaker/Cura/releases?per_page=30"
        )
        available.return_value = False
        with self.assertRaises(ValueError):
            installer.list_official_cura_preview_releases()
        self.assertEqual(upstream.call_count, 1)
