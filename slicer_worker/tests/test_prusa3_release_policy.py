import io
import json
from unittest import TestCase
from unittest.mock import patch

from slicer_worker import prusa3_release_policy as policy
from slicer_worker.prusa3_worker_contract import REVIEWED


def fixture():
    tag, asset = "test-only-prusa3-beta", "test-only-package.tar.gz"
    doc = {"tag_name":tag, "draft":False, "prerelease":True, "assets":[{
        "name":asset, "browser_download_url":f"https://github.com/gavrd7/MakerVault/releases/download/{tag}/{asset}",
        "size":REVIEWED.archive_size, "digest":"sha256:"+REVIEWED.archive_sha256}]}
    return tag, asset, doc


class Prusa3ReleasePolicyTests(TestCase):
    def test_unpublished_release_is_not_discovered(self):
        def forbidden(url):
            self.fail("No upstream request allowed before approval")
        with patch.object(policy,"APPROVED_ASSET",None):
            self.assertIsNone(policy.reviewed_release(forbidden))

    def test_exact_verified_metadata_only(self):
        tag, asset, doc = fixture()
        with patch.object(policy, "APPROVED_ASSET", (tag,asset)), patch.object(policy,"SPLIT_PACKAGE",None):
            def request(url):
                self.assertEqual(url, f"https://api.github.com/repos/gavrd7/MakerVault/releases/tags/{tag}")
                return io.StringIO(json.dumps(doc))
            row = policy.reviewed_release(request)
            self.assertEqual(row["bundle_sha256"], REVIEWED.archive_sha256)
            self.assertTrue(row["prerelease"])
            for key, value in (("digest","sha256:"+"a"*64), ("size",1), ("browser_download_url","https://example.com/file")):
                with self.subTest(key=key):
                    old = doc["assets"][0][key]
                    doc["assets"][0][key] = value
                    self.assertIsNone(policy.reviewed_release(request))
                    doc["assets"][0][key] = old
            doc["draft"] = True
            self.assertIsNone(policy.reviewed_release(request))

    def test_split_only_exact_known_identity_after_publication(self):
        tag,asset,doc=fixture()
        digest,size,tree=policy.REVIEWED_SPLIT_PACKAGE
        doc["assets"][0].update(size=size,digest="sha256:"+digest)
        request=lambda url:io.StringIO(json.dumps(doc))
        with patch.object(policy,"SPLIT_PACKAGE",policy.REVIEWED_SPLIT_PACKAGE):
            with patch.object(policy,"APPROVED_ASSET",None):
                self.assertIsNone(policy.reviewed_release(request))
            with patch.object(policy,"APPROVED_ASSET",(tag,asset)):
                self.assertEqual(policy.reviewed_release(request)["bundle_sha256"],digest)
                doc["assets"][0]["digest"]="sha256:"+REVIEWED.archive_sha256
                self.assertIsNone(policy.reviewed_release(request))
        with patch.object(policy,"SPLIT_PACKAGE",(digest,size,"a"*64)),patch.object(policy,"APPROVED_ASSET",(tag,asset)):
            with self.assertRaises(ValueError):
                policy.reviewed_release(request)
