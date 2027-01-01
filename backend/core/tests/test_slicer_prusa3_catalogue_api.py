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
            "printer":self.printer, "processes":[{"name":"0.20mm STRUCTURAL",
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
