import os
import stat
import tempfile
import unittest
from unittest.mock import patch

from .store_init import initialise


@unittest.skipUnless(os.geteuid() == 0, "requires root for ownership migration")
class StoreInitTests(unittest.TestCase):
    def test_legacy_and_repeated_initialisation_preserve_contents(self):
        with tempfile.TemporaryDirectory() as path:
            child = os.path.join(path, "engine")
            with open(child, "wb") as stream:
                stream.write(b"installed")
            os.chmod(child, 0o751)
            before = os.stat(child)
            os.chmod(path, 0o755)
            initialise(path)
            initialise(path)
            self.assertEqual(os.stat(path).st_uid, 0)
            self.assertEqual(os.stat(path).st_gid, 10002)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o775)
            after = os.stat(child)
            self.assertEqual((before.st_uid, before.st_mode, before.st_ino),
                             (after.st_uid, after.st_mode, after.st_ino))
            with open(child, "rb") as stream:
                self.assertEqual(stream.read(), b"installed")

    def test_unexpected_owner_is_rejected(self):
        with tempfile.TemporaryDirectory() as path:
            os.chown(path, 10001, -1)
            with self.assertRaises(PermissionError):
                initialise(path)
            self.assertEqual(os.stat(path).st_uid, 10001)

    def test_symlink_is_rejected(self):
        with tempfile.TemporaryDirectory() as path:
            link = os.path.join(path, "link")
            os.symlink(path, link)
            with self.assertRaises(OSError):
                initialise(link)

    def test_restricted_filesystem_fails_closed(self):
        with tempfile.TemporaryDirectory() as path:
            os.chown(path, 0, 0)
            with patch("os.fchown", side_effect=PermissionError("denied")):
                with self.assertRaises(PermissionError):
                    initialise(path)

    def test_installer_owned_store_unchanged(self):
        with tempfile.TemporaryDirectory() as path:
            os.chown(path, 10002, 10002)
            os.chmod(path, 0o755)
            initialise(path)
            self.assertEqual(os.stat(path).st_uid, 10002)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o755)

    def test_world_writable_store_rejected(self):
        with tempfile.TemporaryDirectory() as path:
            os.chmod(path, 0o777)
            with self.assertRaises(PermissionError):
                initialise(path)
