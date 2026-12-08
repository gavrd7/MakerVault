"""Owner-authenticated Cura candidate discovery never enables printing."""
import json
from types import SimpleNamespace
from unittest.mock import patch

from django.test import RequestFactory, SimpleTestCase

from core import slicer_cura_catalogue_api as tested


class CuraCatalogueBrowserTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.user = SimpleNamespace(is_authenticated=True)

    def request(self, query=None):
        request = self.factory.get(
            "/api/printing/slicer/official-cura-profiles/", data=query or {},
        )
        request.user = self.user
        return request

    @patch.object(tested, "installer_request")
    def test_version_inventory_is_candidate_only_and_unselectable(self, installer):
        installer.return_value = {
            "engine": "cura", "status": "preview_only",
            "versions": [{"version": "5.14.0", "status": "baseline_qualified",
                          "candidate_only": True,
                          "source_receipt_sha256": "a" * 64}],
        }
        response = tested.installed_cura_profiles(
            self.request({"action": "versions"}),
        )
        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertEqual(payload["versions"][0]["version"], "5.14.0")
        self.assertFalse(payload["execution_available"])
        self.assertFalse(payload["manual_import_available"])
        installer.assert_called_once_with("POST", "/cura-profiles", {
            "engine": "cura", "action": "versions",
        })

    @patch.object(tested, "installer_request")
    def test_search_only_returns_sanitized_display_metadata(self, installer):
        installer.return_value = {
            "engine": "cura", "version": "5.14.0", "kind": "printers",
            "status": "preview_only", "candidate_only": True,
            "source_receipt_sha256": "a" * 64, "total": 1,
            "offset": 0, "next_offset": None,
            "items": [{"definition_id": "creality_ender3",
                       "name": "Ender-3", "manufacturer": "Creality",
                       "native_extruder_trains": 1,
                       "version": "5.14.0", "status": "preview_only"}],
        }
        response = tested.installed_cura_profiles(
            self.request({"version": "5.14.0", "kind": "printers", "q": "ender"}),
        )
        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertEqual(payload["items"][0]["definition_id"], "creality_ender3")
        self.assertEqual(payload["items"][0]["native_extruder_trains"], 1)
        self.assertEqual(payload["status"], "preview_only")
        self.assertFalse(payload["execution_available"])
        installer.assert_called_once_with("POST", "/cura-profiles", {
            "engine": "cura", "action": "search", "version": "5.14.0",
            "kind": "printers", "query": "ender", "offset": 0, "limit": 40,
        })

    @patch.object(tested, "installer_request")
    def test_invalid_search_is_rejected_without_installer_access(self, installer):
        for query in (
            {"version": "../5.14.0"},
            {"version": "5.14.0", "page": "0"},
            {"version": "5.14.0", "kind": "exe"},
            {"version": "5.14.0", "q": "x;G28"},
            {"version": "5.14.0", "unexpected": "1"},
            {"action": "versions", "version": "5.14.0"},
        ):
            with self.subTest(query=query):
                response = tested.installed_cura_profiles(self.request(query))
                self.assertEqual(response.status_code, 400)
        installer.assert_not_called()

    @patch.object(tested, "installer_request")
    def test_malformed_installer_rows_fail_closed(self, installer):
        installer.return_value = {
            "engine": "cura", "version": "5.14.0", "kind": "printers",
            "status": "preview_only", "candidate_only": True,
            "source_receipt_sha256": "a" * 64, "total": 1,
            "offset": 0, "next_offset": None,
            "items": [{"definition_id": "../escape", "name": "Test",
                       "manufacturer": "Vendor", "native_extruder_trains": 1,
                       "version": "5.14.0", "status": "preview_only"}],
        }
        response = tested.installed_cura_profiles(
            self.request({"version": "5.14.0"}),
        )
        self.assertEqual(response.status_code, 503)

    def test_unauthenticated_browser_is_redirected(self):
        request = self.request({"version": "5.14.0"})
        request.user = SimpleNamespace(is_authenticated=False)
        response = tested.installed_cura_profiles(request)
        self.assertEqual(response.status_code, 302)

    @patch.object(tested, "installer_request")
    def test_duplicate_search_selectors_rejected(self, installer):
        for query in ("version=5.14.0&version=5.13.0",
                      "action=versions&action=versions",
                      "version=5.14.0&page=1&page=2"):
            request = self.factory.get("/profiles/?" + query)
            request.user = self.user
            self.assertEqual(tested.installed_cura_profiles(request).status_code, 400)
        installer.assert_not_called()

    @patch.object(tested, "installer_request")
    def test_empty_out_of_range_page_is_valid_but_truncated_page_is_not(self, installer):
        base = {"engine": "cura", "version": "5.14.0", "kind": "printers",
                "status": "preview_only", "candidate_only": True,
                "source_receipt_sha256": "a" * 64, "total": 1,
                "items": [], "next_offset": None}
        installer.return_value = {**base, "offset": 40}
        response = tested.installed_cura_profiles(
            self.request({"version": "5.14.0", "page": "2"}))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content)["items"], [])
        installer.return_value = {**base, "offset": 0}
        response = tested.installed_cura_profiles(
            self.request({"version": "5.14.0"}))
        self.assertEqual(response.status_code, 503)
