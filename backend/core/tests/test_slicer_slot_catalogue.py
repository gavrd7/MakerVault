import json
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from django.test import RequestFactory, SimpleTestCase

from core.slicer_api import official_profiles
from core.slicer_native_filament_catalogues import rank_native_slot_filaments


class SlotCatalogueTests(SimpleTestCase):
    def test_native_results_rank_product_and_keep_generic_or_same_machine_only(self):
        rows = [
            {"name": name, "vendor": "Creality", "sub_path": f"filament/{name}.json"}
            for name in ["Generic ABS @System", "CR-ABS @Creality K2 0.4 nozzle",
                         "CR-ABS @Creality K2 Plus 0.4 nozzle", "Generic PLA @K2",
                         "fdm_filament_abs", "Generic ABS @K1"]
        ]
        self.assertEqual([r["name"] for r in rank_native_slot_filaments(
            rows, printer_model="Creality K2 Combo", product="CR-ABS",
            material="ABS", manufacturer="Creality")],
            ["CR-ABS @Creality K2 0.4 nozzle", "Generic ABS @System"])

    def test_bambu_slot_uses_upstream_machine_code_not_marketing_label(self):
        names = ["Bambu ABS @BBL X1C", "Bambu ABS @BBL X1E", "Generic ABS"]
        result = rank_native_slot_filaments(
            [{"name": name, "vendor": "BBL", "sub_path": name + ".json"} for name in names],
            engine="bambustudio", printer_model="Bambu Lab X1 Carbon",
            product="Bambu ABS", material="ABS", manufacturer="Bambu")
        self.assertEqual([row["name"] for row in result], [names[0], names[2]])

    def request(self, engine, version, printer_id=None, **extra):
        request = RequestFactory().get("/api/printing/slicer/official-profiles/", {
            "engine": engine, "version": version, "kind": "filament",
            "slot_discovery": "1", "q": "CR-ABS", "material": "ABS",
            "manufacturer": "Creality", "printer_id": printer_id or uuid4(), **extra,
        })
        request.user = SimpleNamespace(is_authenticated=True)
        return request

    @patch("core.slicer_api.Printer.objects.filter")
    @patch("core.slicer_api.search_native_filaments")
    def test_repo_catalogue_route_uses_owned_printer_and_exact_engine_release(self, search, printer):
        search.return_value = {"profiles": [], "total_matches": 0}
        printer.return_value.first.return_value = SimpleNamespace(model="Creality K2")
        cases = [("crealityprint", "7.3.1"), ("bambustudio", "02.09.01.70"),
                 ("prusaslicer", "2.9.7"), ("snapmakerorca", "2.4.1"),
                 ("elegooslicer", "1.5.3.5")]
        for engine, version in cases:
            with self.subTest(engine=engine):
                request = self.request(engine, version)
                response = official_profiles(request)
                self.assertEqual(response.status_code, 200, response.content)
                self.assertIs(printer.call_args.kwargs["owner"], request.user)
                search.assert_called_with(engine, "CR-ABS", version=version,
                                          printer_model="Creality K2", offset=0,
                                          slot_material="ABS", slot_manufacturer="Creality")
        search.reset_mock()
        response = official_profiles(self.request("crealityprint", "7.3.1", printer_id="invalid"))
        self.assertEqual(response.status_code, 400)
        search.assert_not_called()

    @patch("core.slicer_anycubic_catalogue_api.Printer.objects.filter")
    @patch("core.slicer_anycubic_catalogue_api.installed_anycubic_vendors",
           return_value=["Anycubic", "Creality", "Unrelated"])
    @patch("core.slicer_anycubic_catalogue_api.search_installed_anycubic")
    def test_installed_anycubic_slot_returns_source_vendor_and_checks_owner(self, search, vendors, printer):
        printer.return_value.first.return_value = SimpleNamespace(
            model="Creality K2", manufacturer="Creality")
        search.side_effect = lambda version, kind, query, vendor: {
            "profiles": [{"name": "CR-ABS @K2", "sub_path": "filament/cr-abs.json"}] if vendor == "Creality" else []}
        request = self.request("anycubicslicernext", "2.0.0.7")
        response = official_profiles(request)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIs(printer.call_args.kwargs["owner"], request.user)
        self.assertEqual(json.loads(response.content)["profiles"], [
            {"name": "CR-ABS @K2", "sub_path": "filament/cr-abs.json", "vendor": "Creality"}])
        self.assertNotIn("Unrelated", [call.kwargs["vendor"] for call in search.call_args_list])
        search.reset_mock()
        printer.return_value.first.return_value = None
        self.assertEqual(official_profiles(request).status_code, 404)
        search.assert_not_called()
