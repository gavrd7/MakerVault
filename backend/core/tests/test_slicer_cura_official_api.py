import base64
import hashlib
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from core.models import SlicerProfile

URL = "/api/printing/slicer/official-profiles/"
RECEIPT = "a" * 64
RAW = b'{"name":"Ender-3","version":2}'
ROW = {"name": "Ender-3", "sub_path": "definitions/creality_ender3.def.json",
       "sha256": hashlib.sha256(RAW).hexdigest(), "definition_id": "creality_ender3",
       "vendor": "Creality3D", "family": "creality_base", "native_tools": 1}


class CuraOfficialProfilesTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser("cura")
        self.client.force_login(self.user)
        self.selection = {"engine": "cura", "engine_version": "5.14.0", "kind": "printer",
                          "vendor": ROW["vendor"], "name": ROW["name"], "sub_path": ROW["sub_path"],
                          "source_receipt": RECEIPT}

    def reply(self, method, path, payload):
        assert method == "POST" and path == "/cura-profiles"
        assert payload["action"] == "official-profiles"
        result = {"engine": "cura", "version": payload["version"], "kind": payload["kind"],
                  "source_receipt_sha256": RECEIPT}
        if payload["operation"] == "search":
            return {**result, "profiles": [ROW], "total_matches": 1}
        if payload["operation"] == "facets":
            return {**result, "vendors": [ROW["vendor"]], "models": [ROW["name"]], "brands": []}
        return {**result, "profile": ROW, "content": base64.b64encode(RAW).decode()}

    @patch("core.slicer_cura_official_api.installer_request", autospec=True)
    def test_standard_search_import_saved_profiles_and_owner_isolation(self, installer):
        installer.side_effect = self.reply
        filters = {"engine": "cura", "version": "5.14.0", "kind": "printer"}
        self.assertEqual(self.client.get(URL, {**filters, "catalogues": "1"}).json()["vendors"][1]["id"], "Creality3D")
        results = self.client.get(URL, {**filters, "q": "Ender-3"}).json()
        self.assertEqual(results["profiles"][0]["source_receipt"], RECEIPT)
        response = self.client.post(URL, self.selection, content_type="application/json")
        self.assertEqual(response.status_code, 201, response.content)
        profile_id = response.json()["profile"]["id"]
        profile = SlicerProfile.objects.get(pk=profile_id, owner=self.user)
        self.assertEqual(profile.status, "candidate")
        with profile.file_asset.file.open("rb") as f:
            self.assertEqual(f.read(), RAW)
        self.assertEqual(self.client.post(URL, self.selection, content_type="application/json").status_code, 200)
        saved = self.client.get("/api/printing/slicer/profiles/").json()["profiles"]
        self.assertEqual(saved[0]["cura_source"]["machine"], "creality_ender3")
        self.client.force_login(get_user_model().objects.create_user("other"))
        self.assertEqual(self.client.get("/api/printing/slicer/profiles/").json()["profiles"], [])
        self.assertEqual(self.client.post(URL, self.selection, content_type="application/json").status_code, 403)

    @patch("core.slicer_cura_official_api.installer_request", autospec=True)
    def test_standard_defaults_do_not_parse_cura_xml_as_json(self, installer):
        raw = b"<fdmmaterial/>"
        def reply(method, path, payload):
            row = {"name": payload["sub_path"].split("/")[-1], "vendor": "Generic",
                   "sub_path": payload["sub_path"], "sha256": hashlib.sha256(raw).hexdigest()}
            return {"engine": "cura", "version": "5.14.0", "kind": "filament",
                    "source_receipt_sha256": RECEIPT, "profile": row,
                    "content": base64.b64encode(raw).decode()}
        installer.side_effect = reply
        for name in ("pla.xml.fdm_material", "abs.xml.fdm_material"):
            response = self.client.post(URL, {**self.selection, "kind": "filament", "vendor": "Generic",
                "name": name, "sub_path": "materials/" + name}, content_type="application/json")
            self.assertEqual(response.status_code, 201, response.content)
        profile_id = response.json()["profile"]["id"]
        default = self.client.post(f"/api/printing/slicer/profiles/{profile_id}/default/",
                                   {"default": True}, content_type="application/json")
        self.assertEqual(default.status_code, 200, default.content)
        self.assertTrue(default.json()["profile"]["is_default"])

    @patch("core.slicer_cura_official_api.installer_request", autospec=True)
    def test_changed_source_is_not_imported(self, installer):
        installer.side_effect = self.reply
        response = self.client.post(URL, {**self.selection, "source_receipt": "b" * 64},
                                    content_type="application/json")
        self.assertEqual(response.status_code, 409)
        self.assertFalse(SlicerProfile.objects.exists())

    @patch("core.slicer_cura_official_api.installer_request", autospec=True)
    def test_label_update_reuses_the_exact_signed_import(self, installer):
        raw = b"<fdmmaterial/>"
        selection = {**self.selection, "kind": "filament", "vendor": "Generic",
                     "sub_path": "materials/generic_pla_175.xml.fdm_material"}
        for name, expected in (("Generic PLA", 201), ("Generic PLA (1.75 mm filament)", 200)):
            installer.return_value = {
                "engine": "cura", "version": selection["engine_version"], "kind": "filament",
                "source_receipt_sha256": RECEIPT,
                "profile": {"name": name, "vendor": "Generic", "sub_path": selection["sub_path"],
                            "sha256": hashlib.sha256(raw).hexdigest()},
                "content": base64.b64encode(raw).decode(),
            }
            response = self.client.post(URL, {**selection, "name": name}, content_type="application/json")
            self.assertEqual(response.status_code, expected, response.content)
        self.assertEqual(SlicerProfile.objects.filter(owner=self.user).count(), 1)

    def test_signed_fixture_uses_ordinary_search_and_import(self):
        import os
        if not os.environ.get("MAKERVAULT_CURA_TEST_STORE"):
            self.skipTest("signed Cura installer fixture not configured")
        from .cura_test_transport import native_transport
        from .test_slicer_cura_jobs import SELECTION

        version = SELECTION["version"]
        paths = {"printer": "definitions/" + SELECTION["machine"] + ".def.json",
                 "filament": SELECTION["material"], "process": SELECTION["quality"]}
        with native_transport(SELECTION, catalogue_only=True) as (receipt, _bed, _outputs):
            for kind, path in paths.items():
                response = self.client.get(URL, {"engine": "cura", "version": version, "kind": kind, "q": path})
                self.assertEqual(response.status_code, 200, response.content)
                item = next(row for row in response.json()["profiles"] if row["sub_path"] == path)
                self.assertEqual(item["source_receipt"], receipt)
                imported = self.client.post(URL, {"engine": "cura", "engine_version": version, "kind": kind,
                    "vendor": item["vendor"], "name": item["name"], "sub_path": path,
                    "source_receipt": receipt}, content_type="application/json")
                self.assertEqual(imported.status_code, 201, imported.content)
                self.assertEqual(imported.json()["profile"]["cura_source"]["path"], path)
        self.assertEqual(SlicerProfile.objects.filter(owner=self.user).count(), 3)
