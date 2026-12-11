"""Opt-in artwork qualification against the independently staged signed release."""
import base64
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
import subprocess
import unittest
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, LiveServerTestCase, TestCase, override_settings
from PIL import Image
import requests

from core import slicer_engine_installer_client
from core.slicer_cura_preview_contract import MAX_ARTWORK_PNG_BYTES
from slicer_worker import engine_installer_service
from slicer_worker.cura_resource_manifest import read_cura_resource_manifest
from slicer_worker.cura_version_store import read_qualified_cura_version

from .cura_test_transport import loopback

STORE = os.environ.get("MAKERVAULT_CURA_TEST_STORE")
VERSION = "5.14.0"
ROUTE = "/api/printing/slicer/official-cura-artwork/"


@contextmanager
def artwork_installer():
    """Use the production authorization and artwork handler, without other routes."""
    class ArtworkOnlyHandler(engine_installer_service.Handler):
        def do_GET(self):
            self.respond(404, {"error": "Not found."})

        def do_POST(self):
            if self.path == "/cura-profiles":
                return super().do_POST()
            self.respond(404, {"error": "Not found."})

    token = secrets.token_urlsafe(32)
    with (patch.object(engine_installer_service, "STORE", Path(STORE).parent),
          patch.object(engine_installer_service, "TOKEN", token),
          loopback(ArtworkOnlyHandler) as origin,
          patch.object(slicer_engine_installer_client, "_connection", return_value=(origin, token))):
        yield origin, token


@unittest.skipUnless(STORE, "Requires an isolated, officially signed Cura test store.")
class SignedCuraArtworkTests(TestCase):
    def test_native_textures_and_procedural_fallback_over_authenticated_interfaces(self):
        runtime, receipt = read_qualified_cura_version(Path(STORE), VERSION)
        manifest = read_cura_resource_manifest(runtime, VERSION)
        self.client.force_login(get_user_model().objects.create_user("artwork-viewer"))
        self.assertEqual(Client().get(ROUTE, {"version": VERSION, "machine": "ultimaker_s5"}).status_code, 302)
        with artwork_installer() as (origin, token), requests.Session() as http:
            http.trust_env = False
            def request_installer(machine, credential):
                return http.post(
                    origin + "/cura-profiles",
                    headers={"Authorization": "Bearer " + credential},
                    json={"engine": "cura", "action": "artwork", "version": VERSION, "machine_id": machine},
                    timeout=10,
                )
            self.assertEqual(request_installer("ultimaker_s5", "invalid").status_code, 403)
            for machine, expected_name in (
                ("ultimaker_s5", "UltimakerS5backplate.png"),
                ("anycubic_chiron", "anycubic-chiron.png"),
                ("ankermake_m5c", "ankermake_m5c.png"),
                ("predator", "anycubic_predator.png"),
                ("peopoly_moai", "moai.jpg"),
            ):
                with self.subTest(machine=machine):
                    source = request_installer(machine, token)
                    self.assertEqual(source.status_code, 200)
                    source = source.json()
                    self.assertEqual(source["native_texture"], expected_name)
                    self.assertEqual(source["source_receipt_sha256"], receipt["source_receipt_sha256"])
                    raw = base64.b64decode(source["base64"], validate=True)
                    self.assertEqual(sha256(raw).hexdigest(), manifest["images/" + expected_name])
                    response = self.client.get(ROUTE, {"version": VERSION, "machine": machine})
                    self.assertEqual(response.status_code, 200, response.content[:512])
                    self.assertEqual(response["Content-Type"], "image/png")
                    # A runtime can be removed or published again under the
                    # same version with a different signature-bound receipt.
                    self.assertEqual(response["Cache-Control"], "private, no-store")
                    self.assertEqual(response["X-Content-Type-Options"], "nosniff")
                    self.assertLessEqual(len(response.content), MAX_ARTWORK_PNG_BYTES)
                    with (Image.open(BytesIO(raw)) as original, Image.open(BytesIO(response.content)) as clean):
                        clean.load()
                        self.assertEqual((clean.mode, clean.format), ("RGBA", "PNG"))
                        self.assertAlmostEqual(clean.width / clean.height, original.width / original.height, delta=.01)
                        print(f"Signed Cura artwork {machine}: {len(raw)} source bytes -> "
                              f"{len(response.content)} PNG bytes ({clean.width}x{clean.height})")
            for machine in ("creality_ender3", "creality_ender3v2neo"):
                payload = request_installer(machine, token).json()
                self.assertTrue(payload["fallback"])
                self.assertNotIn("base64", payload)
                denied = self.client.get(ROUTE, {"version": VERSION, "machine": machine})
                self.assertEqual(denied.status_code, 404)
                self.assertEqual(denied.json()["fallback"], "procedural")
                self.assertEqual(denied["Cache-Control"], "private, no-store")
            absent = self.client.get(ROUTE, {"version": "0.0.0", "machine": "ultimaker_s5"})
            self.assertEqual(absent.status_code, 503)


@unittest.skipUnless(STORE and os.environ.get("MAKERVAULT_CURA_TEST_BROWSER") == "1",
                     "Requires signed Cura plus opt-in local Chromium.")
@override_settings(SESSION_COOKIE_SECURE=False, SECURE_SSL_REDIRECT=False)
class SignedCuraArtworkRendererTests(LiveServerTestCase):
    host = "127.0.0.1"

    def test_real_artwork_and_procedural_fallback_in_shared_webgl_editor(self):
        self.client.force_login(get_user_model().objects.create_user("live-artwork-viewer"))
        session = self.client.cookies[settings.SESSION_COOKIE_NAME].value
        root = Path(__file__).resolve().parents[3]
        with artwork_installer():
            try:
                result = subprocess.run(
                    ["node", "tests/browser/cura-artwork-smoke.mjs"], cwd=root / "frontend", check=False,
                    input=json.dumps({"origin": self.live_server_url, "cookie": [settings.SESSION_COOKIE_NAME, session]}),
                    text=True, capture_output=True, timeout=120,
                )
            except subprocess.TimeoutExpired as exc:
                self.fail(f"Chromium smoke timed out: {exc.stdout!r} {exc.stderr!r}")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        print(result.stdout)
