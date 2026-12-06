#!/usr/bin/env python3
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import tarfile
import unittest
from unittest.mock import patch
import hashlib
import zipfile

from orca_source_notice_inventory import collect, is_notice
from check_orca_source_archive_licenses import declaration_report


class SourceNoticeInventoryTests(unittest.TestCase):
    def test_exact_basename_and_unsafe_paths(self):
        self.assertTrue(is_notice("src/vendor/LICENSE-MIT"))
        self.assertTrue(is_notice("foo/debian/copyright"))
        self.assertTrue(is_notice("c-blosc/LICENSES/BLOSC.txt"))
        self.assertTrue(is_notice("priority-queue-2.7.0/LGPL-3.0-or-later.txt"))
        self.assertTrue(is_notice("priority-queue-2.7.0/MPL-2.0.txt"))
        self.assertFalse(is_notice("../MPL-2.0.txt"))
        self.assertFalse(is_notice("MPL-2.0.txt.bak"))
        self.assertFalse(is_notice("c-blosc/LICENSES/logo.png"))
        self.assertFalse(is_notice("foo/noticesomething.txt"))
        self.assertFalse(is_notice("../LICENSE"))

    def test_exact_declaration_blob(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            contents = b"licence declaration"
            blob = hashlib.sha1(b"blob " + str(len(contents)).encode() + b"\0" + contents).hexdigest()
            with zipfile.ZipFile(root / "a.zip", "w") as archive:
                archive.writestr("a/README.md", contents)
            with patch("check_orca_source_archive_licenses.DECLARATIONS", {
                "a.zip": ("README.md", blob, "readme-declaration")
            }):
                self.assertIn(blob, declaration_report(root))
                with zipfile.ZipFile(root / "a.zip", "w") as archive:
                    archive.writestr("a/README.md", b"changed")
                with self.assertRaisesRegex(ValueError, "differs"):
                    declaration_report(root)

    def test_nested_and_empty_archives(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            with zipfile.ZipFile(root / "a.zip", "w") as archive:
                archive.writestr("a/LICENSE", "license")
                archive.writestr("a/vendor/COPYING", "notice")
                archive.writestr("a/LICENSE.md", "")
            with tarfile.open(root / "b.tar.gz", "w:gz") as archive:
                member = tarfile.TarInfo("b/README")
                member.size = 1
                archive.addfile(member, BytesIO(b"x"))
            results = collect(root)
            self.assertEqual(results[0]["matching_nonempty_members"], 2)
            self.assertEqual(len(results[0]["notices"]), 3)
            self.assertEqual(results[1]["matching_nonempty_members"], 0)


if __name__ == "__main__":
    unittest.main()
