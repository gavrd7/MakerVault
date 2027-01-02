import json
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase

from core.models import SlicerProfile
from core.slicer_prusa3_stock import VERSION, descriptor, reference_token


class Prusa3StockCatalogueApiTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="prusa3-stock-owner", password="test")
        self.user.user_permissions.add(Permission.objects.get(codename="add_fileasset"))
        self.other = get_user_model().objects.create_user(username="prusa3-stock-other", password="test")
        self.client.force_login(self.user)
        self.printer = "Prusa MK4S MMU3 0.4"
        self.catalogue = {"version":VERSION,"printers":[self.printer],
            "printer":self.printer, "bed_size_mm":[250,210,220], "processes":[{"name":"0.20mm STRUCTURAL",
            "tools":["no tool"],"materials":["PLA"]}]}
        self.url = "/api/printing/slicer/official-profiles/"

    @patch("core.slicer_prusa3_catalogue_api.read_prusa3_stock_profiles")
    def test_browse_import_and_validate_exact_reference(self, query):
        query.return_value = self.catalogue
        response = self.client.get(self.url, {"engine":"prusaslicer","version":VERSION,
            "kind":"process","model":self.printer})
        self.assertEqual(response.status_code,200,response.content)
        row = response.json()["profiles"][0]
        selection = {"engine":"prusaslicer","engine_version":VERSION,"kind":"process",**row}
        response = self.client.post(self.url,json.dumps(selection),content_type="application/json")
        self.assertEqual(response.status_code,201,response.content)
        profile = SlicerProfile.objects.get(owner=self.user, engine_version=VERSION)
        self.assertEqual(profile.status,"candidate")
        self.assertEqual(self.client.post(self.url,json.dumps(selection),content_type="application/json").status_code,200)
        forged = {**selection,"name":"unknown","sub_path":reference_token(descriptor("process","unknown",self.printer,"no tool"))}
        self.assertEqual(self.client.post(self.url,json.dumps(forged),content_type="application/json").status_code,400)
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(self.url,json.dumps(selection),content_type="application/json").status_code,403)
        self.assertEqual(SlicerProfile.objects.filter(engine_version=VERSION).count(),1)

    @patch("core.slicer_prusa3_catalogue_api.read_prusa3_stock_profiles")
    def test_owned_stock_printer_bed_geometry(self, query):
        query.return_value = self.catalogue
        row = self.client.get(self.url, {"engine":"prusaslicer","version":VERSION,
            "kind":"printer"}).json()["profiles"][0]
        selection = {"engine":"prusaslicer","engine_version":VERSION,"kind":"printer",**row}
        response = self.client.post(self.url,json.dumps(selection),content_type="application/json")
        self.assertEqual(response.status_code,201,response.content)
        profile = SlicerProfile.objects.get(owner=self.user, engine_version=VERSION)
        url=f"/api/printing/slicer/profiles/{profile.pk}/plate/"
        response=self.client.get(url)
        self.assertEqual(response.status_code,200,response.content)
        self.assertEqual(response.json()["plate"]["size_mm"],[250,210,220])
        self.assertEqual(response.json()["plate"]["fit_check"],"not_performed")
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code,404)
        self.client.force_login(self.user)
        profile.content_sha256="0"*64
        profile.save(update_fields=["content_sha256"])
        self.assertEqual(self.client.get(url).status_code,422)

    @patch("core.slicer_prusa3_catalogue_api.read_prusa3_stock_profiles")
    def test_process_settings_require_matching_owned_stock_trio(self, query):
        query.return_value={**self.catalogue,"process_values":{"layer_height":.2,"wall_loops":3,"sparse_infill_density":15}}
        ids={}
        for kind in ("printer","process","filament"):
            result=self.client.get(self.url,{"engine":"prusaslicer","version":VERSION,
                "kind":kind, **({"model":self.printer} if kind!="printer" else {})})
            self.assertEqual(result.status_code,200,result.content)
            row=result.json()["profiles"][0]
            response=self.client.post(self.url,json.dumps({"engine":"prusaslicer",
                "engine_version":VERSION,"kind":kind,**row}),content_type="application/json")
            self.assertEqual(response.status_code,201,response.content)
            ids[kind]=response.json()["profile"]["id"]
        url=f"/api/printing/slicer/profiles/{ids['process']}/settings/"
        self.assertEqual(self.client.get(url).status_code,422)
        result=self.client.get(url,{"printer_profile_id":ids["printer"],"filament_profile_id":ids["filament"]})
        self.assertEqual(result.status_code,200,result.content)
        self.assertEqual(set(result.json()["fields"]),{"layer_height","wall_loops","sparse_infill_density"})
        self.assertEqual(result.json()["fields"]["wall_loops"]["current"],3)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url,{"printer_profile_id":ids["printer"],
            "filament_profile_id":ids["filament"]}).status_code,404)
