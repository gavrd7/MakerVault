import json
from pathlib import Path
import tempfile
import unittest
import zlib

from orca_uv_auditable_evidence import classify, decode


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.lock = Path(self.tmp.name) / "Cargo.lock"
        self.lock.write_text('[[package]]\nname="uv"\nversion="1.0.0"\n'
                             '[[package]]\nname="a"\nversion="1.0.0"\n'
                             'source="registry+https://github.com/rust-lang/crates.io-index"\n'
                             'checksum="' + 'a'*64 + '"\n'
                             '[[package]]\nname="b"\nversion="2.0.0"\n'
                             'source="registry+https://github.com/rust-lang/crates.io-index"\n'
                             'checksum="' + 'b'*64 + '"\n')
        self.inventory = {"packages": [
            {"name": "a", "version": "1.0.0", "sha256": "a"*64, "notice_members": []},
            {"name": "b", "version": "2.0.0", "sha256": "b"*64, "notice_members": []}]}
        self.info = {"format": 1, "packages": [
            {"name": "uv", "version": "1.0.0", "source": "local", "root": True, "dependencies": [1]},
            {"name": "a", "version": "1.0.0", "source": "crates.io"}]}

    def test_graph_distinguishes_runtime_and_unlisted(self):
        result = classify(decode(zlib.compress(json.dumps(self.info).encode())),
                          self.lock, self.inventory, "1.0.0")
        self.assertEqual(result["embedded_runtime_registry_count"], 1)
        self.assertEqual([r["embedded_kind"] for r in result["flagged"]], ["runtime", "not-listed"])

    def test_build_kind(self):
        self.info["packages"][1]["kind"] = "build"
        result = classify(self.info, self.lock, self.inventory, "1.0.0")
        self.assertEqual(result["embedded_runtime_registry_count"], 0)

    def test_wrong_lock_version_and_digest_fails_closed(self):
        self.info["packages"][1]["version"] = "9.0.0"
        with self.assertRaisesRegex(ValueError, "Unmatched"):
            classify(self.info, self.lock, self.inventory, "1.0.0")
        self.info["packages"][1]["version"] = "1.0.0"
        self.inventory["packages"][0]["sha256"] = "0"*64
        with self.assertRaisesRegex(ValueError, "checksum"):
            classify(self.info, self.lock, self.inventory, "1.0.0")

    def test_invalid_data_fails_closed(self):
        with self.assertRaises(ValueError):
            decode(zlib.compress(b"{}"))
        with self.assertRaises(ValueError):
            decode(zlib.compress(b"{}")[:-1])


if __name__ == "__main__":
    unittest.main()
