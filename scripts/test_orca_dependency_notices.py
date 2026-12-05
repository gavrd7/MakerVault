import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import zipfile

from check_orca_dependency_notices import verify_bundle, verify_static, digest


class SupplementalNoticeTests(unittest.TestCase):
    def test_bundle_and_archive_tampering(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            bundle = root / "notices"
            bundle.mkdir()
            data = b"original notice"
            sha = digest(data)
            row = {"file": "notice", "sha256": sha, "archive": "source.zip", "member": "root/LICENSE"}
            manifest = {"static": [row], "uv": []}
            (bundle / "manifest.json").write_text(json.dumps(manifest))
            (bundle / "notice").write_bytes(data)
            with zipfile.ZipFile(root / "source.zip", "w") as z:
                z.writestr("root/LICENSE", data)
            self.assertEqual(verify_bundle(bundle), manifest)
            verify_static(manifest, [root])
            (bundle / "notice").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                verify_bundle(bundle)
            (bundle / "notice").write_bytes(data)
            with zipfile.ZipFile(root / "source.zip", "w") as z:
                z.writestr("root/LICENSE", b"changed")
            with self.assertRaisesRegex(ValueError, "changed member"):
                verify_static(manifest, [root])

    def test_unexpected_and_unsafe_files(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            row = {"file": "../notice", "sha256": digest(b"notice")}
            (root / "manifest.json").write_text(json.dumps({"static": [row], "uv": []}))
            with self.assertRaisesRegex(ValueError, "Unsafe"):
                verify_bundle(root)
            row["file"] = "notice"
            (root / "manifest.json").write_text(json.dumps({"static": [row], "uv": []}))
            (root / "notice").write_bytes(b"notice")
            (root / "unexpected").write_bytes(b"not a notice")
            with self.assertRaisesRegex(ValueError, "Unexpected"):
                verify_bundle(root)


if __name__ == "__main__":
    unittest.main()
