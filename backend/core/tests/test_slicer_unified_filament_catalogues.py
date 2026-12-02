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
            with self.subTest(engine=engine), patch(
                "core.slicer_snapmaker_official_profiles._entries", return_value=[]
            ), patch(
                "core.slicer_elegoo_official_profiles._entries", return_value=[]
            ), patch(
                "core.slicer_official_profiles.all_official_filament_manufacturers",
                return_value=["Creality"],
            ):
                self.assertIn(expected, native_filament_manufacturers(engine, version))

    def test_generic_is_available_for_every_unified_filament_engine(self):
        from core.slicer_official_profiles import all_official_filament_manufacturers
        for engine, version in (
            ("orcaslicer", "2.5.0"),
            ("crealityprint", "7.3.1"),
            ("bambustudio", "02.09.01.70"),
            ("prusaslicer", "2.9.7"),
            ("snapmakerorca", "2.4.1"),
            ("elegooslicer", "1.5.3.5"),
        ):
            with self.subTest(engine=engine), patch(
                "core.slicer_official_profiles.official_filament_brands",
                return_value=["eSUN"],
            ), patch(
                "core.slicer_snapmaker_official_profiles._entries", return_value=[],
            ), patch(
                "core.slicer_elegoo_official_profiles._entries", return_value=[],
            ):
                brands = native_filament_manufacturers(engine, version)
                self.assertEqual(brands.count("Generic"), 1)
                self.assertEqual(brands, sorted(brands, key=str.casefold))
        with patch(
            "core.slicer_official_profiles.official_filament_brands",
            return_value=["eSUN"],
        ):
            self.assertIn("Generic", all_official_filament_manufacturers("2.5.0"))

    def test_generic_prusa_search_checks_native_sources_without_forging_vendor(self):
        queried = []

        def fake_search(query, kind, vendor, **kwargs):
            queried.append(vendor)
            self.assertEqual((query, kind), ("PLA", "filament"))
            return {"total_matches": 2, "profiles": [
                {"name": "Generic PLA @ " + vendor, "sub_path": vendor + ".ini"},
                {"name": "Premium PLA @ " + vendor, "sub_path": vendor + ".ini"},
            ]}

        with patch(
            "core.slicer_native_filament_catalogues.native_filament_manufacturers",
            return_value=["Creality", "Generic", "PrusaResearch"],
        ), patch(
            "core.slicer_prusa_official_profiles.search_prusa_profiles",
            side_effect=fake_search,
        ):
            result = search_native_filaments(
                "prusaslicer", "PLA", brand="Generic", version="2.9.7")

        self.assertCountEqual(queried, ["Creality", "PrusaResearch"])
        self.assertEqual(result["total_matches"], 2)
        self.assertEqual({row["vendor"] for row in result["profiles"]},
                         {"Creality", "PrusaResearch"})
        self.assertTrue(all(row["name"].startswith("Generic PLA")
                            for row in result["profiles"]))

    def test_generic_elegoo_search_includes_generic_base_and_vendor_presets(self):
        from core import slicer_elegoo_official_profiles as elegoo

        def fake_search(query, kind, vendor, **kwargs):
            if vendor == "OrcaFilamentLibrary":
                return {"total_matches": 2, "profiles": [
                    {"name": "Generic PLA @base",
                     "sub_path": "filament/base/Generic PLA.json"},
                    {"name": "Polymaker PLA",
                     "sub_path": "filament/Polymaker/PLA.json"},
                ]}
            return {"total_matches": 2, "profiles": [
                {"name": "Generic PLA @Elegoo",
                 "sub_path": "filament/Generic PLA.json"},
                {"name": "ELEGOO PLA", "sub_path": "filament/ELEGOO PLA.json"},
            ]}

        with patch.object(elegoo, "VENDORS", ("Elegoo", "OrcaFilamentLibrary")), patch(
            "core.slicer_native_filament_catalogues.native_filament_manufacturers",
            return_value=["Elegoo", "OrcaFilamentLibrary", "Generic", "Polymaker"],
        ), patch(
            "core.slicer_elegoo_official_profiles.search_elegoo_profiles",
            side_effect=fake_search,
        ):
            result = search_native_filaments(
                "elegooslicer", brand="Generic", version="1.5.3.5")

        self.assertEqual(result["total_matches"], 2)
        self.assertCountEqual([row["vendor"] for row in result["profiles"]],
                              ["Elegoo", "OrcaFilamentLibrary"])
        self.assertIn("filament/base/Generic PLA.json",
                      [row["sub_path"] for row in result["profiles"]])

    def test_orca_generic_filters_upstream_names_across_vendor_and_library(self):
        from core import slicer_official_profiles as official

        def entries(vendor, kind, version):
            if vendor == "OrcaFilamentLibrary":
                return [
                    ("Generic PETG @base", "filament/base/Generic PETG.json"),
                    ("eSUN PETG", "filament/eSUN/eSUN PETG.json"),
                ]
            return [
                ("Generic PLA @Creality", "filament/Generic PLA.json"),
                ("Creality Hyper PLA", "filament/Hyper PLA.json"),
            ]

        with patch.object(official, "VENDORS", ("Creality", "OrcaFilamentLibrary")), patch(
            "core.slicer_official_profiles.official_filament_brands",
            return_value=["eSUN"],
        ), patch(
            "core.slicer_official_profiles._entries", side_effect=entries,
        ):
            result = official.search_all_official_filaments(
                brand="Generic", version="2.5.0")

        self.assertEqual(result["total_matches"], 2)
        self.assertCountEqual([row["vendor"] for row in result["profiles"]],
                              ["Creality", "OrcaFilamentLibrary"])
        self.assertTrue(all("Generic" in row["name"] for row in result["profiles"]))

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
        with patch(
            "core.slicer_snapmaker_official_profiles._entries", return_value=[]
        ), self.assertRaises(OfficialProfileError):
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

    def test_elegoo_native_library_brands_are_selectable(self):
        with patch(
            "core.slicer_elegoo_official_profiles._entries",
            return_value=[
                ("Polymaker PLA", "filament/Polymaker/Polymaker PLA.json"),
                ("Generic PLA", "filament/base/Generic PLA.json"),
            ],
        ):
            self.assertIn("Polymaker", native_filament_manufacturers(
                "elegooslicer", "1.5.3.5"))

        def fake_search(query, kind, vendor, **kwargs):
            self.assertEqual(vendor, "OrcaFilamentLibrary")
            return {"total_matches": 2, "profiles": [
                {"name": "Polymaker PLA", "sub_path": "filament/Polymaker/PLA.json"},
                {"name": "Generic PLA", "sub_path": "filament/base/Generic PLA.json"},
            ]}
        with patch(
            "core.slicer_native_filament_catalogues.native_filament_manufacturers",
            return_value=["Elegoo", "Polymaker"],
        ), patch(
            "core.slicer_elegoo_official_profiles.search_elegoo_profiles",
            side_effect=fake_search,
        ):
            result = search_native_filaments(
                "elegooslicer", version="1.5.3.5", brand="Polymaker")
        self.assertEqual(result["total_matches"], 1)
        self.assertEqual(result["profiles"][0]["vendor"], "OrcaFilamentLibrary")
