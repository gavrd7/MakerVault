"""Engine installation UI must not become a remote shell or package manager."""
import os
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase
from core.models import SlicerEngineOperation


class EngineManagementAPITests(TestCase):
    endpoint = "/api/printing/slicer/engines/operations/"

    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.admin = User.objects.create_superuser(
            username="engineadmin", email="engines@example.invalid", password="test-password")
        cls.user = User.objects.create_user(
            username="engineuser", password="test-password")

    def test_requires_authentication_and_superuser(self):
        response = self.client.get(self.endpoint)
        self.assertIn(response.status_code, (302, 401, 403))
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(self.endpoint).status_code, 200)
        self.assertTrue(self.client.get(self.endpoint).json()["can_manage"])

    def test_team_restriction_is_optional_and_disabled_by_default(self):
        from core.models import SlicerEngineAccessSettings
        self.client.force_login(self.user)
        self.assertTrue(self.client.get(self.endpoint).json()["can_manage"])
        settings = SlicerEngineAccessSettings.objects.create(
            restrict_engine_management_to_admins=True)
        response = self.client.get(self.endpoint)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["can_manage"])
        self.assertEqual(self.client.post(self.endpoint, data={},
                         content_type="application/json").status_code, 403)
        self.client.force_login(self.admin)
        self.assertTrue(self.client.get(self.endpoint).json()["can_manage"])
        settings.restrict_engine_management_to_admins = False
        settings.save()
        self.client.force_login(self.user)
        self.assertTrue(self.client.get(self.endpoint).json()["can_manage"])

    def test_disabled_installer_never_advertises_install(self):
        self.client.force_login(self.user)
        response = self.client.get(self.endpoint)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["approved_releases"], [])
        self.assertFalse(response.json()["installation_available"])
        self.assertFalse(response.json()["host_updater_connected"])

    def test_rejects_unapproved_url_path_and_digest_requests(self):
        self.client.force_login(self.admin)
        for data in (
            {"engine": "crealityprint", "version": "1", "action": "install",
             "release_sha256": "0" * 64},
            {"engine": "../crealityprint", "version": "1", "action": "update",
             "release_sha256": "0" * 64},
            {"engine": "orcaslicer", "version": "2.5.0", "action": "install",
             "release_sha256": "0" * 64, "url": "https://evil.invalid/tool"},
            {"engine": "orcaslicer", "version": "2.5.0", "action": "run",
             "release_sha256": "0" * 64},
        ):
            with self.subTest(data=data):
                response = self.client.post(self.endpoint, data=data,
                                            content_type="application/json")
                expected = 503 if data.get("engine") == "crealityprint" and set(data) == {
                    "engine", "version", "action", "release_sha256"} else 400
                self.assertEqual(response.status_code, expected)
        self.assertFalse(SlicerEngineOperation.objects.exists())

    @patch.dict(os.environ, {"MAKERVAULT_SLICER_INSTALLER_URL": "http://slicer-worker:8091"})
    def test_status_poll_never_fetches_releases_or_resolves_profiles(self):
        self.client.force_login(self.user)
        record = SlicerEngineOperation.objects.create(
            requested_by=self.user, engine="prusaslicer", version="all",
            action="uninstall", release_sha256="0" * 64)
        operation = {"id": str(record.pk), "engine": "prusaslicer", "version": "all",
                     "status": "verifying", "progress": 30, "message": "Removing"}
        inventory = {"orcaslicer": [{"version": "2.5.4", "active": True}]}

        def installer(method, path, payload=None):
            if (method, path) == ("GET", "/status"):
                return {"operations": [operation], "installed_versions": inventory}
            if (method, path) == ("POST", "/cura-profiles"):
                return {"engine": "cura", "status": "preview_only", "versions": []}
            raise AssertionError(f"Unexpected request in status poll: {path}")

        with (patch("core.slicer_engine_management_api.installer_request", side_effect=installer),
              patch("core.slicer_engine_management_api.resolve_official_release",
                    side_effect=AssertionError("Status must not resolve releases"))):
            first = self.client.get(self.endpoint + "?view=status").json()
            self.assertEqual(first["installed_versions"], inventory)
            self.assertNotIn("approved_releases", first)
            self.assertEqual(first["operations"][0]["status"], "verifying")
            record.refresh_from_db()
            unchanged_since = record.updated_at
            self.client.get(self.endpoint + "?view=status")
            record.refresh_from_db()
            self.assertEqual(record.updated_at, unchanged_since)
            # An older response from a parallel poll cannot send progress backwards.
            operation.update(status="queued", progress=0)
            self.client.get(self.endpoint + "?view=status")
            record.refresh_from_db()
            self.assertEqual(record.updated_at, unchanged_since)
            operation.update(status="completed", progress=100)
            self.assertEqual(self.client.get(self.endpoint + "?view=status").json()
                             ["operations"][0]["status"], "completed")

    @patch.dict(os.environ, {"MAKERVAULT_SLICER_INSTALLER_URL": "http://slicer-worker:8091"})
    def test_release_view_filters_unapproved_packages_without_status_probe(self):
        self.client.force_login(self.user)
        good = {"engine": "orcaslicer", "version": "2.5.4"}
        bad = {"engine": "prusaslicer", "version": "2.9.8"}
        with (patch("core.slicer_engine_management_api.installer_request",
                    return_value={"status": "refreshing", "releases": [good, bad]}) as installer,
              patch("core.slicer_engine_management_api._release_has_profile_source",
                    side_effect=lambda row: row == good)):
            result = self.client.get(self.endpoint + "?view=releases").json()
        installer.assert_called_once_with("GET", "/catalog")
        self.assertEqual(result["approved_releases"], [good])
        self.assertEqual(result["catalogue_status"], "refreshing")
        self.assertNotIn("operations", result)

    @patch.dict(os.environ, {"MAKERVAULT_SLICER_INSTALLER_URL": "http://slicer-worker:8091"})
    def test_release_view_explicit_refresh_preserves_prerelease_metadata(self):
        self.client.force_login(self.user)
        beta = {"engine": "crealityprint", "version": "7.3.4", "prerelease": True}
        with (patch("core.slicer_engine_management_api.installer_request",
                    return_value={"status": "available", "releases": [beta]}) as installer,
              patch("core.slicer_engine_management_api._release_has_profile_source", return_value=True)):
            result = self.client.get(self.endpoint + "?view=releases&refresh=1").json()
        installer.assert_called_once_with("GET", "/catalog?refresh=1")
        self.assertEqual(result["approved_releases"], [beta])

    @patch.dict(os.environ, {"MAKERVAULT_SLICER_INSTALLER_URL": "http://slicer-worker:8091"})
    def test_exact_beta_selection_can_queue_and_remains_installed_identity(self):
        import uuid
        self.client.force_login(self.user)
        version = "2.6.0-beta1"
        beta = {"engine": "snapmakerorca", "version": version, "prerelease": True,
                "bundle_sha256": "b" * 64}
        inventory = {"snapmakerorca": [
            {"version": "2.4.1", "active": True},
            {"version": version, "active": False, "prerelease": True},
        ]}
        operation_id = str(uuid.uuid4())

        def installer(method, path, payload=None):
            if path == "/catalog":
                return {"releases": [beta]}
            if path == "/status":
                return {"operations": [], "installed_versions": inventory}
            if path == "/cura-profiles":
                return {"engine": "cura", "status": "preview_only", "versions": []}
            if path == "/install":
                self.assertEqual(payload, {"engine": "snapmakerorca", "version": version,
                                           "bundle_sha256": "b" * 64})
                return {"operation": {"id": operation_id, "engine": "snapmakerorca",
                                      "version": version, "status": "queued"}}
            if path == "/activate":
                self.assertEqual(payload, {"engine": "snapmakerorca", "version": version})
                return {"operation": {"id": str(uuid.uuid4()), "engine": "snapmakerorca",
                                      "version": version, "status": "queued"}}
            raise AssertionError(path)

        with (patch("core.slicer_engine_management_api.installer_request", side_effect=installer),
              patch("core.slicer_engine_management_api.resolve_official_release") as resolve):
            listed = self.client.get(self.endpoint + "?view=releases").json()
            self.assertEqual(listed["approved_releases"], [beta])
            resolve.assert_called_once_with("snapmakerorca", version)
            response = self.client.post(self.endpoint, data={
                "engine": "snapmakerorca", "version": version, "action": "install",
                "release_sha256": "b" * 64}, content_type="application/json")
            self.assertEqual(response.status_code, 202, response.content)
            self.assertEqual(response.json()["operation"]["version"], version)
            SlicerEngineOperation.objects.filter(pk=operation_id).update(status="completed")
            status = self.client.get(self.endpoint + "?view=status").json()
            self.assertEqual(status["installed_versions"], inventory)
            response = self.client.post(self.endpoint, data={
                "engine": "snapmakerorca", "version": version, "action": "activate",
                "release_sha256": "0" * 64}, content_type="application/json")
            self.assertEqual(response.status_code, 202, response.content)

    @patch.dict(os.environ, {"MAKERVAULT_SLICER_INSTALLER_URL": "http://slicer-worker:8091"})
    def test_signed_in_user_can_queue_official_install_and_competing_blocked(self):
        import uuid
        operation_id = str(uuid.uuid4())
        release = {"engine": "crealityprint", "version": "7.3.1",
                   "bundle_sha256": "b" * 64, "binary_sha256": "b" * 64,
                   "architecture": "linux/amd64", "notes": "Creality Print",
                   "asset_size": 191511032}
        def installer(method, path, payload=None):
            if (method, path, payload) == ("POST", "/cura-profiles", {"engine": "cura", "action": "versions"}):
                return {"engine": "cura", "status": "preview_only", "versions": []}
            if path == "/catalog":
                return {"releases": [release]}
            if path == "/status":
                return {"operations": []}
            if path == "/install":
                assert payload == {
                    "engine": "crealityprint", "version": "7.3.1",
                    "bundle_sha256": "b" * 64,
                }
                return {"operation": {
                    "id": operation_id, "engine": "crealityprint",
                    "version": "7.3.1", "status": "queued",
                }}
            raise AssertionError("Unexpected installer request")
        self.client.force_login(self.user)
        with patch("core.slicer_engine_management_api.installer_request", side_effect=installer):
            listing = self.client.get(self.endpoint).json()
            self.assertTrue(listing["installation_available"])
            payload = {"engine": "crealityprint", "version": "7.3.1",
                       "action": "install", "release_sha256": "b" * 64}
            first = self.client.post(self.endpoint, data=payload,
                                     content_type="application/json")
            self.assertEqual(first.status_code, 202, first.content)
            self.assertEqual(first.json()["operation"]["status"], "queued")
            self.assertEqual(self.client.post(self.endpoint, data=payload,
                             content_type="application/json").status_code, 409)
            self.assertEqual(SlicerEngineOperation.objects.count(), 1)

    @patch.dict(os.environ, {"MAKERVAULT_SLICER_INSTALLER_URL": "http://slicer-worker:8091"})
    def test_status_progress_is_copied_from_installer(self):
        import uuid
        from core.models import SlicerEngineOperation
        record = SlicerEngineOperation.objects.create(
            requested_by=self.user, engine="crealityprint", version="7.3.1",
            action="install", release_sha256="a" * 64)
        def installer(method, path, payload=None):
            if path == "/catalog":
                return {"releases": []}
            return {"operations": [{
                "id": str(record.pk), "engine": "crealityprint", "version": "7.3.1",
                "status": "completed", "progress": 100,
                "message": "Installed and activated",
            }]}
        self.client.force_login(self.user)
        with patch("core.slicer_engine_management_api.installer_request", side_effect=installer):
            response = self.client.get(self.endpoint)
        self.assertEqual(response.status_code, 200, response.content)
        record.refresh_from_db()
        self.assertEqual(record.status, "completed")
        self.assertEqual(record.progress, 100)
        self.assertIsNotNone(record.completed_at)

    @patch.dict(os.environ, {"MAKERVAULT_SLICER_INSTALLER_URL": "http://slicer-worker:8091"})
    def test_catalogue_outage_preserves_installed_inventory(self):
        from core.slicer_engine_installer_client import EngineInstallerUnavailable
        self.client.force_login(self.user)
        inventory = {"orcaslicer": [{"version": "2.5.0", "active": True}]}
        def installer(method, path, payload=None):
            if path == "/status":
                return {"installed_versions": inventory}
            raise EngineInstallerUnavailable("upstream unavailable")
        with patch("core.slicer_engine_management_api.installer_request", side_effect=installer):
            result = self.client.get(self.endpoint).json()
        self.assertTrue(result["installer_configured"])
        self.assertTrue(result["host_updater_connected"])
        self.assertEqual(result["catalogue_status"], "unavailable")
        self.assertEqual(result["installed_versions"], inventory)
        self.assertFalse(result["installation_available"])
        with patch("core.slicer_engine_management_api.installer_request",
                   side_effect=EngineInstallerUnavailable("DNS failed")):
            result = self.client.get(self.endpoint).json()
        self.assertTrue(result["installer_configured"])
        self.assertFalse(result["host_updater_connected"])
        self.assertEqual(result["catalogue_status"], "not_checked")

    @patch.dict(os.environ, {"MAKERVAULT_SLICER_INSTALLER_URL": "http://slicer-worker:8091"})
    def test_installed_versions_are_visible_without_new_release_catalogue(self):
        self.client.force_login(self.user)
        def installer(method, path, payload=None):
            if (method, path, payload) == ("POST", "/cura-profiles", {"engine": "cura", "action": "versions"}):
                return {"engine": "cura", "status": "preview_only", "versions": []}
            if path == "/status":
                return {"operations": [], "installed_versions": {
                    "orcaslicer": [
                        {"version": "2.5.0", "active": True},
                        {"version": "2.4.2", "active": False},
                    ]}}
            if path == "/catalog":
                return {"releases": []}
            raise AssertionError(path)
        with patch("core.slicer_engine_management_api.installer_request", side_effect=installer):
            result = self.client.get(self.endpoint).json()
        self.assertEqual(len(result["installed_versions"]["orcaslicer"]), 2)
        self.assertTrue(result["host_updater_connected"])
        self.assertFalse(result["installation_available"])

    @patch.dict(os.environ, {"MAKERVAULT_SLICER_INSTALLER_URL": "http://slicer-worker:8091"})
    def test_any_signed_in_user_can_switch_and_uninstall_unless_restricted(self):
        import uuid
        from core.models import SlicerEngineAccessSettings
        self.client.force_login(self.user)
        calls = []
        def installer(method, path, payload=None):
            calls.append((method, path, payload))
            if path == "/status":
                return {"operations": []}
            if path == "/catalog":
                return {"releases": []}
            if path in {"/activate", "/uninstall"}:
                return {"operation": {"id": str(uuid.uuid4()),
                        "engine": payload["engine"], "version": payload["version"],
                        "status": "queued"}}
            raise AssertionError(path)
        switch = {"engine": "orcaslicer", "version": "2.4.2",
                  "action": "activate", "release_sha256": "0" * 64}
        remove = {"engine": "orcaslicer", "version": "all",
                  "action": "uninstall", "release_sha256": "0" * 64}
        with patch("core.slicer_engine_management_api.installer_request", side_effect=installer):
            response = self.client.post(self.endpoint, data=switch, content_type="application/json")
            self.assertEqual(response.status_code, 202, response.content)
            self.assertIn(("POST", "/activate",
                           {"engine": "orcaslicer", "version": "2.4.2"}), calls)
            self.assertEqual(self.client.post(self.endpoint, data=remove,
                             content_type="application/json").status_code, 409)
            # A completed operation no longer blocks subsequent user changes.
            SlicerEngineOperation.objects.update(status="completed")
            response = self.client.post(self.endpoint, data=remove, content_type="application/json")
            self.assertEqual(response.status_code, 202, response.content)
            self.assertIn(("POST", "/uninstall", {"engine": "orcaslicer", "version": "all"}), calls)
            SlicerEngineAccessSettings.objects.create(
                restrict_engine_management_to_admins=True)
            self.assertEqual(self.client.post(self.endpoint, data=remove,
                             content_type="application/json").status_code, 403)

    @patch.dict(os.environ, {"MAKERVAULT_SLICER_INSTALLER_URL": "http://slicer-worker:8091"})
    def test_engine_lifecycle_rejects_untrusted_request_forms(self):
        self.client.force_login(self.user)
        for mutation in (
            {"engine": "orcaslicer", "version": "all",
             "action": "activate", "release_sha256": "1" * 64},
            {"engine": "../orcaslicer", "version": "all",
             "action": "uninstall", "release_sha256": "0" * 64},
            {"engine": "orcaslicer", "version": "2.5.0",
             "action": "uninstall", "release_sha256": "0" * 64},
        ):
            with self.subTest(mutation=mutation):
                self.assertEqual(self.client.post(
                    self.endpoint, data=mutation,
                    content_type="application/json").status_code, 400)

    def test_release_validation_fails_closed(self):
        from core.slicer_engine_releases import validated_releases
        with patch("core.slicer_engine_releases.APPROVED_RELEASES", ({
            "engine": "crealityprint", "version": "../", "bundle_url": "http://example",
        },)):
            with self.assertRaises(ValueError):
                validated_releases()

    @patch.dict(os.environ, {"MAKERVAULT_SLICER_INSTALLER_URL": "http://slicer-worker:8091"})
    def test_anycubic_can_install_an_exact_reviewed_release_before_profiles_exist(self):
        import uuid
        community = {"engine": "anycubicslicernext", "version": "2.0.0.7",
                     "bundle_sha256": "a" * 64, "architecture": "linux/amd64",
                     "source": "community-anycubic-appimage", "provider": "MineTech13/anycubic-slicer-next",
                     "distribution_reviewed": True, "runtime_approved": False}
        official = {**community, "bundle_sha256": "b" * 64,
                    "source": "official-anycubic-apt"}
        unreviewed = {**community, "bundle_sha256": "c" * 64, "distribution_reviewed": False}
        unknown_source = {**community, "bundle_sha256": "d" * 64, "source": "unknown-mirror"}
        wrong_arch = {**community, "bundle_sha256": "e" * 64, "architecture": "linux/arm64"}
        releases = [official, community, unreviewed, unknown_source, wrong_arch]
        operation_id = str(uuid.uuid4())

        def installer(method, path, payload=None):
            if (method, path, payload) == ("POST", "/cura-profiles", {"engine": "cura", "action": "versions"}):
                return {"engine": "cura", "status": "preview_only", "versions": []}
            if path == "/status":
                return {"operations": []}
            if path == "/catalog":
                return {"releases": releases}
            if path == "/install":
                self.assertEqual(payload, {"engine": "anycubicslicernext", "version": "2.0.0.7",
                                           "bundle_sha256": community["bundle_sha256"]})
                return {"operation": {"id": operation_id, "engine": "anycubicslicernext",
                                      "version": "2.0.0.7", "status": "queued"}}
            raise AssertionError("Unexpected installer request")

        self.client.force_login(self.user)
        with patch("core.slicer_engine_management_api.installer_request", side_effect=installer) as request, \
                patch("core.slicer_engine_management_api.resolve_official_release",
                      side_effect=AssertionError("Anycubic must not resolve public git profiles")):
            listing = self.client.get(self.endpoint).json()
            self.assertEqual(listing["approved_releases"], [official, community])
            payload = {"engine": "anycubicslicernext", "version": "2.0.0.7",
                       "action": "install", "release_sha256": community["bundle_sha256"]}
            for edit in ({"version": "2.0.0.8"}, {"release_sha256": "f" * 64},
                         {"release_sha256": unreviewed["bundle_sha256"]},
                         {"release_sha256": unknown_source["bundle_sha256"]},
                         {"release_sha256": wrong_arch["bundle_sha256"]}):
                for action in ("install", "update"):
                    with self.subTest(edit=edit, action=action):
                        rejected = self.client.post(self.endpoint, data={**payload, "action": action, **edit},
                                                    content_type="application/json")
                        self.assertEqual(rejected.status_code, 409)
            self.assertFalse(any(call.args[1] == "/install" for call in request.call_args_list))
            self.assertFalse(SlicerEngineOperation.objects.exists())
            result = self.client.post(self.endpoint, data=payload, content_type="application/json")
            self.assertEqual(result.status_code, 202, result.content)
            self.assertEqual(result.json()["operation"]["id"], operation_id)

    @patch.dict(os.environ, {"MAKERVAULT_SLICER_INSTALLER_URL": "http://slicer-worker:8091"})
    def test_download_requires_matching_catalogue_for_every_engine(self):
        from core.slicer_official_release_resolver import approved_catalogue_versions
        engines = ("orcaslicer", "crealityprint", "bambustudio", "prusaslicer", "snapmakerorca")
        releases = [{"engine": engine, "version": version}
                    for engine in engines
                    for version in (*approved_catalogue_versions(engine), "99.99.99")]
        self.client.force_login(self.admin)
        def installer(method, path, payload=None):
            if path == "/catalog":
                return {"releases": releases}
            if path == "/status":
                return {"operations": []}
            if (method, path) == ("POST", "/cura-profiles"):
                self.assertEqual(payload.get("engine"), "cura")
                if payload == {"engine": "cura", "action": "versions"}:
                    return {"engine": "cura", "status": "preview_only", "versions": []}
                if payload == {"engine": "cura", "action": "preview-selection"}:
                    return {"engine": "cura", "status": "preview_only", "selection": None}
            raise AssertionError("Unsupported download must not reach installer")
        with patch("core.slicer_engine_management_api.installer_request", side_effect=installer), \
                patch("core.slicer_official_release_resolver._get_json", side_effect=__import__("core.slicer_official_profiles", fromlist=["OfficialProfileError"]).OfficialProfileError("Unavailable")):
            listing = self.client.get(self.endpoint).json()["approved_releases"]
            self.assertEqual(listing, [row for row in releases if row["version"] != "99.99.99"])
            for engine in engines:
                for action in ("install", "update"):
                    with self.subTest(engine=engine, action=action):
                        response = self.client.post(self.endpoint, data={
                            "engine": engine, "version": "99.99.99", "action": action,
                            "release_sha256": "a" * 64}, content_type="application/json")
                        self.assertEqual(response.status_code, 409)

    @patch.dict(os.environ, {"MAKERVAULT_SLICER_INSTALLER_URL": "http://slicer-worker:8091"})
    @patch("core.slicer_engine_management_api.installer_request")
    def test_cura_signed_preview_respects_management_policy_and_never_becomes_an_active_engine(self, installer):
        import uuid
        op_id = str(uuid.uuid4())
        selected = {"version": "5.14.0", "candidate_only": True, "source_receipt_sha256": "b" * 64}

        def respond(method, path, payload=None):
            if (method, path) == ("GET", "/status"):
                return {"cura_preview_install_available": True, "operations": []}
            if (method, path) == ("GET", "/catalog"):
                return {"releases": []}
            if (method, path) == ("POST", "/cura-profiles"):
                if payload == {"engine": "cura", "action": "versions"}:
                    return {"engine": "cura", "status": "preview_only",
                            "versions": [{**selected, "status": "baseline_qualified"}]}
                if payload == {"engine": "cura", "action": "preview-selection"}:
                    return {"engine": "cura", "status": "preview_only", "selection": selected}
            if (method, path) == ("POST", "/cura-preview-select"):
                self.assertEqual(payload, {"version": "5.14.0"})
                return {"engine": "cura", "status": "preview_only", "selection": selected}
            if (method, path) == ("POST", "/cura-preview-install"):
                assert payload == {"version": "5.14.0"}
                return {"operation": {"id": op_id, "engine": "cura",
                                      "version": "5.14.0", "status": "queued"}}
            raise AssertionError("Unexpected installer request")
        installer.side_effect = respond
        data = {"engine": "cura", "version": "5.14.0", "action": "install",
                "release_sha256": "0" * 64}
        def post(**overrides):
            return self.client.post(self.endpoint, data={**data, **overrides},
                                    content_type="application/json")
        from core.models import SlicerEngineAccessSettings
        policy = SlicerEngineAccessSettings.current()
        self.assertFalse(policy.restrict_engine_management_to_admins)
        self.client.force_login(self.user)
        self.assertTrue(self.client.get(self.endpoint).json()["cura_preview_install_available"])
        policy.restrict_engine_management_to_admins = True
        policy.save()
        self.assertFalse(self.client.get(self.endpoint).json()["cura_preview_install_available"])
        self.assertEqual(post().status_code, 403)
        self.assertEqual(post(action="activate").status_code, 403)
        self.client.force_login(self.admin)
        self.assertTrue(self.client.get(self.endpoint).json()["cura_preview_install_available"])
        policy.restrict_engine_management_to_admins = False
        policy.save()
        self.client.force_login(self.user)
        listing = self.client.get(self.endpoint).json()
        self.assertTrue(listing["cura_preview_install_available"])
        self.assertEqual(listing["cura_preview_selected_version"], "5.14.0")
        def combined_response(candidate):
            def respond_with_selection(method, path, payload=None):
                if payload == {"engine": "cura", "action": "preview-selection"}:
                    raise AssertionError("Combined inventory must not fetch selection twice")
                result = respond(method, path, payload)
                if payload == {"engine": "cura", "action": "versions"}:
                    return {**result, "selection": candidate}
                return result
            return respond_with_selection

        for candidate, expected in (
            (selected, "5.14.0"),
            (None, None),
            ({**selected, "source_receipt_sha256": "c" * 64}, None),
        ):
            installer.side_effect = combined_response(candidate)
            snapshot = self.client.get(self.endpoint + "?view=status").json()
            self.assertEqual(snapshot["cura_preview_selected_version"], expected)
            self.assertEqual(snapshot["cura_preview_versions"][0]["version"], "5.14.0")
        installer.side_effect = respond

        self.assertFalse(listing["installation_available"])
        self.assertNotIn("cura", listing["installed_versions"])
        for overrides in ({"action": "uninstall"}, {"version": "5.14.0-beta"},
                          {"release_sha256": "a" * 64}):
            with self.subTest(overrides=overrides):
                self.assertEqual(post(**overrides).status_code, 400)
        for action in ("activate", "rollback"):
            result = post(action=action)
            self.assertEqual(result.status_code, 200, result.content)
            self.assertEqual(result.json(), {"engine": "cura", "status": "preview_only", "selection": selected})
        self.assertFalse(SlicerEngineOperation.objects.filter(engine="cura").exists())
        for action in ("install", "update"):
            with self.subTest(action=action):
                result = post(action=action)
                self.assertEqual(result.status_code, 202, result.content)
                self.assertEqual(result.json()["operation"]["id"], op_id)
                self.assertTrue(SlicerEngineOperation.objects.filter(pk=op_id, engine="cura", action=action).exists())
                self.assertEqual(post().status_code, 409)
                SlicerEngineOperation.objects.filter(pk=op_id).delete()

    @patch.dict(os.environ, {"MAKERVAULT_SLICER_INSTALLER_URL": "http://slicer-worker:8091"})
    @patch("core.slicer_engine_management_api.installer_request")
    def test_cura_preview_catalogue_is_only_read_on_explicit_authorised_request(self, installer):
        from core.models import SlicerEngineAccessSettings
        policy = SlicerEngineAccessSettings.current()
        policy.restrict_engine_management_to_admins = True
        policy.save()
        endpoint = self.endpoint + "?catalogue=cura-preview"
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(endpoint).status_code, 403)
        installer.assert_not_called()
        self.client.force_login(self.admin)
        installer.return_value = {"versions": ["5.14.0"]}
        self.assertEqual(self.client.get(endpoint).json(), {"versions": ["5.14.0"]})
        installer.assert_called_once_with("GET", "/cura-preview-releases")
        installer.return_value = {"versions": ["5.14.0-test"]}
        self.assertEqual(self.client.get(endpoint).status_code, 503)

    def test_installer_progress_rejects_mismatched_identity_and_regression(self):
        from core.models import SlicerEngineOperation
        from core.slicer_engine_management_api import _sync_operations
        record = SlicerEngineOperation.objects.create(
            requested_by=self.user, engine="crealityprint", version="7.3.1",
            action="install", release_sha256="a" * 64, progress=50,
            status="downloading")
        row = {"id": str(record.pk), "engine": record.engine,
               "version": record.version, "status": "completed", "progress": 100}
        for change in ({"engine": "cura"}, {"version": "7.3.2"}):
            _sync_operations([{**row, **change}])
            record.refresh_from_db()
            self.assertEqual(record.status, "downloading")
        _sync_operations([{**row, "status": "verifying", "progress": 20}])
        record.refresh_from_db()
        self.assertEqual(record.progress, 50)
        _sync_operations([row])
        record.refresh_from_db()
        self.assertEqual(record.status, "completed")
        self.assertEqual(record.progress, 100)
