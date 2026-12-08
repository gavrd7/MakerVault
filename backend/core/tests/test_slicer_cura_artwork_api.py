"""Cura bed-art delivery is authenticated and re-encoded before display."""
import base64
from hashlib import sha256
from io import BytesIO
import json
from types import SimpleNamespace
from unittest.mock import patch

from django.test import RequestFactory, SimpleTestCase
from PIL import Image

from core import slicer_cura_artwork_api as tested


class CuraArtworkBrowserTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.user = SimpleNamespace(is_authenticated=True)
        output = BytesIO()
        Image.new("RGB", (4, 4), (100, 120, 140)).save(output, format="PNG")
        self.raw = output.getvalue()
        self.receipt = {
            "engine": "cura", "version": "5.14.0",
            "definition_id": "creality_ender3",
            "status": "preview_only", "candidate_only": True,
            "source_receipt_sha256": "a" * 64,
            "native_texture": "plate.png",
            "source_image_sha256": sha256(self.raw).hexdigest(),
            "base64": base64.b64encode(self.raw).decode(),
            "fallback": False,
        }

    def request(self, data=None):
        request = self.factory.get(
            "/api/printing/slicer/official-cura-artwork/",
            data=data or {"version": "5.14.0", "machine": "creality_ender3"},
        )
        request.user = self.user
        return request

    @patch.object(tested, "installer_request")
    def test_native_png_is_rewritten_from_verified_source(self, installer):
        installer.return_value = self.receipt
        response = tested.installed_cura_artwork(self.request())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/png")
        with Image.open(BytesIO(response.content)) as img:
            self.assertEqual(img.mode, "RGBA")
            self.assertEqual(img.size, (4, 4))
        installer.assert_called_once_with("POST", "/cura-profiles", {
            "engine": "cura", "action": "artwork",
            "version": "5.14.0", "machine_id": "creality_ender3",
        })

    @patch.object(tested, "installer_request")
    def test_missing_texture_signals_procedural_fallback(self, installer):
        installer.return_value = {
            key: value for key, value in self.receipt.items()
            if key not in ("base64", "source_image_sha256", "native_texture")
        }
        installer.return_value["fallback"] = True
        response = tested.installed_cura_artwork(self.request())
        self.assertEqual(response.status_code, 404)
        self.assertEqual(json.loads(response.content)["fallback"], "procedural")
        self.assertEqual(response["Cache-Control"], "private, no-store")

    @patch.object(tested, "installer_request")
    def test_mismatched_digest_is_not_rendered(self, installer):
        installer.return_value = {
            **self.receipt, "source_image_sha256": "0" * 64,
        }
        response = tested.installed_cura_artwork(self.request())
        self.assertEqual(response.status_code, 503)

    @patch.object(tested, "installer_request")
    def test_untrusted_printer_path_and_request_fields_rejected(self, installer):
        for params in (
            {"version": "5.14.0", "machine": "../bad"},
            {"version": "latest", "machine": "creality_ender3"},
            {"version": "5.14.0", "machine": "creality_ender3",
             "url": "https://other.example/plate.png"},
        ):
            with self.subTest(params=params):
                response = tested.installed_cura_artwork(self.request(params))
                self.assertEqual(response.status_code, 400)
        installer.assert_not_called()

    def test_requires_login(self):
        request = self.request()
        request.user = SimpleNamespace(is_authenticated=False)
        self.assertEqual(tested.installed_cura_artwork(request).status_code, 302)

    @patch.object(tested, "installer_request")
    def test_artwork_cannot_cross_machine_or_version(self, installer):
        for changed in (
            {"definition_id": "ultimaker_s5"},
            {"version": "5.13.0"},
            {"candidate_only": False},
            {"source_receipt_sha256": "invalid"},
        ):
            with self.subTest(changed=changed):
                installer.return_value = {**self.receipt, **changed}
                response = tested.installed_cura_artwork(self.request())
                self.assertEqual(response.status_code, 503)

    @patch.object(tested, "installer_request")
    def test_exact_version_and_machine_are_forwarded(self, installer):
        installer.return_value = {
            **self.receipt, "version": "5.13.0", "definition_id": "ultimaker_s5",
        }
        response = tested.installed_cura_artwork(self.request({
            "version": "5.13.0", "machine": "ultimaker_s5",
        }))
        self.assertEqual(response.status_code, 200)
        installer.assert_called_once_with("POST", "/cura-profiles", {
            "engine": "cura", "action": "artwork",
            "version": "5.13.0", "machine_id": "ultimaker_s5",
        })
        self.assertEqual(response["Cache-Control"], "private, max-age=3600")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")

    @patch.object(tested, "installer_request")
    def test_duplicate_selectors_are_rejected(self, installer):
        for query in (
            "version=5.14.0&version=5.13.0&machine=creality_ender3",
            "version=5.14.0&machine=creality_ender3&machine=ultimaker_s5",
        ):
            with self.subTest(query=query):
                request = self.factory.get("/api/printing/slicer/official-cura-artwork/?" + query)
                request.user = self.user
                self.assertEqual(tested.installed_cura_artwork(request).status_code, 400)
        installer.assert_not_called()
