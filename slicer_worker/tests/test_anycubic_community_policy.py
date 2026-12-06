import unittest
from slicer_worker.anycubic_community_policy import (
    eligible_community_candidates, verify_community_release,
)
from slicer_worker.anycubic_community_distribution import community_candidates, PROVIDERS


def released(provider, version, digest, size):
    tag = ("v" if provider.startswith("MineTech13/") else "") + version
    name = f"AnycubicSlicer-{version}-x86_64.AppImage"
    return community_candidates(provider, [{
        "tag_name": tag, "draft": False, "prerelease": False, "assets": [{
            "name": name, "digest": "sha256:" + digest, "size": size,
            "browser_download_url":
                f"https://github.com/{provider}/releases/download/{tag}/{name}",
        }],
    }])


class ReviewedCommunityPolicyTests(unittest.TestCase):
    def test_known_digest_is_only_candidate_for_install(self):
        rows = released(PROVIDERS[0], "2.0.0.7",
                        "df56cbca6ff6a2b7c148b03e717e345ec2744285e4b841d7afc83ce8344ab5bf",
                        144144888)
        eligible = eligible_community_candidates(rows)
        self.assertEqual(len(eligible), 1)
        self.assertTrue(verify_community_release(eligible[0]))
        self.assertFalse(eligible[0]["runtime_approved"])

    def test_modified_digest_or_size_is_rejected(self):
        rows = released(PROVIDERS[0], "2.0.0.7", "a"*64, 144144888)
        self.assertEqual(eligible_community_candidates(rows), [])
        rows = released(PROVIDERS[0], "2.0.0.7",
                        "df56cbca6ff6a2b7c148b03e717e345ec2744285e4b841d7afc83ce8344ab5bf",
                        144144889)
        self.assertEqual(eligible_community_candidates(rows), [])

    def test_unknown_version_never_inherits_approval(self):
        rows = released(PROVIDERS[0], "2.0.0.8", "a"*64, 144144888)
        self.assertEqual(eligible_community_candidates(rows), [])

    def test_edited_release_is_rejected_at_install(self):
        row, = eligible_community_candidates(released(
            PROVIDERS[1], "2.0.0.5",
            "1af861100345135f221953847d90bddc37f1f43538f053fedbffd2744c394999",
            144005624))
        for field, value in [("bundle_url", "https://example.com/fake"),
                             ("bundle_sha256", "a"*64), ("asset_size", True),
                             ("provider", PROVIDERS[0]), ("distribution_reviewed", False)]:
            with self.subTest(field=field):
                self.assertFalse(verify_community_release({**row, field: value}))
