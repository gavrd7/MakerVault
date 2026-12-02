"""Pinned Elegoo Slicer catalogue and shared import contract tests."""
import json
from unittest.mock import patch

from django.test import SimpleTestCase

from core.slicer_elegoo_official_profiles import (
    ENGINE_VERSION, OfficialProfileError, VENDORS,
    available_elegoo_vendors, search_elegoo_profiles,
)
from core.slicer_official_chain import official_profile_chain
from core.slicer_official_release_resolver import resolve_official_release
from core.slicer_native_filament_catalogues import native_filament_manufacturers


class ElegooNativeCatalogueTests(SimpleTestCase):
    def test_pinned_release_and_other_manufacturers(self):
        release = resolve_official_release("elegooslicer", ENGINE_VERSION)
        self.assertEqual(release.source, "elegooofficial/ElegooSlicer")
        self.assertEqual(release.ref, "v1.5.3.5")
        vendors = {row["id"] for row in available_elegoo_vendors()}
        self.assertTrue({"Elegoo", "Creality", "Prusa", "Anycubic"} <= vendors)
        with patch("core.slicer_elegoo_official_profiles._entries", return_value=[]):
            self.assertEqual(vendors | {"Generic"}, set(native_filament_manufacturers("elegooslicer", ENGINE_VERSION)))
        self.assertEqual(VENDORS[0], "Elegoo")
        with self.assertRaises(OfficialProfileError):
            available_elegoo_vendors("2.4.2")

    def test_search_preserves_upstream_vendor_identity(self):
        manifest = {
            "name": "Creality",
            "machine_list": [{"name": "Creality K1 (0.4 nozzle)",
                              "sub_path": "machine/Creality K1 (0.4 nozzle).json"}],
            "process_list": [], "filament_list": [],
        }
        from core import slicer_elegoo_official_profiles as elegoo
        elegoo._manifest.cache_clear()
        try:
            with patch.object(elegoo, "_get_json",
                              return_value=(manifest, json.dumps(manifest).encode())):
                result = search_elegoo_profiles("K1", "printer", "Creality")
                self.assertEqual(result["profiles"][0]["name"], "Creality K1 (0.4 nozzle)")
                self.assertEqual(result["vendor"], "Creality")
                self.assertEqual(result["source"], "elegooofficial/ElegooSlicer")
        finally:
            elegoo._manifest.cache_clear()

    def test_imported_chain_requires_same_vendor_and_parent(self):
        from core import slicer_elegoo_official_profiles as elegoo
        manifest = {
            "name": "Creality",
            "machine_list": [
                {"name": "Common", "sub_path": "machine/Common.json"},
                {"name": "K1", "sub_path": "machine/K1.json"},
            ],
            "process_list": [], "filament_list": [],
        }
        parent = {"type": "machine", "name": "Common", "nozzle_diameter": ["0.4"]}
        child = {"type": "machine", "name": "K1", "inherits": "Common"}
        def source(url, max_bytes):
            if url.endswith("/Creality.json"):
                payload = manifest
            elif url.endswith("/Creality/machine/Common.json"):
                payload = parent
            elif url.endswith("/Creality/machine/K1.json"):
                payload = child
            else:
                raise AssertionError("Unexpected pinned source: " + url)
            raw = json.dumps(payload).encode()
            return payload, raw
        elegoo._manifest.cache_clear()
        try:
            with patch.object(elegoo, "_get_json", side_effect=source):
                chain = official_profile_chain(
                    "elegooslicer", "printer", "K1", "machine/K1.json",
                    "Creality", version=ENGINE_VERSION)
                self.assertEqual([row[0] for row in chain], ["Common", "K1"])
        finally:
            elegoo._manifest.cache_clear()

    def test_mismatched_vendor_is_not_imported(self):
        with self.assertRaises(OfficialProfileError):
            official_profile_chain(
                "elegooslicer", "printer", "K1", "machine/K1.json",
                "../Creality", version=ENGINE_VERSION)
