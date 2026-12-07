"""Installer Cura profile IPC is authenticated and strictly preview-only."""
from io import BytesIO
import json
import unittest
from unittest.mock import patch

from slicer_worker import engine_installer_service as installer
from slicer_worker import cura_profile_service
from slicer_worker.runner import WorkerError


class CuraProfileInstallerEndpointTests(unittest.TestCase):
    def request(self, payload, *, authenticated=True):
        encoded = json.dumps(payload).encode()
        handler = installer.Handler.__new__(installer.Handler)
        handler.path = "/cura-profiles"
        handler.headers = {"Content-Length": str(len(encoded))}
        handler.rfile = BytesIO(encoded)
        handler.authenticated = lambda: authenticated
        responses = []
        handler.respond = lambda status, data: responses.append((status, data))
        handler.do_POST()
        self.assertEqual(len(responses), 1)
        return responses[0]

    @patch.object(cura_profile_service, "read_installed_cura_profiles")
    def test_authenticated_candidate_page_calls_exact_installer_store(self, read):
        read.return_value = {
            "engine": "cura", "status": "preview_only",
            "candidate_only": True, "items": [], "total": 0,
        }
        payload = {
            "engine": "cura", "action": "search", "version": "5.14.0",
            "kind": "printers", "query": "Creality",
            "offset": 0, "limit": 20,
        }
        status, result = self.request(payload)
        self.assertEqual(status, 200)
        self.assertTrue(result["candidate_only"])
        read.assert_called_once_with(installer.STORE, payload)

    @patch.object(cura_profile_service, "read_installed_cura_profiles")
    def test_unauthorized_request_never_reads_profile_store(self, read):
        status, _ = self.request({"engine": "cura"}, authenticated=False)
        self.assertEqual(status, 403)
        read.assert_not_called()

    @patch.object(cura_profile_service, "read_installed_cura_profiles",
                  side_effect=WorkerError("not installed"))
    def test_unsigned_or_unavailable_candidate_returns_422(self, read):
        status, response = self.request({
            "engine": "cura", "action": "versions",
        })
        self.assertEqual(status, 422)
        self.assertNotIn("not installed", str(response))

    @patch.object(cura_profile_service, "read_installed_cura_profiles")
    def test_rejects_oversized_preview_response(self, read):
        read.return_value = {"items": ["x" * 131072]}
        status, _ = self.request({"engine": "cura", "action": "versions"})
        self.assertEqual(status, 422)

    @patch.object(cura_profile_service, "read_installed_cura_profiles")
    def test_invalid_content_length_rejected_before_lookup(self, read):
        handler = installer.Handler.__new__(installer.Handler)
        handler.path = "/cura-profiles"
        handler.headers = {"Content-Length": "9999999"}
        handler.authenticated = lambda: True
        responses = []
        handler.respond = lambda status, data: responses.append((status, data))
        handler.do_POST()
        self.assertEqual(responses[0][0], 422)
        read.assert_not_called()
