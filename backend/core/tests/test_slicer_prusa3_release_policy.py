import os
import uuid
from unittest import TestCase
from unittest.mock import patch

from core.slicer_prusa3_release_policy import (ARCHIVE_SHA256,ARCHIVE_SIZE,BINARY_SHA256,SOURCE,
    VERSION,approved_prusa3_release,prusa3_runtime_admitted)
from core import slicer_prusa3_release_policy as app_policy
from slicer_worker import prusa3_release_policy as installer_policy
from slicer_worker.prusa3_worker_contract import REVIEWED

PIN=("prusa3-review-fixture","prusa3-amd64.tar.gz")
ROW={"engine":"prusaslicer","version":VERSION,"source":SOURCE,"architecture":"linux/amd64",
     "bundle_url":f"https://github.com/gavrd7/MakerVault/releases/download/{PIN[0]}/{PIN[1]}",
     "bundle_sha256":ARCHIVE_SHA256,"binary_sha256":BINARY_SHA256,"asset_size":ARCHIVE_SIZE,
     "prerelease":True}


class Prusa3ReleaseIdentityTests(TestCase):
    def test_app_and_installer_identity_and_approval_match(self):
        self.assertEqual(app_policy.APPROVED_ASSET,installer_policy.APPROVED_ASSET)
        self.assertEqual(app_policy.REVIEWED_SPLIT_PACKAGE,installer_policy.REVIEWED_SPLIT_PACKAGE)
        self.assertEqual(app_policy.SPLIT_PACKAGE,installer_policy.SPLIT_PACKAGE)
        self.assertEqual((VERSION,BINARY_SHA256,ARCHIVE_SHA256,ARCHIVE_SIZE,SOURCE),
                         (REVIEWED.version,REVIEWED.binary_sha256,REVIEWED.archive_sha256,
                          REVIEWED.archive_size,installer_policy.SOURCE))

    def test_published_application_only_identity_is_admitted(self):
        self.assertEqual(app_policy.APPROVED_ASSET,("prusaslicer-3.0.0-beta1-mv1", "prusaslicer-3.0.0-beta1-mv1-linux-amd64.tar.gz"))
        self.assertEqual(app_policy.SPLIT_PACKAGE,app_policy.REVIEWED_SPLIT_PACKAGE)
        digest,size,_=app_policy.REVIEWED_SPLIT_PACKAGE
        published={**ROW,"bundle_url":app_policy.approved_url(),"bundle_sha256":digest,"asset_size":size}
        self.assertTrue(approved_prusa3_release(published))
        self.assertFalse(approved_prusa3_release({**published,"bundle_sha256":ARCHIVE_SHA256,"asset_size":ARCHIVE_SIZE}))
        self.assertTrue(prusa3_runtime_admitted("prusaslicer",VERSION,BINARY_SHA256))

    def test_split_release_requires_both_exact_review_and_publication_pin(self):
        digest,size,tree=app_policy.REVIEWED_SPLIT_PACKAGE
        split_row={**ROW,"bundle_sha256":digest,"asset_size":size}
        with patch.object(app_policy,"SPLIT_PACKAGE",app_policy.REVIEWED_SPLIT_PACKAGE):
            with patch.object(app_policy,"APPROVED_ASSET",None):
                self.assertFalse(approved_prusa3_release(split_row))
            with patch.object(app_policy,"APPROVED_ASSET",PIN):
                self.assertTrue(approved_prusa3_release(split_row))
                self.assertFalse(approved_prusa3_release(ROW))
        with patch.object(app_policy,"SPLIT_PACKAGE",(digest,size,"a"*64)),patch.object(app_policy,"APPROVED_ASSET",PIN):
            self.assertFalse(approved_prusa3_release(split_row))
            self.assertFalse(prusa3_runtime_admitted("prusaslicer",VERSION,BINARY_SHA256))

    @patch.object(app_policy,"SPLIT_PACKAGE",None)
    def test_closed_until_reviewed_pin_and_exact_complete_receipt(self):
        with patch.object(app_policy,"APPROVED_ASSET",None):
            self.assertFalse(approved_prusa3_release(ROW))
            self.assertFalse(prusa3_runtime_admitted("prusaslicer",VERSION,BINARY_SHA256))
            self.assertTrue(prusa3_runtime_admitted("prusaslicer","2.9.8","a"*64))
        with patch.object(app_policy,"APPROVED_ASSET",PIN):
            self.assertTrue(approved_prusa3_release(ROW))
            self.assertTrue(prusa3_runtime_admitted("prusaslicer",VERSION,BINARY_SHA256))
            self.assertFalse(prusa3_runtime_admitted("prusaslicer",VERSION,"a"*64))
            for delta in ({"version":"3.0.0-beta2"},{"source":"official"},{"architecture":"linux/arm64"},
                          {"bundle_url":"https://example.invalid/asset"},{"bundle_sha256":"a"*64},
                          {"binary_sha256":"a"*64},{"asset_size":ARCHIVE_SIZE+1},
                          {"prerelease":False},{"prerelease":1}):
                self.assertFalse(approved_prusa3_release({**ROW,**delta}))


from django.contrib.auth import get_user_model
from django.test import TestCase as DjangoTestCase
from core.models import SlicerEngineOperation


