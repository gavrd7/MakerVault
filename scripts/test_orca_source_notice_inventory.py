#!/usr/bin/env python3
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import tarfile
import unittest
import zipfile

from orca_source_notice_inventory import collect, is_notice


class SourceNoticeInventoryTests(unittest.TestCase):
    def test_exact_basename_and_unsafe_paths(self):
        self.assertTrue(is_notice("src/vendor/LICENSE-MIT"))
        self.assertTrue(is_notice("foo/debian/copyright"))
        self.assertFalse(is_notice("foo/noticesomething.txt"))
        self.assertFalse(is_notice("../LICENSE"))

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
