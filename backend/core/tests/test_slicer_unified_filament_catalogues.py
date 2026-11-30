"""Contract tests for shared multi-engine manufacturer/filament browsing."""
from unittest.mock import patch

from django.test import SimpleTestCase

from core.slicer_native_filament_catalogues import (
    native_filament_manufacturers, search_native_filaments,
)
from core.slicer_official_profiles import OfficialProfileError


class SharedFilamentCatalogueTests(SimpleTestCase):
    def test_all_engine_vendor_lists_include_third_party_profiles(self):
        for engine, version, expected in (
            ("orcaslicer", "2.4.2", "Creality"),
            ("crealityprint", "7.3.1", "Prusa"),
            ("bambustudio", "02.09.01.70", "Elegoo"),
            ("prusaslicer", "2.9.7", "Creality"),
            ("snapmakerorca", "2.4.1", "Creality"),
        ):
            with self.subTest(engine=engine):
                self.assertIn(expected, native_filament_manufacturers(engine, version))

    def test_preserves_vendor_identity_through_shared_prusa_search(self):
        def fake_search(query, kind, vendor, **kwargs):
            self.assertEqual(kind, "filament")
            self.assertEqual(vendor, "Creality")
            self.assertEqual(kwargs["version"], "2.9.7")
            return {
                "total_matches": 1,
                "profiles": [{"name": "Generic PLA @Ender",
                              "sub_path": "Creality.ini"}],
            }
        with patch(
            "core.slicer_prusa_official_profiles.search_prusa_profiles",
            side_effect=fake_search,
        ):
            result = search_native_filaments(
                "prusaslicer", "PLA", brand="Creality", version="2.9.7")
        self.assertEqual(result["total_matches"], 1)
        self.assertEqual(result["profiles"][0]["vendor"], "Creality")
        self.assertEqual(result["source"], "prusa3d/PrusaSlicer")

    def test_across_sources_pagination_stays_stable(self):
        def fake_search(query, kind, vendor, **kwargs):
            return {
                "total_matches": 1,
                "profiles": [{"name": "PLA " + vendor,
                              "sub_path": "filament/" + vendor + ".json"}],
            }
        with patch(
            "core.slicer_native_filament_catalogues.native_filament_manufacturers",
            return_value=["Snapmaker", "Creality"],
        ), patch(
            "core.slicer_snapmaker_official_profiles.search_snapmaker_profiles",
            side_effect=fake_search,
        ):
            result = search_native_filaments(
                "snapmakerorca", version="2.4.1", offset=1)
        self.assertEqual(result["total_matches"], 2)
        self.assertEqual(result["profiles"][0]["vendor"], "Snapmaker")

    def test_unknown_filament_manufacturer_is_rejected(self):
        with self.assertRaises(OfficialProfileError):
            search_native_filaments(
                "snapmakerorca", version="2.4.1", brand="../untrusted")

    def test_lost_one_catalogue_does_not_discard_other_sources(self):
        def fake_search(query, kind, vendor, **kwargs):
            if vendor == "Creality":
                raise OfficialProfileError("Unavailable upstream source.")
            return {
                "total_matches": 1,
                "profiles": [{"name": "PLA", "sub_path": "filament/PLA.json"}],
            }
        with patch(
            "core.slicer_native_filament_catalogues.native_filament_manufacturers",
            return_value=["Snapmaker", "Creality"],
        ), patch(
            "core.slicer_snapmaker_official_profiles.search_snapmaker_profiles",
            side_effect=fake_search,
        ):
            result = search_native_filaments("snapmakerorca", version="2.4.1")
        self.assertEqual(result["partial_catalogues"], 1)
        self.assertEqual(result["profiles"][0]["vendor"], "Snapmaker")