class Prusa3EngineManagerTests(DjangoTestCase):
    endpoint="/api/printing/slicer/engines/operations/"

    def setUp(self):
        self.user=get_user_model().objects.create_user(username="prusa3-engine-owner",password="test")
        self.client.force_login(self.user)

    @patch.dict(os.environ,{"MAKERVAULT_SLICER_INSTALLER_URL":"http://slicer-worker:8091"})
    def test_worker_health_does_not_admit_unpublished_beta(self):
        from core.slicer_execution import verified_installation
        digest="sha256:"+"a"*64
        report={"ready":True,"engines":{"prusaslicer":{"ready":True,"version":VERSION,
                 "binary_sha256":BINARY_SHA256}}}
        with (patch("core.slicer_execution.approved_worker_image",return_value=(digest,digest)),
              patch("core.slicer_execution.health",return_value=report)):
            with patch.object(app_policy,"APPROVED_ASSET",None):
                self.assertEqual(verified_installation(),{})
            with patch.object(app_policy,"APPROVED_ASSET",PIN):
                self.assertEqual(verified_installation()["prusaslicer"]["version"],VERSION)
            report["engines"]["prusaslicer"]["version"]="2.9.8"
            with patch.object(app_policy,"APPROVED_ASSET",None):
                self.assertEqual(verified_installation()["prusaslicer"]["version"],"2.9.8")

    @patch.dict(os.environ,{"MAKERVAULT_SLICER_INSTALLER_URL":"http://slicer-worker:8091"})
    @patch.object(app_policy,"SPLIT_PACKAGE",None)
    def test_normal_version_dropdown_install_and_activate_use_exact_verified_release(self):
        calls=[]
        current_rows=[ROW,{**ROW,"version":"3.0.0-beta2"},{**ROW,"asset_size":ARCHIVE_SIZE+1}]
        def installer(method,path,payload=None):
            calls.append((method,path,payload))
            if path=="/catalog": return {"status":"available","releases":current_rows}
            if path in ("/install","/activate"):
                return {"operation":{"id":str(uuid.uuid4()),"engine":"prusaslicer",
                                       "version":VERSION,"status":"queued"}}
            raise AssertionError(path)
        payload={"engine":"prusaslicer","version":VERSION,"action":"install","release_sha256":ARCHIVE_SHA256}
        with (patch("core.slicer_engine_management_api.installer_request",side_effect=installer),
              patch("core.slicer_engine_management_api.resolve_official_release",
                    side_effect=AssertionError("Stock beta must never resolve legacy Git profiles"))):
            with patch.object(app_policy,"APPROVED_ASSET",None):
                self.assertEqual(self.client.get(self.endpoint,{"view":"releases"}).json()["approved_releases"],[])
                self.assertEqual(self.client.post(self.endpoint,payload,content_type="application/json").status_code,409)
                self.assertEqual(self.client.post(self.endpoint,{**payload,"action":"activate","release_sha256":"0"*64},
                    content_type="application/json").status_code,409)
            with patch.object(app_policy,"APPROVED_ASSET",PIN):
                self.assertEqual(self.client.get(self.endpoint,{"view":"releases"}).json()["approved_releases"],[ROW])
                self.assertEqual(self.client.post(self.endpoint,{**payload,"release_sha256":"f"*64},
                    content_type="application/json").status_code,400)
                self.assertEqual(self.client.post(self.endpoint,{**payload,"version":"3.0.0-beta2"},
                    content_type="application/json").status_code,409)
                current_rows[:]=[{**ROW,"asset_size":ARCHIVE_SIZE+1}]
                self.assertEqual(self.client.post(self.endpoint,payload,content_type="application/json").status_code,409)
                current_rows[:]=[ROW]
                response=self.client.post(self.endpoint,payload,content_type="application/json")
                self.assertEqual(response.status_code,202,response.content)
                self.assertIn(("POST","/install",{"engine":"prusaslicer","version":VERSION,
                                                    "bundle_sha256":ARCHIVE_SHA256}),calls)
                SlicerEngineOperation.objects.update(status="completed")
                response=self.client.post(self.endpoint,{**payload,"action":"activate","release_sha256":"0"*64},
                    content_type="application/json")
                self.assertEqual(response.status_code,202,response.content)
                self.assertIn(("POST","/activate",{"engine":"prusaslicer","version":VERSION}),calls)

    @patch.dict(os.environ,{"MAKERVAULT_SLICER_INSTALLER_URL":"http://slicer-worker:8091"})
    def test_normal_install_selects_exact_application_only_asset(self):
        digest,size,_=app_policy.REVIEWED_SPLIT_PACKAGE
        row={**ROW,"bundle_sha256":digest,"asset_size":size}
        calls=[]
        def installer(method,path,payload=None):
            calls.append((method,path,payload))
            if path=="/catalog":return {"status":"available","releases":[ROW,row]}
            if path=="/install":
                return {"operation":{"id":str(uuid.uuid4()),"engine":"prusaslicer",
                                     "version":VERSION,"status":"queued"}}
            raise AssertionError(path)
        with (patch("core.slicer_engine_management_api.installer_request",side_effect=installer),
              patch.object(app_policy,"APPROVED_ASSET",PIN),
              patch.object(app_policy,"SPLIT_PACKAGE",app_policy.REVIEWED_SPLIT_PACKAGE)):
            self.assertEqual(self.client.get(self.endpoint,{"view":"releases"}).json()["approved_releases"],[row])
            payload={"engine":"prusaslicer","version":VERSION,"action":"install","release_sha256":digest}
            self.assertEqual(self.client.post(self.endpoint,{**payload,"release_sha256":ARCHIVE_SHA256},content_type="application/json").status_code,400)
            result=self.client.post(self.endpoint,payload,content_type="application/json")
            self.assertEqual(result.status_code,202,result.content)
            self.assertIn(("POST","/install",{"engine":"prusaslicer","version":VERSION,"bundle_sha256":digest}),calls)
