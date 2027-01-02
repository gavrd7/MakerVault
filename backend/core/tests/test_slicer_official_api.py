"""Official preset browser imports remain owner-scoped and unverified."""
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase

from core.models import FileAsset, Printer, SlicerProfile
from core.slicer_official_profiles import OfficialProfileError


class OfficialProfileApiTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="official-owner", password="unused")
        self.other = get_user_model().objects.create_user(username="official-other", password="unused")
        self.user.user_permissions.add(Permission.objects.get(codename="add_fileasset"))
        self.url = "/api/printing/slicer/official-profiles/"
        self.payload = {
            "kind": "printer", "vendor": "Creality",
            "name": "Creality K2 0.4 nozzle",
            "sub_path": "machine/Creality K2 0.4 nozzle.json",
        }
        self.native = json.dumps({
            "type": "machine", "name": self.payload["name"],
            "inherits": "fdm_creality_common",
            "printable_area": ["0x0", "260x0", "260x260", "0x260"],
        }).encode()

    def post(self, payload=None):
        return self.client.post(
            self.url, data=json.dumps(payload or self.payload),
            content_type="application/json",
        )

    def test_search_is_authenticated_and_has_pinned_source(self):
        self.assertEqual(self.client.get(self.url, {"q": "K2"}).status_code, 302)
        self.client.force_login(self.user)
        with patch("core.slicer_api.search_official_profiles", return_value={
            "engine": "orcaslicer", "engine_version": "2.4.2",
            "profiles": [{"name": self.payload["name"], "sub_path": self.payload["sub_path"]}],
        }) as fetch:
            response = self.client.get(self.url, {"q": "K2", "kind": "printer"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["engine_version"], "2.4.2")
        self.assertEqual(fetch.call_args.args, ("K2", "printer", "Creality"))

    def test_unified_filament_manufacturers_include_printer_brands(self):
        self.client.force_login(self.user)
        with patch("core.slicer_api.all_official_filament_manufacturers",
                   return_value=["3D-Fuel", "Creality", "Elegoo", "eSUN"]) as brands:
            response = self.client.get(self.url, {
                "engine": "orcaslicer", "version": "2.5.0",
                "brands": "1", "unified_filaments": "1"})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn("Creality", response.json()["brands"])
        self.assertIn("Elegoo", response.json()["brands"])
        brands.assert_called_once_with("2.5.0")

    def test_unified_orca_filament_results_preserve_native_catalogue_vendor(self):
        self.client.force_login(self.user)
        def lookup(query, *, brand, version, printer_model=None, offset=0):
            self.assertEqual((query, brand, version), ("PLA", "Creality", "2.5.0"))
            self.assertIsNone(printer_model)
            return {
                "engine": "orcaslicer", "vendor": "Creality",
                "kind": "filament", "ref": "v2.5.0",
                "total_matches": 52, "profiles": [{
                    "name": "Creality PLA", "sub_path": "filament/PLA.json",
                    "vendor": "Creality",
                }] if offset == 40 else [{
                    "name": "Creality Library PLA",
                    "sub_path": "filament/Creality/PLA.json",
                    "vendor": "OrcaFilamentLibrary",
                }]
            }
        with patch("core.slicer_api.search_all_official_filaments",
                   side_effect=lookup) as search:
            first = self.client.get(self.url, {
                "engine": "orcaslicer", "version": "2.5.0",
                "kind": "filament", "brand": "Creality",
                "q": "PLA", "unified_filaments": "1"})
            second = self.client.get(self.url, {
                "engine": "orcaslicer", "version": "2.5.0",
                "kind": "filament", "brand": "Creality",
                "q": "PLA", "unified_filaments": "1", "page": 2})
        self.assertEqual(first.status_code, 200, first.content)
        self.assertEqual(second.status_code, 200, second.content)
        self.assertEqual(first.json()["total_pages"], 2)
        self.assertEqual(first.json()["profiles"][0]["vendor"], "OrcaFilamentLibrary")
        self.assertEqual(second.json()["profiles"][0]["vendor"], "Creality")
        self.assertEqual(search.call_count, 2)
        self.assertEqual(search.call_args.kwargs["offset"], 40)

    def test_search_pages_preserve_all_filters_and_reject_invalid_page(self):
        self.client.force_login(self.user)
        matches = [{"name": f"Preset {i}", "sub_path": f"filament/preset-{i}.json"}
                   for i in range(95)]

        def fake_search(query, kind, vendor, *, printer_model=None, offset=0):
            self.assertEqual((query, kind, vendor), ("PLA", "filament", "Creality"))
            self.assertEqual(printer_model, None)
            return {
                "engine": "crealityprint", "vendor": vendor,
                "profiles": matches[offset:offset + 40], "total_matches": len(matches),
            }

        with patch("core.slicer_api.search_creality_profiles", side_effect=fake_search) as search:
            for page, expected, length in ((1, "Preset 0", 40),
                                           (2, "Preset 40", 40),
                                           (3, "Preset 80", 15)):
                response = self.client.get(self.url, {
                    "engine": "crealityprint", "version": "7.3.1",
                    "vendor": "Creality", "kind": "filament", "q": "PLA", "page": page,
                })
                self.assertEqual(response.status_code, 200, response.content)
                payload = response.json()
                self.assertEqual(payload["page"], page)
                self.assertEqual(payload["page_size"], 40)
                self.assertEqual(payload["total_pages"], 3)
                self.assertEqual(payload["total_matches"], 95)
                self.assertEqual(len(payload["profiles"]), length)
                self.assertEqual(payload["profiles"][0]["name"], expected)
            self.assertEqual(search.call_count, 3)

        for invalid in ("0", "-1", "1.5", "abcd", "10001", "999999999"):
            response = self.client.get(self.url, {
                "engine": "crealityprint", "version": "7.3.1", "page": invalid,
            })
            self.assertEqual(response.status_code, 400, invalid)

    def test_second_page_reaches_each_engine_without_changing_profile_kind(self):
        self.client.force_login(self.user)
        engines = (
            ("orcaslicer", "2.5.0", "Creality", "search_official_profiles"),
            ("crealityprint", "7.3.1", "Creality", "search_creality_profiles"),
            ("bambustudio", "02.09.01.70", "BBL", "search_bambu_native_profiles"),
            ("prusaslicer", "2.9.7", "PrusaResearch", "search_prusa_profiles"),
            ("snapmakerorca", "2.4.1", "Snapmaker", "search_snapmaker_profiles"),
        )
        for engine, version, vendor, searcher in engines:
            with self.subTest(engine=engine):
                with patch("core.slicer_api." + searcher, return_value={
                    "engine": engine, "vendor": vendor, "kind": "process",
                    "profiles": [{"name": "Second page", "sub_path": "preset.json"}],
                    "total_matches": 41,
                }) as mocked:
                    response = self.client.get(self.url, {
                        "engine": engine, "version": version, "vendor": vendor,
                        "kind": "process", "page": "2",
                    })
                self.assertEqual(response.status_code, 200, response.content)
                self.assertEqual(response.json()["page"], 2)
                self.assertEqual(response.json()["total_pages"], 2)
                self.assertEqual(mocked.call_args.kwargs["offset"], 40)

    def test_prusa_imports_flat_native_ini_only_as_owner_candidate(self):
        self.client.force_login(self.user)
        selection = {
            "engine": "prusaslicer", "engine_version": "2.9.7",
            "vendor": "PrusaResearch", "kind": "printer",
            "name": "Original Prusa MK4S", "sub_path": "PrusaResearch.ini",
        }
        native = (b"bed_shape = 0x0,250x0,250x210,0x210\n"
                  b"nozzle_diameter = 0.4\nprinter_technology = FFF\n")
        with patch("core.slicer_api.fetch_prusa_profile", return_value=native) as fetch:
            response = self.post(selection)
        self.assertEqual(response.status_code, 201, response.content)
        fetch.assert_called_once_with(
            "printer", "Original Prusa MK4S", "PrusaResearch.ini",
            "PrusaResearch")
        self.assertFalse(response.json()["execution_available"])
        profile = SlicerProfile.objects.get(pk=response.json()["profile"]["id"])
        self.assertEqual(profile.engine, "prusaslicer")
        self.assertEqual(profile.engine_version, "2.9.7")
        self.assertEqual(profile.status, "candidate")
        self.assertEqual(profile.file_asset.owner, self.user)
        self.assertIn("PrusaSlicer@version_2.9.7", profile.provenance)
        with profile.file_asset.file.open("rb") as stream:
            self.assertEqual(stream.read(), native)
        self.addCleanup(lambda file=profile.file_asset.file: file.delete(save=False))
        with patch("core.slicer_api.fetch_prusa_profile", return_value=native):
            duplicate = self.post(selection)
        self.assertEqual(duplicate.status_code, 200, duplicate.content)
        self.assertEqual(duplicate.json()["imported_profiles"], [])

    def test_prusa_process_import_allows_only_empty_post_processing(self):
        self.client.force_login(self.user)
        selection = {
            "engine": "prusaslicer", "engine_version": "2.9.7",
            "vendor": "PrusaResearch", "kind": "process",
            "name": "0.20mm NORMAL", "sub_path": "PrusaResearch.ini",
        }
        flat = b"layer_height = 0.2\nfill_density = 15%\npost_process = \n"
        with patch("core.slicer_api.fetch_prusa_profile", return_value=flat):
            allowed = self.post(selection)
        self.assertEqual(allowed.status_code, 201, allowed.content)
        p = SlicerProfile.objects.get(pk=allowed.json()["profile"]["id"])
        self.assertEqual(p.status, "candidate")
        self.addCleanup(lambda file=p.file_asset.file: file.delete(save=False))
        evil = {**selection, "name": "Unsafe 0.20mm"}
        with patch("core.slicer_api.fetch_prusa_profile",
                   return_value=flat.replace(b"post_process = ",
                                             b"post_process = FORBIDDEN_EXECUTION")):
            rejected = self.post(evil)
        self.assertEqual(rejected.status_code, 400, rejected.content)
        self.assertFalse(SlicerProfile.objects.filter(name="Unsafe 0.20mm").exists())

    def test_any_pinned_orca_vendor_is_available_without_download(self):
        self.client.force_login(self.user)
        with patch("core.slicer_api.search_official_profiles") as search:
            response = self.client.get(self.url, {"catalogues": "1", "engine": "orcaslicer"})
        self.assertEqual(response.status_code, 200)
        vendors = {item["id"] for item in response.json()["vendors"]}
        self.assertTrue({"Creality", "Prusa", "Voron", "Anycubic", "Custom"} <= vendors)
        search.assert_not_called()

    def test_all_supported_official_catalogues_report_read_only_import_capabilities(self):
        self.client.force_login(self.user)
        creality = self.client.get(self.url, {"catalogues": "1", "engine": "crealityprint"})
        self.assertEqual(creality.status_code, 200)
        self.assertTrue(creality.json()["official_search_available"])
        self.assertEqual(creality.json()["native_profile_format"], "creality-json")
        self.assertTrue({"Prusa", "Voron", "Anycubic", "Custom", "Creality"} <=
                        {vendor["id"] for vendor in creality.json()["vendors"]})
        for engine, fmt, vendor in (
            ("prusaslicer", "prusa-ini", "PrusaResearch"),
            ("bambustudio", "bambu-json", "BBL"),
            ("snapmakerorca", "snapmaker-orca-json", "Snapmaker"),
        ):
            with self.subTest(engine=engine):
                result = self.client.get(self.url, {"catalogues": "1", "engine": engine})
                self.assertEqual(result.status_code, 200)
                self.assertIn(vendor, {item["id"] for item in result.json()["vendors"]})
                self.assertTrue(result.json()["official_search_available"])
                self.assertTrue(result.json()["manual_import_available"])
                self.assertFalse(result.json()["verified_for_execution"])
                self.assertEqual(result.json()["native_profile_format"], fmt)

    def test_selected_manufacturer_is_forwarded_to_backend_search(self):
        self.client.force_login(self.user)
        with patch("core.slicer_api.search_official_profiles", return_value={
            "engine": "orcaslicer", "vendor": "Prusa", "profiles": [],
        }) as search:
            response = self.client.get(self.url, {
                "engine": "orcaslicer", "vendor": "Prusa",
                "kind": "printer", "q": "MK4",
            })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(search.call_args.args, ("MK4", "printer", "Prusa"))

    def test_printer_filter_resolves_own_model_and_rejects_foreign_printers(self):
        self.client.force_login(self.user)
        own = Printer.objects.create(owner=self.user, name="K1", model="Creality K1")
        foreign = Printer.objects.create(owner=self.other, name="K2", model="Creality K2")
        with patch("core.slicer_api.search_official_profiles", return_value={
            "engine": "orcaslicer", "profiles": [],
        }) as search:
            filtered = self.client.get(self.url, {
                "engine": "orcaslicer", "vendor": "Creality",
                "kind": "process", "q": "0.20mm", "printer_id": str(own.pk),
            })
            self.assertEqual(filtered.status_code, 200, filtered.content)
            self.assertEqual(filtered.json()["printer_model_filter"], "Creality K1")
            search.assert_called_once_with(
                "0.20mm", "process", "Creality", printer_model="Creality K1"
            )
            search.reset_mock()
            denied = self.client.get(self.url, {
                "kind": "process", "q": "0.20mm", "printer_id": str(foreign.pk),
            })
            self.assertEqual(denied.status_code, 404)
            search.assert_not_called()

    def test_official_model_dropdown_and_validated_model_override(self):
        self.client.force_login(self.user)
        model_list = ["Creality K1", "Creality K1 Max", "Creality K2"]
        with patch("core.slicer_api.orca_catalogue_models", return_value=model_list) as catalogue:
            result = self.client.get(self.url, {
                "engine": "orcaslicer", "vendor": "Creality", "models": "1",
            })
            self.assertEqual(result.status_code, 200, result.content)
            self.assertEqual(result.json()["models"], model_list)
            catalogue.assert_called_with("Creality")
            with patch("core.slicer_api.search_official_profiles", return_value={
                "engine": "orcaslicer", "profiles": [],
            }) as search:
                filtered = self.client.get(self.url, {
                    "engine": "orcaslicer", "vendor": "Creality",
                    "kind": "process", "q": "K1 standard", "model": "Creality K1",
                })
                self.assertEqual(filtered.status_code, 200, filtered.content)
                search.assert_called_once_with(
                    "K1 standard", "process", "Creality",
                    printer_model="Creality K1"
                )
                search.reset_mock()
                invalid = self.client.get(self.url, {
                    "engine": "orcaslicer", "vendor": "Creality",
                    "kind": "process", "q": "K1", "model": "Invented model",
                })
                self.assertEqual(invalid.status_code, 400)
                search.assert_not_called()

    def test_official_import_is_candidate_only_and_owned(self):
        self.client.force_login(self.user)
        with patch("core.slicer_api.fetch_official_profile", return_value=self.native):
            result = self.post()
        self.assertEqual(result.status_code, 201, result.content)
        profile = SlicerProfile.objects.get(pk=result.json()["profile"]["id"])
        self.assertEqual(profile.owner, self.user)
        self.assertEqual(profile.engine, "orcaslicer")
        self.assertEqual(profile.engine_version, "2.4.2")
        self.assertEqual(profile.status, "candidate")
        self.assertEqual(profile.verification_evidence, {})
        self.assertEqual(profile.file_asset.category, "source")
        self.assertEqual(profile.file_asset.owner, self.user)
        self.assertIn(b"fdm_creality_common", profile.file_asset.file.read())
        self.assertFalse(result.json()["execution_available"])
        self.addCleanup(lambda asset=profile.file_asset: asset.file.delete(save=False))
        with patch("core.slicer_api.fetch_official_profile", return_value=self.native):
            duplicate = self.post()
        self.assertEqual(duplicate.status_code, 200)
        self.assertEqual(duplicate.json()["profile"]["id"], str(profile.pk))
        self.assertEqual(duplicate.json()["imported_profiles"], [])

    def test_import_capable_owner_can_remove_unused_native_profile(self):
        """Profile management permission must permit removing own unused presets."""
        self.client.force_login(self.user)
        with patch("core.slicer_api.fetch_official_profile", return_value=self.native):
            response = self.post()
        self.assertEqual(response.status_code, 201, response.content)
        profile = SlicerProfile.objects.get(pk=response.json()["profile"]["id"])
        asset = profile.file_asset
        self.addCleanup(lambda file=asset.file: file.delete(save=False))
        self.assertFalse(self.user.has_perm("core.delete_slicerprofile"))
        url = "/api/printing/slicer/profiles/" + str(profile.pk) + "/"
        removed = self.client.delete(url)
        self.assertEqual(removed.status_code, 200, removed.content)
        self.assertTrue(removed.json()["removed"])
        self.assertEqual(removed.json()["profile_id"], str(profile.pk))
        self.assertTrue(removed.json()["source_file_preserved"])
        self.assertFalse(SlicerProfile.objects.filter(pk=profile.pk).exists())
        self.assertTrue(FileAsset.objects.filter(pk=asset.pk).exists())

    def test_completed_slice_does_not_prevent_native_profile_removal(self):
        """Completed G-code history keeps its name snapshot, not live preset FK."""
        from core.models import SliceJob
        self.client.force_login(self.user)
        with patch("core.slicer_api.fetch_official_profile", return_value=self.native):
            response = self.post()
        self.assertEqual(response.status_code, 201, response.content)
        profile = SlicerProfile.objects.get(pk=response.json()["profile"]["id"])
        self.addCleanup(lambda file=profile.file_asset.file: file.delete(save=False))
        printer = Printer.objects.create(owner=self.user, name="K2", model="Creality K2")
        mesh = FileAsset.objects.create(owner=self.user, name="box.stl",
                                        category="mesh", metadata={"extension": ".stl"})
        job = SliceJob.objects.create(
            owner=self.user, input_asset=mesh, printer=printer,
            engine="orcaslicer", engine_version="2.4.2",
            printer_preset=profile.name, filament_preset="PLA",
            process_preset="0.20mm", nozzle_mm="0.4",
            printer_profile=profile, status="completed")
        url = "/api/printing/slicer/profiles/" + str(profile.pk) + "/"
        removed = self.client.delete(url)
        self.assertEqual(removed.status_code, 200, removed.content)
        self.assertTrue(removed.json()["completed_history_preserved"])
        self.assertFalse(SlicerProfile.objects.filter(pk=profile.pk).exists())
        job.refresh_from_db()
        self.assertEqual(job.status, "completed")
        self.assertEqual(job.printer_preset, profile.name)
        self.assertIsNone(job.printer_profile_id)

    def test_purged_completed_slice_does_not_lock_profiles(self):
        """Cleanup of private output must not reintroduce an old profile lock."""
        from core.models import SliceJob
        self.client.force_login(self.user)
        with patch("core.slicer_api.fetch_official_profile", return_value=self.native):
            response = self.post()
        self.assertEqual(response.status_code, 201, response.content)
        profile = SlicerProfile.objects.get(pk=response.json()["profile"]["id"])
        self.addCleanup(lambda file=profile.file_asset.file: file.delete(save=False))
        printer = Printer.objects.create(owner=self.user, name="K2", model="Creality K2")
        mesh = FileAsset.objects.create(owner=self.user, name="box.stl",
            category="mesh", metadata={"extension": ".stl"})
        job = SliceJob.objects.create(
            owner=self.user, input_asset=mesh, printer=printer,
            engine="orcaslicer", engine_version="2.4.2",
            printer_preset=profile.name, filament_preset="PLA",
            process_preset="0.20mm", nozzle_mm="0.4", printer_profile=profile,
            status="stale",
            message="Private unsaved G-code removed; slice history retained.")
        removed = self.client.delete(
            "/api/printing/slicer/profiles/" + str(profile.pk) + "/")
        self.assertEqual(removed.status_code, 200, removed.content)
        job.refresh_from_db()
        self.assertEqual(job.status, "stale")
        self.assertEqual(job.printer_preset, profile.name)
        self.assertIsNone(job.printer_profile_id)

    def test_unsliced_job_still_protects_native_profile(self):
        from core.models import SliceJob
        self.client.force_login(self.user)
        with patch("core.slicer_api.fetch_official_profile", return_value=self.native):
            response = self.post()
        self.assertEqual(response.status_code, 201, response.content)
        profile = SlicerProfile.objects.get(pk=response.json()["profile"]["id"])
        self.addCleanup(lambda file=profile.file_asset.file: file.delete(save=False))
        printer = Printer.objects.create(owner=self.user, name="K2", model="Creality K2")
        mesh = FileAsset.objects.create(owner=self.user, name="box.stl",
                                        category="mesh", metadata={"extension": ".stl"})
        SliceJob.objects.create(
            owner=self.user, input_asset=mesh, printer=printer,
            engine="orcaslicer", engine_version="2.4.2",
            printer_preset=profile.name, filament_preset="PLA",
            process_preset="0.20mm", nozzle_mm="0.4",
            printer_profile=profile, status="draft")
        url = "/api/printing/slicer/profiles/" + str(profile.pk) + "/"
        denied = self.client.delete(url)
        self.assertEqual(denied.status_code, 409, denied.content)
        self.assertTrue(SlicerProfile.objects.filter(pk=profile.pk).exists())

    def test_native_profile_delete_does_not_allow_another_owner(self):
        self.client.force_login(self.user)
        with patch("core.slicer_api.fetch_official_profile", return_value=self.native):
            response = self.post()
        self.assertEqual(response.status_code, 201, response.content)
        profile = SlicerProfile.objects.get(pk=response.json()["profile"]["id"])
        self.addCleanup(lambda file=profile.file_asset.file: file.delete(save=False))
        url = "/api/printing/slicer/profiles/" + str(profile.pk) + "/"
        self.other.user_permissions.add(Permission.objects.get(codename="add_fileasset"))
        self.client.force_login(self.other)
        denied = self.client.delete(url)
        self.assertEqual(denied.status_code, 404, denied.content)
        self.assertTrue(SlicerProfile.objects.filter(pk=profile.pk).exists())

    def test_native_profile_delete_rejects_without_permissions(self):
        self.client.force_login(self.user)
        with patch("core.slicer_api.fetch_official_profile", return_value=self.native):
            response = self.post()
        self.assertEqual(response.status_code, 201, response.content)
        profile = SlicerProfile.objects.get(pk=response.json()["profile"]["id"])
        self.addCleanup(lambda file=profile.file_asset.file: file.delete(save=False))
        url = "/api/printing/slicer/profiles/" + str(profile.pk) + "/"
        self.other.user_permissions.clear()
        self.client.force_login(self.other)
        denied = self.client.delete(url)
        self.assertEqual(denied.status_code, 403, denied.content)
        self.assertTrue(SlicerProfile.objects.filter(pk=profile.pk).exists())

    def test_cross_manufacturer_crealityprint_import_stays_native_and_unverified(self):
        self.client.force_login(self.user)
        raw = json.dumps({
            "type": "machine", "name": "Prusa MK4 0.4 nozzle",
            "nozzle_diameter": ["0.4"],
            "printable_area": ["0x0", "250x0", "250x210", "0x210"],
        }).encode()
        selection = {
            "engine": "crealityprint", "kind": "printer", "vendor": "Prusa",
            "name": "Prusa MK4 0.4 nozzle",
            "sub_path": "machine/Prusa MK4 0.4 nozzle.json",
        }
        with patch("core.slicer_api.official_profile_chain", return_value=[
            ("Prusa MK4 0.4 nozzle", selection["sub_path"], raw)
        ]) as chain:
            response = self.post(selection)
        self.assertEqual(response.status_code, 201, response.content)
        chain.assert_called_once_with(
            "crealityprint", "printer", selection["name"], selection["sub_path"], "Prusa", version="7.3.1"
        )
        profile = SlicerProfile.objects.get(pk=response.json()["profile"]["id"])
        self.assertEqual(profile.engine, "crealityprint")
        self.assertEqual(profile.engine_version, "7.3.1")
        self.assertEqual(profile.status, "candidate")
        self.assertIn("CrealityOfficial/CrealityPrint@v7.3.1/Prusa/", profile.provenance)
        self.assertFalse(response.json()["execution_available"])
        self.addCleanup(lambda asset=profile.file_asset: asset.file.delete(save=False))

    def test_creality_official_import_rejects_invalid_profile_version(self):
        self.client.force_login(self.user)
        selection = {
            "engine": "crealityprint", "kind": "printer", "vendor": "Creality",
            "name": "Creality K2 0.4 nozzle",
            "sub_path": "machine/Creality K2 0.4 nozzle.json",
            "engine_version": "../7.3.0",
        }
        # Reject before network access, database mutations, or file imports.
        with patch("core.slicer_api.official_profile_chain") as chain:
            response = self.post(selection)
        self.assertEqual(response.status_code, 400, response.content)
        chain.assert_not_called()
        self.assertIn("No approved official", str(response.content))

    def test_snapmaker_243_import_retains_separate_exact_profile_provenance(self):
        from core.slicer_snapmaker_official_profiles import BUNDLED_243_PROFILE_REF
        from core.slicer_native_resolution import resolved_native_profile

        self.client.force_login(self.user)
        parent = "fdm_filament_u1_test"
        child = "Snapmaker PLA Basic @U1 0.4 nozzle"
        path = "filament/" + child + ".json"
        chain = [
            (parent, "filament/" + parent + ".json", json.dumps({
                "name": parent, "type": "filament", "nozzle_temperature": ["220"],
            }).encode()),
            (child, path, json.dumps({
                "name": child, "type": "filament", "inherits": parent, "filament_type": ["PLA"],
            }).encode()),
        ]
        selection = {"engine": "snapmakerorca", "engine_version": "2.4.3",
                     "kind": "filament", "vendor": "Snapmaker", "name": child, "sub_path": path}
        with patch("core.slicer_api.official_profile_chain", return_value=chain) as fetch:
            result = self.post(selection)
        self.assertEqual(result.status_code, 201, result.content)
        fetch.assert_called_once_with("snapmakerorca", "filament", child, path, "Snapmaker", version="2.4.3")
        rows = list(SlicerProfile.objects.filter(owner=self.user, engine="snapmakerorca", engine_version="2.4.3"))
        self.assertEqual(len(rows), 2)
        scope = "Snapmaker/snapmaker-profiles@" + BUNDLED_243_PROFILE_REF + "/Snapmaker"
        for profile in rows:
            self.addCleanup(lambda asset=profile.file_asset: asset.file.delete(save=False))
            self.assertEqual(profile.source_scope, scope)
            self.assertTrue(profile.provenance.startswith(scope + "/filament/"))
            self.assertEqual(profile.status, "candidate")
        selected = SlicerProfile.objects.get(pk=result.json()["profile"]["id"])
        self.assertEqual(json.loads(resolved_native_profile(selected))["nozzle_temperature"], ["220"])

    def test_all_catalogues_require_exact_selected_engine_release(self):
        self.client.force_login(self.user)
        supported = {
            "orcaslicer": ("2.4.2", "v2.4.2"),
            "crealityprint": ("7.3.1", "v7.3.1"),
            "bambustudio": ("02.09.01.70", "v02.09.01.70"),
            "prusaslicer": ("2.9.7", "version_2.9.7"),
            "snapmakerorca": ("2.4.1", "v2.4.1"),
        }
        for engine, (version, ref) in supported.items():
            with self.subTest(engine=engine):
                response = self.client.get(self.url, {
                    "engine": engine, "version": version, "catalogues": "1"})
                self.assertEqual(response.status_code, 200, response.content)
                self.assertEqual(response.json()["selected_version"], version)
                self.assertEqual(response.json()["ref"], ref)
                self.assertIn(version, response.json()["versions"])
        for engine, bad in (
                ("orcaslicer", "2.5.2"), ("crealityprint", "../7.3.0"),
                ("bambustudio", "2.9.6"), ("prusaslicer", "../2.4.2"),
                ("snapmakerorca", "../2.5.0"), ("crealityprint", "")):
            with self.subTest(engine=engine, bad=bad):
                # Fail before catalogue/network lookup and before DB writes.
                response = self.client.get(self.url, {
                    "engine": engine, "version": bad, "catalogues": "1"})
                self.assertEqual(response.status_code, 400, response.content)
                error=str(response.content)
                if engine=="prusaslicer":
                    self.assertIn("Invalid Prusa release version", error)
                else:
                    self.assertIn("No approved official", error)
                with patch("core.slicer_api.official_profile_chain") as chain:
                    response = self.post({
                        "engine": engine, "engine_version": bad,
                        "kind": "printer", "vendor": "Creality",
                        "name": "Model", "sub_path": "machine/Model.json",
                    })
                self.assertEqual(response.status_code, 400, response.content)
                chain.assert_not_called()

    def test_orca_unavailable_future_catalogue_rejects_search_and_import(self):
        self.client.force_login(self.user)
        # Future version-shaped values now require exact upstream discovery,
        # not a static allowlist. Do not depend on a live GitHub 404 in CI.
        from core.slicer_official_release_resolver import _discover_orca_release
        _discover_orca_release.cache_clear()
        self.addCleanup(_discover_orca_release.cache_clear)
        with patch("core.slicer_official_release_resolver._get_json",
                   side_effect=OfficialProfileError("Official profile source is not currently available.")) as fetch, \
             patch("core.slicer_api.official_profile_chain") as chain:
            response = self.client.get(self.url, {
                "engine": "orcaslicer", "version": "7.3.1", "catalogues": "1"})
            self.assertEqual(response.status_code, 400, response.content)
            self.assertIn("not currently available", response.json()["error"])
            response = self.post(dict(self.payload, engine="orcaslicer", engine_version="7.3.1"))
            self.assertEqual(response.status_code, 400, response.content)
            self.assertIn("not currently available", response.json()["error"])
            chain.assert_not_called()
            self.assertEqual(fetch.call_count, 2)
            for call in fetch.call_args_list:
                self.assertEqual(call.args[0], "https://api.github.com/repos/OrcaSlicer/OrcaSlicer/releases/tags/v7.3.1")
        self.assertFalse(SlicerProfile.objects.exists())
        self.assertFalse(FileAsset.objects.exists())

    def test_orca_25_catalogue_search_and_manufacturer_brand_filter(self):
        self.client.force_login(self.user)
        result = self.client.get(self.url, {
            "engine": "orcaslicer", "version": "2.5.0", "catalogues": "1",
        })
        self.assertEqual(result.status_code, 200)
        self.assertIn("2.5.0", result.json()["versions"])
        self.assertIn("OrcaFilamentLibrary", {row["id"] for row in result.json()["vendors"]})
        with patch("core.slicer_api.official_filament_brands", return_value=["eSUN", "SUNLU"]):
            brands = self.client.get(self.url, {
                "engine": "orcaslicer", "version": "2.5.0",
                "vendor": "OrcaFilamentLibrary", "brands": "1",
            })
        self.assertEqual(brands.status_code, 200)
        self.assertEqual(brands.json()["brands"], ["eSUN", "SUNLU"])
        with patch("core.slicer_api.search_official_profiles", return_value={
            "engine": "orcaslicer", "engine_version": "2.5.0", "profiles": [],
        }) as search:
            found = self.client.get(self.url, {
                "engine": "orcaslicer", "version": "2.5.0",
                "kind": "filament", "vendor": "OrcaFilamentLibrary",
                "brand": "eSUN", "q": "PLA",
            })
        self.assertEqual(found.status_code, 200)
        search.assert_called_once_with(
            "PLA", "filament", "OrcaFilamentLibrary",
            printer_model=None, version="2.5.0", brand="eSUN",
            slot_discovery=False, material="", manufacturer="",
        )
        invalid = self.client.get(self.url, {
            "engine": "orcaslicer", "version": "2.6.0", "catalogues": "1",
        })
        self.assertEqual(invalid.status_code, 400)

    def test_orca_25_native_import_does_not_relabel_existing_24_profile(self):
        self.client.force_login(self.user)
        raw = b'{"name":"eSUN PLA+ @base","type":"filament"}'
        selection = {
            "engine":"orcaslicer", "engine_version":"2.5.0",
            "vendor":"OrcaFilamentLibrary", "kind":"filament",
            "name":"eSUN PLA+ @base", "sub_path":"filament/eSUN/eSUN PLA+ @base.json",
        }
        with patch("core.slicer_api.official_profile_chain",
                   return_value=[(selection["name"], selection["sub_path"], raw)]) as chain:
            response = self.post(selection)
        self.assertEqual(response.status_code, 201, response.content)
        chain.assert_called_once_with(
            "orcaslicer", "filament", selection["name"], selection["sub_path"],
            "OrcaFilamentLibrary", version="2.5.0",
        )
        profile = SlicerProfile.objects.get(pk=response.json()["profile"]["id"])
        self.assertEqual(profile.engine_version,"2.5.0")
        self.assertEqual(profile.status,"candidate")
        self.assertIn("@v2.5.0/OrcaFilamentLibrary/filament/eSUN/", profile.provenance)
        self.addCleanup(lambda asset=profile.file_asset: asset.file.delete(save=False))

    def test_vendor_scoped_common_parent_names_do_not_mix_abs_inheritance(self):
        """A CR-ABS chain must not silently use another vendor's fdm_filament_common."""
        from core.slicer_native_resolution import resolved_native_profile

        self.client.force_login(self.user)
        parent = "fdm_filament_common"
        import tempfile
        source_payloads = {
            "Creality": [
                (parent, "filament/fdm_filament_common.json", json.dumps({
                    "name": parent, "type": "filament", "temperature": ["260"],
                }).encode()),
                ("CR-ABS @K2", "filament/CR-ABS @K2.json", json.dumps({
                    "name": "CR-ABS @K2", "type": "filament",
                    "inherits": parent, "filament_type": ["ABS"],
                }).encode()),
            ],
            "OrcaFilamentLibrary": [
                (parent, "filament/fdm_filament_common.json", json.dumps({
                    "name": parent, "type": "filament", "temperature": ["230"],
                }).encode()),
                ("Generic ABS @System", "filament/Generic ABS @System.json", json.dumps({
                    "name": "Generic ABS @System", "type": "filament",
                    "inherits": parent, "filament_type": ["ABS"],
                }).encode()),
            ],
        }
        ids = {}
        for vendor, chain in source_payloads.items():
            leaf, subpath, _ = chain[-1]
            data = {"engine": "orcaslicer", "engine_version": "2.5.0",
                    "kind": "filament", "vendor": vendor,
                    "name": leaf, "sub_path": subpath}
            with patch("core.slicer_api.official_profile_chain", return_value=chain):
                response = self.post(data)
            self.assertEqual(response.status_code, 201, response.content)
            ids[vendor] = response.json()["profile"]["id"]
        parents = list(SlicerProfile.objects.filter(name=parent, engine_version="2.5.0"))
        self.assertEqual(len(parents), 2)
        self.assertNotEqual(parents[0].source_scope, parents[1].source_scope)
        for vendor, expected in (("Creality", "260"), ("OrcaFilamentLibrary", "230")):
            child = SlicerProfile.objects.get(pk=ids[vendor])
            resolved = json.loads(resolved_native_profile(child))
            self.assertEqual(resolved["temperature"], [expected])
            self.assertEqual(resolved["filament_type"], ["ABS"])
        # Importing again must use the same exact scope and be idempotent.
        vendor = "Creality"
        chain = source_payloads[vendor]
        with patch("core.slicer_api.official_profile_chain", return_value=chain):
            duplicate = self.post({"engine": "orcaslicer", "engine_version": "2.5.0",
                                   "kind": "filament", "vendor": vendor,
                                   "name": chain[-1][0], "sub_path": chain[-1][1]})
        self.assertEqual(duplicate.status_code, 200)
        self.assertEqual(duplicate.json()["profile"]["id"], ids[vendor])
        for profile in SlicerProfile.objects.filter(engine_version="2.5.0"):
            self.addCleanup(lambda asset=profile.file_asset: asset.file.delete(save=False))

    def test_k2_official_long_retraction_remains_visible_in_custom_editor(self):
        """The settings API must not hide valid upstream values by GUI limits."""
        self.client.force_login(self.user)
        selection = {
            "engine": "orcaslicer", "engine_version": "2.5.0",
            "kind": "printer", "vendor": "Creality",
            "name": "Creality K2 0.4 nozzle",
            "sub_path": "machine/Creality K2 0.4 nozzle.json",
        }
        original = json.dumps({
            "name": selection["name"], "type": "machine",
            "nozzle_diameter": ["0.4"],
            "long_retractions_when_cut": "1",
            "retraction_distances_when_cut": "30",
        }).encode()
        with patch("core.slicer_api.official_profile_chain",
                   return_value=[(selection["name"], selection["sub_path"], original)]):
            imported = self.post(selection)
        self.assertEqual(imported.status_code, 201, imported.content)
        profile_id = imported.json()["profile"]["id"]
        profile = SlicerProfile.objects.get(pk=profile_id)
        self.addCleanup(lambda asset=profile.file_asset: asset.file.delete(save=False))
        response = self.client.get(
            f"/api/printing/slicer/profiles/{profile_id}/customise/"
        )
        self.assertEqual(response.status_code, 200, response.content)
        setting = response.json()["settings"]["retraction_distances_when_cut"]
        self.assertEqual(setting["current"], 30)
        self.assertFalse(setting["outside_editor_bounds"])
        self.assertEqual(setting["max"], 100)
        self.assertIn("nozzle_diameter", response.json()["settings"])

    def test_unprivileged_user_cannot_import(self):
        self.client.force_login(self.other)
        with patch("core.slicer_api.fetch_official_profile") as external:
            result = self.post()
        self.assertEqual(result.status_code, 403)
        external.assert_not_called()
        self.assertFalse(SlicerProfile.objects.exists())

    def test_arbitrary_selection_fields_are_rejected_before_fetch(self):
        self.client.force_login(self.user)
        with patch("core.slicer_api.fetch_official_profile") as external:
            result = self.post({**self.payload, "url": "http://localhost/admin"})
        self.assertEqual(result.status_code, 400)
        external.assert_not_called()
    def test_creality_732_catalogue_search_and_import_keep_exact_identity(self):
        self.client.force_login(self.user)
        args = {"engine": "crealityprint", "version": "7.3.2", "vendor": "Creality"}
        catalogue = self.client.get(self.url, {**args, "catalogues": "1"})
        self.assertEqual(catalogue.status_code, 200, catalogue.content)
        self.assertEqual(catalogue.json()["selected_version"], "7.3.2")
        with patch("core.slicer_api.creality_catalogue_models", return_value=["Creality K2"]) as models:
            result = self.client.get(self.url, {**args, "models": "1"})
            self.assertEqual(result.status_code, 200, result.content)
            models.assert_called_once_with("Creality", "7.3.2")
        with patch("core.slicer_api.search_creality_profiles", return_value={"profiles": []}) as search:
            result = self.client.get(self.url, {**args, "q": "K2"})
            self.assertEqual(result.status_code, 200, result.content)
            search.assert_called_once_with("K2", "printer", "Creality", printer_model=None, version="7.3.2")
        selection = {**self.payload, "engine": "crealityprint", "engine_version": "7.3.2"}
        with patch("core.slicer_api.official_profile_chain", return_value=[
            (selection["name"], selection["sub_path"], self.native)
        ]) as chain:
            result = self.post(selection)
        self.assertEqual(result.status_code, 201, result.content)
        self.assertEqual(chain.call_args.kwargs["version"], "7.3.2")
        profile = SlicerProfile.objects.get(pk=result.json()["profile"]["id"])
        self.assertEqual(profile.engine_version, "7.3.2")
        self.assertIn("@6262848e302b8c0d593f2b341cd01310aa2f58a1/", profile.provenance)
        self.addCleanup(lambda asset=profile.file_asset: asset.file.delete(save=False))
