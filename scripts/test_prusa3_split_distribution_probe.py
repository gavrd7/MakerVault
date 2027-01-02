import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
import hashlib

from scripts import prusa3_split_distribution_probe as probe


class SplitProbeTests(unittest.TestCase):
    def test_identical_normalized_trees_and_link_differences(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            a, b = root / "a", root / "b"
            for d in (a, b):
                d.mkdir()
                (d / "empty").touch()
                (d / "file").write_bytes(b"payload")
                (d / "link").symlink_to("file")
            self.assertEqual(probe.tree_receipt(a), probe.tree_receipt(b))
            (b / "link").unlink()
            (b / "link").symlink_to("empty")
            self.assertNotEqual(probe.tree_receipt(a), probe.tree_receipt(b))
            (b / "link").unlink()
            (b / "link").symlink_to("file")
            (b / "file").chmod(0o755)
            self.assertNotEqual(probe.tree_receipt(a), probe.tree_receipt(b))

    def test_reconstruct_and_reject_runtime_or_vendor_data_drift(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            ref, runtime, vendor = root/"ref", root/"runtime", root/"vendor"
            loader = b"test loader"
            data = b"test data"
            for path in (ref/probe.LOADER, ref/probe.MATDB, ref/"runtime/lib/ld-linux-x86-64.so.2",
                         runtime/"lib/ld-linux-x86-64.so.2", vendor):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data if path in (ref/probe.MATDB, vendor) else loader)
                if path.name == probe.LOADER.name:
                    path.chmod(0o755)
            receipt = Mock(loader_sha256=hashlib.sha256(loader).hexdigest())
            with patch.object(probe, "REVIEWED", receipt), patch.object(probe, "MATDB_SHA", hashlib.sha256(data).hexdigest()):
                probe.assemble(ref, runtime, vendor, root/"assembled")
                self.assertEqual(probe.tree_receipt(ref), probe.tree_receipt(root/"assembled"))
                vendor.write_bytes(b"wrong")
                with self.assertRaisesRegex(ValueError, "material database differs"):
                    probe.assemble(ref, runtime, vendor, root/"wrong")
                vendor.write_bytes(data)
                (runtime/"lib/extra").touch()
                with self.assertRaisesRegex(ValueError, "runtime tree differs"):
                    probe.assemble(ref, runtime, vendor, root/"wrong")
