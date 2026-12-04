"""Offline contract tests for the pinned official Elegoo runtime integration."""
import base64
import io
import json
import unittest
import uuid
from unittest.mock import patch

from slicer_worker import engine_installer_service as installer
from slicer_worker.engine_registry import SUPPORTED
from slicer_worker.service import _decode_payload, _native_modifier_version
from slicer_worker.runner import WorkerError


class ElegooRuntimeTests(unittest.TestCase):
    def setUp(self):
        installer.RELEASE_CACHE["items"] = []
        installer.RELEASE_CACHE["time"] = 0

    def _catalogue(self, *, digest=None, size=None, asset_name=None):
        asset = asset_name or installer.ELEGOO_ASSET
        return {
            "tag_name": "v" + installer.ELEGOO_VERSION,
            "draft": False, "prerelease": False,
            "assets": [{
                "name": asset,
                "size": installer.ELEGOO_SIZE if size is None else size,
                "digest": "sha256:" + (digest or installer.ELEGOO_SHA256),
                "browser_download_url": (
                    "https://github.com/elegooofficial/ElegooSlicer/releases/download/v"
                    + installer.ELEGOO_VERSION + "/" + asset),
            }],
        }

    def test_known_official_asset_is_pinned_by_digest_name_and_size(self):
        self.assertIn("elegooslicer", SUPPORTED)
        def response(url, **kwargs):
            body = [self._catalogue()] if "elegooofficial/ElegooSlicer" in url else []
            return io.BytesIO(json.dumps(body).encode())
        with patch.object(installer.platform, "machine", return_value="x86_64"), patch.object(
            installer, "_request", side_effect=response
        ):
            catalogue = installer.release_catalogue()
        rows = [row for row in catalogue if row["engine"] == "elegooslicer"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["version"], "1.5.3.5")
        self.assertEqual(rows[0]["bundle_sha256"], installer.ELEGOO_SHA256)

    def test_mismatched_official_release_is_rejected(self):
        for overrides in ({"digest": "a" * 64}, {"size": installer.ELEGOO_SIZE + 1},
                          {"asset_name": "unapproved.AppImage"}):
            with self.subTest(overrides=overrides):
                installer.RELEASE_CACHE["items"] = []
                def response(url, **kwargs):
                    body = ([self._catalogue(**overrides)]
                            if "elegooofficial/ElegooSlicer" in url else [])
                    return io.BytesIO(json.dumps(body).encode())
                with patch.object(installer.platform, "machine", return_value="x86_64"), patch.object(
                    installer, "_request", side_effect=response
                ):
                    rows = installer.release_catalogue()
                self.assertFalse(any(row["engine"] == "elegooslicer" for row in rows))

    def test_worker_admits_installer_selected_elegoo_versions(self):
        payload = {
            "job_id": str(uuid.uuid4()),
            "engine": "elegooslicer", "engine_version": "1.5.3.5",
            "model": base64.b64encode(b"stl").decode(),
            "printer_profile": base64.b64encode(b'{"type":"machine"}').decode(),
            "filament_profile": base64.b64encode(b'{"type":"filament"}').decode(),
            "process_profile": base64.b64encode(b'{"type":"process"}').decode(),
        }
        result = _decode_payload(payload)
        self.assertEqual(result["model_format"], "stl")
        self.assertEqual(_decode_payload({**payload, "engine_version": "1.5.3.4"})["model_format"], "stl")
        for invalid in ("1.5.3", "v1.5.3.5", "1.5.3.5-beta", "1.5.3.5/../"):
            with self.subTest(invalid=invalid), self.assertRaises(WorkerError):
                _decode_payload({**payload, "engine_version": invalid})

    def test_modifier_runtime_scope_accepts_selected_release(self):
        self.assertTrue(_native_modifier_version("elegooslicer", "1.5.3.5"))
        self.assertTrue(_native_modifier_version("elegooslicer", "1.5.3.4"))
        self.assertTrue(_native_modifier_version("elegooslicer", "1.5.3.6"))
        self.assertTrue(_native_modifier_version("orcaslicer", "2.5.3"))
        self.assertFalse(_native_modifier_version("prusaslicer", "2.9.7"))
        self.assertFalse(_native_modifier_version("elegooslicer", ""))
