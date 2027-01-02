"""Exact release metadata transport and bounded explicit refresh."""
import os
from unittest.mock import patch
from django.test import SimpleTestCase
from core.slicer_engine_installer_client import installer_request, EngineInstallerUnavailable
from core.slicer_official_profiles import _get_json


class ReleaseMetadataTransportTests(SimpleTestCase):
    @patch.dict(os.environ, {
        "MAKERVAULT_SLICER_INSTALLER_URL": "http://slicer-worker:8091",
        "MAKERVAULT_SLICER_INSTALLER_TOKEN": "x" * 40,
    })
    @patch("core.slicer_engine_installer_client.requests.Session")
    def test_refresh_targets_only_fixed_installer_route(self, session):
        response = session.return_value.request.return_value
        response.status_code = 200
        response.content = b"{}"
        response.json.return_value = {"releases": []}
        self.assertEqual(installer_request("GET", "/catalog?refresh=1"), {"releases": []})
        args, kwargs = session.return_value.request.call_args
        self.assertEqual(args, ("GET", "http://slicer-worker:8091/catalog?refresh=1"))
        self.assertFalse(kwargs["allow_redirects"])
        for route in ("/catalog?refresh=2", "/catalog?url=https://example.com", "/catalog?refresh=1&x=2"):
            with self.assertRaises(EngineInstallerUnavailable):
                installer_request("GET", route)
        session.return_value.request.assert_called_once()

    @patch.dict(os.environ, {
        "MAKERVAULT_SLICER_INSTALLER_URL": "http://slicer-worker:8091",
        "MAKERVAULT_SLICER_INSTALLER_TOKEN": "x" * 40,
    })
    @patch("core.slicer_engine_installer_client.installer_request")
    @patch("core.slicer_official_profiles.requests.get")
    def test_exact_prerelease_tag_uses_authenticated_metadata_proxy(self, direct, proxy):
        beta = {"tag_name": "v2.5.0-beta", "draft": False, "prerelease": True}
        proxy.return_value = beta
        value, _ = _get_json(
            "https://api.github.com/repos/Snapmaker/OrcaSlicer/releases/tags/v2.5.0-beta", 512)
        self.assertEqual(value, beta)
        proxy.assert_called_once_with("POST", "/profile-metadata", {
            "source": "Snapmaker/OrcaSlicer", "resource": "releases/tags/v2.5.0-beta",
        })
        direct.assert_not_called()
