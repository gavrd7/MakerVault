import unittest
from slicer_worker.anycubic_community_distribution import (
    PROVIDERS, community_candidates, order_candidates,
)


def release(provider, version="2.0.0.7"):
    tag = "v" + version
    name = f"AnycubicSlicer-{version}-x86_64.AppImage"
    return {"tag_name": tag, "draft": False, "prerelease": False,
            "assets": [{"name": name, "size": 144000000,
                        "digest": "sha256:" + "a" * 64,
                        "browser_download_url":
                            f"https://github.com/{provider}/releases/download/{tag}/{name}"}]}


class CommunityDiscoveryTests(unittest.TestCase):
    def test_candidate_is_never_approved(self):
        row, = community_candidates(PROVIDERS[0], [release(PROVIDERS[0])])
        self.assertFalse(row["runtime_approved"])
        self.assertEqual(row["source"], "community-anycubic-appimage")

    def test_newest_first_and_provider_tie(self):
        rows = []
        for provider in reversed(PROVIDERS):
            for version in ("2.0.0.9", "2.0.0.10"):
                rows.extend(community_candidates(provider, [release(provider, version)]))
        self.assertEqual([r["version"] for r in order_candidates(rows)],
                         ["2.0.0.10", "2.0.0.10", "2.0.0.9", "2.0.0.9"])
        self.assertEqual(order_candidates(rows)[0]["provider"], PROVIDERS[0])

    def test_rejects_untrusted_metadata(self):
        for key, value in (("digest", None), ("size", True),
                           ("browser_download_url", "https://example.com/evil")):
            item = release(PROVIDERS[0])
            item["assets"][0][key] = value
            self.assertEqual(community_candidates(PROVIDERS[0], [item]), [])

    def test_rejects_ambiguous_or_prerelease(self):
        item = release(PROVIDERS[0])
        item["assets"].append(dict(item["assets"][0]))
        self.assertEqual(community_candidates(PROVIDERS[0], [item]), [])
        item = release(PROVIDERS[0])
        item["prerelease"] = True
        self.assertEqual(community_candidates(PROVIDERS[0], [item]), [])

    def test_unknown_provider(self):
        with self.assertRaises(ValueError):
            community_candidates("unknown/repo", [])
