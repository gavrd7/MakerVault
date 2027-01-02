import io
import tarfile
from pathlib import Path
import tempfile
import unittest
from slicer_worker.prusa3_candidate_repackage import repack

class CandidateRepackageTests(unittest.TestCase):
    def fixture(self, root, rows):
        source = Path(root) / "input.tar.gz"
        with tarfile.open(source, "w:gz") as out:
            for name, kind, value in rows:
                member = tarfile.TarInfo(name)
                if kind == "file":
                    member.size = len(value)
                    member.mode = 0o4755
                    out.addfile(member, io.BytesIO(value))
                else:
                    member.type = kind
                    member.linkname = value
                    out.addfile(member)
        return source

    def test_relocates_links_preserves_license_and_hardlink_strips_debug(self):
        with tempfile.TemporaryDirectory() as d:
            source = self.fixture(d, [
                ("runtime/share/licenses/common/LICENSE", "file", b"license"),
                ("runtime/share/licenses/example/COPYING", tarfile.SYMTYPE, "/usr/share/licenses/common/LICENSE"),
                ("app/bin/slic3r-app-launcher", "file", b"binary"),
                ("app/bin/copy", tarfile.LNKTYPE, "app/bin/slic3r-app-launcher"),
                ("app/lib/debug/symbols", "file", b"dbg"),
                ("runtime/share/unneeded", tarfile.SYMTYPE, "/etc/example"),
            ])
            dest = Path(d) / "output.tar.gz"
            report = repack(source, dest)
            self.assertEqual(report["removed_debug_bytes"], 3)
            self.assertEqual(len(report["omitted_external_links"]), 1)
            stage = Path(d) / "stage"
            stage.mkdir()
            with tarfile.open(dest) as archive:
                archive.extractall(stage, filter="data")
            self.assertEqual((stage/"runtime/share/licenses/example/COPYING").read_bytes(), b"license")
            self.assertEqual((stage/"app/bin/copy").read_bytes(), b"binary")
            self.assertFalse((stage/"app/lib/debug").exists())
            self.assertEqual((stage/"app/bin/slic3r-app-launcher").stat().st_mode & 0o7777, 0o755)
            self.assertEqual((stage/"app/bin/copy").stat().st_ino, (stage/"app/bin/slic3r-app-launcher").stat().st_ino)

    def test_rejects_escape_special_duplicate_and_symlink_parent(self):
        cases = [
            [("../escape", "file", b"x")],
            [("app/device", tarfile.FIFOTYPE, "")],
            [("app/file", "file", b"a"), ("app/file", "file", b"b")],
            [("app/link", tarfile.SYMTYPE, "/usr/lib"), ("app/link/overwrite", "file", b"x")],
            [("app/share/licenses/COPYING", tarfile.SYMTYPE, "/etc/license")],
            [("app/link", tarfile.LNKTYPE, "../escape")],
            [("app/lib/debug/symbol", "file", b"x"), ("app/live", tarfile.LNKTYPE, "app/lib/debug/symbol")],
        ]
        for rows in cases:
            with self.subTest(rows=rows), tempfile.TemporaryDirectory() as d:
                source = self.fixture(d, rows)
                dest = Path(d) / "output.tar.gz"
                with self.assertRaises(ValueError):
                    repack(source, dest)
                self.assertFalse(dest.exists())

if __name__ == "__main__":
    unittest.main()
