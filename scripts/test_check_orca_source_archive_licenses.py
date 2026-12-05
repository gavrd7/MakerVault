#!/usr/bin/env python3
"""Regression tests for offline Orca source-licence archive checks."""
from io import BytesIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
import zipfile

from check_orca_source_archive_licenses import inspect_archive


class ArchiveNoticeTests(unittest.TestCase):
    def test_tar_root_path_with_dot_prefix(self):
        with TemporaryDirectory() as tmp:
            target = Path(tmp) / "wx.tar.gz"
            notice = b"wxWidgets third party library licence " * 8
            with tarfile.open(target, "w:gz") as archive:
                info = tarfile.TarInfo("./docs/licence.txt")
                info.size = len(notice)
                archive.addfile(info, BytesIO(notice))
            name, size = inspect_archive(target, "docs/licence.txt")
            self.assertEqual(name, "./docs/licence.txt")
            self.assertEqual(size, len(notice))

    def test_zip_with_top_directory(self):
        with TemporaryDirectory() as tmp:
            target = Path(tmp) / "jpeg.zip"
            with zipfile.ZipFile(target, "w") as archive:
                archive.writestr("libjpeg-turbo-3.2.0/LICENSE.md", "copyright notice " * 20)
            name, size = inspect_archive(target, "LICENSE.md")
            self.assertEqual(name, "libjpeg-turbo-3.2.0/LICENSE.md")
            self.assertGreater(size, 100)

    def test_reject_missing_notice(self):
        with TemporaryDirectory() as tmp:
            target = Path(tmp) / "bad.tar.gz"
            with tarfile.open(target, "w:gz") as archive:
                info = tarfile.TarInfo("pkg/README")
                data = b"hello"
                info.size = len(data)
                archive.addfile(info, BytesIO(data))
            with self.assertRaisesRegex(ValueError, "expected exactly one"):
                inspect_archive(target, "LICENSE")

    def test_reject_duplicate_notice(self):
        with TemporaryDirectory() as tmp:
            target = Path(tmp) / "bad.zip"
            with zipfile.ZipFile(target, "w") as archive:
                archive.writestr("one/LICENSE", "x" * 200)
                archive.writestr("two/LICENSE", "x" * 200)
            with self.assertRaisesRegex(ValueError, "found 2"):
                inspect_archive(target, "LICENSE")


if __name__ == "__main__":
    unittest.main()
