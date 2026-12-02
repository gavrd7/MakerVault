"""Cross-manufacturer native catalogue regression coverage.

No upstream network access or slicer binary is needed for these contract tests.
"""
from unittest.mock import patch

from django.test import SimpleTestCase

from core.slicer_official_profiles import OfficialProfileError
from core import slicer_prusa_official_profiles as prusa
from core import slicer_snapmaker_official_profiles as snapmaker


class NativeVendorCoverageTests(SimpleTestCase):
    def test_snapmaker_vendor_selector_covers_third_party_sources(self):
        vendors = {row["id"] for row in snapmaker.available_snapmaker_vendors()}
        self.assertTrue({"Snapmaker", "Creality", "Prusa", "Elegoo", "Anycubic"} <= vendors)
        with self.assertRaises(OfficialProfileError):
            snapmaker.available_snapmaker_vendors("unreviewed")

    def test_snapmaker_import_stays_inside_selected_upstream_catalogue(self):
        upstream = {
            "name": "Creality",
            "machine_list": [{"name": "Creality K1 (0.4 nozzle)",
                              "sub_path": "machine/Creality K1 (0.4 nozzle).json"}],
            "process_list": [], "filament_list": [],
        }
        snapmaker._manifest.cache_clear()
        with patch.object(snapmaker, "_get_json", return_value=(upstream, b"{}")) as fetch:
            response = snapmaker.search_snapmaker_profiles("K1", "printer", "Creality")
            self.assertEqual(response["profiles"][0]["name"], "Creality K1 (0.4 nozzle)")
            self.assertEqual(response["vendor"], "Creality")
            self.assertIn("/Creality.json", fetch.call_args.args[0])
        snapmaker._manifest.cache_clear()

    def test_snapmaker_rejects_identity_substitution(self):
        fake = {"name": "Snapmaker", "machine_list": [], "process_list": [],
                "filament_list": []}
        snapmaker._manifest.cache_clear()
        with patch.object(snapmaker, "_get_json", return_value=(fake, b"{}")):
            with self.assertRaises(OfficialProfileError):
                snapmaker.search_snapmaker_profiles("", "printer", "Creality")
        snapmaker._manifest.cache_clear()

    def test_prusa_third_party_vendor_selectable_with_native_ini(self):
        vendors = {row["id"] for row in prusa.available_prusa_vendors()}
        self.assertTrue({"Creality", "Anycubic", "Elegoo", "PrusaResearchINDX"} <= vendors)
        ini_sections = {
            "printer:Ender-3": {"nozzle_diameter": "0.4", "bed_shape": "0x0,220x0,220x220,0x220",
                                "printer_technology": "FFF"},
        }
        with patch.object(prusa, "_native_sections", return_value=ini_sections):
            result = prusa.search_prusa_profiles("Ender", "printer", "Creality")
            self.assertEqual(result["profiles"][0]["sub_path"], "Creality.ini")
            payload = prusa.fetch_prusa_profile("printer", "Ender-3", "Creality.ini", "Creality")
            self.assertIn(b"nozzle_diameter = 0.4", payload)
            with self.assertRaises(OfficialProfileError):
                prusa.fetch_prusa_profile("printer", "Ender-3", "Elegoo.ini", "Creality")
