import json
from types import SimpleNamespace
from unittest.mock import patch

from django.test import RequestFactory, SimpleTestCase

from core.slicer_engine_management_api import engine_operations
from core.slicer_cura_runtime import CuraRuntimeConflict
from core.slicer_engine_installer_client import EngineInstallerUnavailable


class CuraRemovalAdminTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()
        policy = patch("core.slicer_engine_management_api.SlicerEngineAccessSettings.current",
                       return_value=SimpleNamespace(restrict_engine_management_to_admins=False))
        self.policy = policy.start()
        self.addCleanup(policy.stop)

    def request(self, action="remove", version="5.14.0", admin=True, digest="0" * 64):
        request = self.factory.post("/operations/", json.dumps({
            "engine": "cura", "version": version, "action": action,
            "release_sha256": digest,
        }), content_type="application/json")
        request.user = SimpleNamespace(is_authenticated=True, is_superuser=admin)
        return engine_operations(request)

    @patch("core.slicer_cura_removal.remove_version")
    def test_non_admin_denied_when_management_is_restricted(self, remove):
        self.policy.return_value.restrict_engine_management_to_admins = True
        self.assertEqual(self.request(admin=False).status_code, 403)
        remove.assert_not_called()

    @patch("core.slicer_engine_management_api.installer_request", return_value={"cura_removal_enabled": True})
    @patch("core.slicer_cura_removal.remove_version", return_value={"status": "removed"})
    def test_non_admin_can_remove_when_management_is_open(self, remove, installer):
        with patch.dict("os.environ", {"MAKERVAULT_CURA_REMOVAL_ENABLED": "1"}):
            response = self.request(admin=False)
        self.assertEqual(response.status_code, 200)
        remove.assert_called_once_with("5.14.0")
        installer.assert_called_once_with("GET", "/status")

    @patch("core.slicer_cura_removal.remove_version")
    def test_disabled_by_default(self, remove):
        with patch.dict("os.environ", {"MAKERVAULT_CURA_REMOVAL_ENABLED": "0"}):
            self.assertEqual(self.request().status_code, 403)
        remove.assert_not_called()

    @patch("core.slicer_cura_removal.remove_version")
    def test_rejects_untrusted_selectors(self, remove):
        self.assertEqual(self.request(version="../5.14.0").status_code, 400)
        self.assertEqual(self.request(digest="a" * 64).status_code, 400)
        remove.assert_not_called()

    @patch("core.slicer_engine_management_api.installer_request", return_value={"cura_removal_enabled": True})
    @patch("core.slicer_cura_removal.remove_version")
    def test_conflict_and_uncertain_outcome(self, remove, installer):
        with patch.dict("os.environ", {"MAKERVAULT_CURA_REMOVAL_ENABLED": "1"}):
            remove.side_effect = CuraRuntimeConflict("Queued jobs")
            self.assertEqual(self.request().status_code, 409)
            remove.side_effect = EngineInstallerUnavailable("Timeout")
            self.assertEqual(self.request().status_code, 503)

    @patch("core.slicer_cura_removal.reconcile_version")
    def test_reconcile_available_even_when_mutation_disabled(self, reconcile):
        reconcile.return_value = {"status": "removed"}
        with patch.dict("os.environ", {"MAKERVAULT_CURA_REMOVAL_ENABLED": "0"}):
            response = self.request(action="reconcile")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content), {"version": "5.14.0", "status": "removed"})
        reconcile.assert_called_once_with("5.14.0")

    @patch("core.slicer_engine_management_api.installer_request", return_value={})
    @patch("core.slicer_cura_removal.remove_version")
    def test_old_or_disabled_installer_never_creates_fence(self, remove, installer):
        with patch.dict("os.environ", {"MAKERVAULT_CURA_REMOVAL_ENABLED": "1"}):
            self.assertEqual(self.request().status_code, 403)
        remove.assert_not_called()
        installer.assert_called_once_with("GET", "/status")

    @patch("core.slicer_engine_management_api.installer_request")
    def test_duplicate_json_fields_rejected_before_installer(self, installer):
        for field, value in (("engine", "cura"), ("version", "5.14.0"),
                             ("action", "remove"), ("release_sha256", "0" * 64)):
            payload = json.dumps({"engine": "cura", "version": "5.14.0",
                                  "action": "remove", "release_sha256": "0" * 64})
            payload = payload[:-1] + ", " + json.dumps(field) + ": " + json.dumps(value) + "}"
            request = self.factory.post("/operations/", payload, content_type="application/json")
            request.user = SimpleNamespace(is_authenticated=True, is_superuser=True)
            self.assertEqual(engine_operations(request).status_code, 400)
        installer.assert_not_called()
