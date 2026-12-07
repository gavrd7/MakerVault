"""Anycubic imported native preset resolution must retain Orca family scope."""
import hashlib
import io
import json
from types import SimpleNamespace
from unittest.mock import Mock

from django.test import SimpleTestCase

from core.slicer_native_resolution import resolved_native_profile


class AnycubicNativeResolutionTests(SimpleTestCase):
    def test_candidate_orca_json_is_resolved_without_binary_approval(self):
        raw = b'{"name":"Anycubic local test","type":"machine","nozzle_diameter":["0.4"]}'
        asset = SimpleNamespace(
            owner_id=5,
            file=SimpleNamespace(name="anycubic.json", storage=Mock(
                open=Mock(side_effect=lambda *a, **kw: io.BytesIO(raw)))) ,
        )
        profile = SimpleNamespace(
            engine="anycubicslicernext", pk=100, owner_id=5,
            file_asset=asset, content_sha256=hashlib.sha256(raw).hexdigest(),
        )
        result = json.loads(resolved_native_profile(profile))
        self.assertEqual(result["name"], "Anycubic local test")
        self.assertEqual(result["nozzle_diameter"], ["0.4"])

    def test_modified_profile_digest_is_rejected(self):
        raw = b'{"name":"Anycubic local test","type":"machine"}'
        asset = SimpleNamespace(owner_id=5, file=SimpleNamespace(
            name="anycubic.json", storage=Mock(
                open=Mock(side_effect=lambda *a, **kw: io.BytesIO(raw)))))
        profile = SimpleNamespace(engine="anycubicslicernext", pk=101, owner_id=5,
                                  file_asset=asset, content_sha256="f" * 64)
        with self.assertRaisesRegex(ValueError, "content changed"):
            resolved_native_profile(profile)
