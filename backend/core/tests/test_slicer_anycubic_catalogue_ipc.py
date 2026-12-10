"""Owner-independent validation of authenticated Anycubic native profile replies."""
import base64
import hashlib
import json
from unittest.mock import patch

from django.test import SimpleTestCase

from core.slicer_anycubic_installed_profiles import (
    search_installed_anycubic, fetch_installed_anycubic_chain,
    AnycubicInstalledProfileError,
)


def preset(name, parent=None):
    data={"name":name}
    if parent:
        data["inherits"]=parent
    raw=json.dumps(data).encode()
    return {"name":name,
            "sub_path":"machine/"+name+".json",
            "sha256":hashlib.sha256(raw).hexdigest(),
            "base64":base64.b64encode(raw).decode()}


class AnycubicInstalledNativeProfileReplyTests(SimpleTestCase):
    def test_exact_release_index_identity_is_verified(self):
        reply={"engine":"anycubicslicernext","engine_version":"2.0.0.7",
               "kind":"printer","source":"installed-official-vendor-runtime",
               "profiles":[{k:v for k,v in preset("Kobra X").items() if k!="base64"}],
               "import_status":"candidate_only","total_matches":1}
        with patch("core.slicer_anycubic_installed_profiles.installer_request",return_value=reply):
            data=search_installed_anycubic("2.0.0.7","printer",query="Kobra")
            self.assertEqual(data["total_matches"],1)
        with patch("core.slicer_anycubic_installed_profiles.installer_request",
                   return_value={**reply,"engine_version":"2.0.0.6"}):
            with self.assertRaises(AnycubicInstalledProfileError):
                search_installed_anycubic("2.0.0.7","printer")

    def test_parent_chain_must_be_complete_ordered_and_sha_bound(self):
        entries=[preset("Kobra X base"),preset("Kobra X 0.4 nozzle","Kobra X base")]
        reply={"engine":"anycubicslicernext","engine_version":"2.0.0.7",
               "kind":"printer","source":"installed-official-vendor-runtime",
               "import_status":"candidate_only","profiles":entries}
        with patch("core.slicer_anycubic_installed_profiles.installer_request",return_value=reply):
            chain=fetch_installed_anycubic_chain(
                "2.0.0.7","printer",name="Kobra X 0.4 nozzle",
                sub_path="machine/Kobra X 0.4 nozzle.json")
        self.assertEqual(len(chain),2)
        bad=[dict(item) for item in entries]
        bad[-1]["sha256"]="a"*64
        with patch("core.slicer_anycubic_installed_profiles.installer_request",
                   return_value={**reply,"profiles":bad}):
            with self.assertRaises(AnycubicInstalledProfileError):
                fetch_installed_anycubic_chain(
                    "2.0.0.7","printer",name="Kobra X 0.4 nozzle",
                    sub_path="machine/Kobra X 0.4 nozzle.json")

    def test_cross_vendor_reply_never_accepts_other_vendor_identity(self):
        reply={"engine":"anycubicslicernext","engine_version":"2.0.0.7",
               "kind":"printer","source":"installed-official-vendor-runtime",
               "vendor":"Creality","profiles":[],"import_status":"candidate_only","total_matches":0}
        with patch("core.slicer_anycubic_installed_profiles.installer_request",return_value=reply):
            self.assertEqual(search_installed_anycubic("2.0.0.7","printer",vendor="Creality")["total_matches"],0)
            with self.assertRaises(AnycubicInstalledProfileError):
                search_installed_anycubic("2.0.0.7","printer",vendor="Elegoo")


    def test_distribution_does_not_gate_version_matched_catalogue(self):
        from core.slicer_anycubic_installed_profiles import installed_anycubic_vendors
        for source in ("installed-official-vendor-runtime", "installed-native-slicer-runtime",
                       "official-anycubic-apt", "community-anycubic-appimage"):
            for kind in ("printer", "filament", "process"):
                with self.subTest(source=source, kind=kind):
                    reply = {"engine": "anycubicslicernext", "engine_version": "2.0.0.7",
                             "kind": kind, "source": source, "import_status": "candidate_only",
                             "vendors": ["Anycubic", "Creality"]}
                    with patch("core.slicer_anycubic_installed_profiles.installer_request",
                               return_value=reply):
                        self.assertEqual(installed_anycubic_vendors("2.0.0.7", kind),
                                         ["Anycubic", "Creality"])
                    with patch("core.slicer_anycubic_installed_profiles.installer_request",
                               return_value={**reply, "source": "unknown"}):
                        with self.assertRaises(AnycubicInstalledProfileError):
                            installed_anycubic_vendors("2.0.0.7", kind)
