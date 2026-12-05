from io import BytesIO
import hashlib
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest

from orca_uv_crate_sources import collect, locked_registry_packages


class CrateSourceTests(unittest.TestCase):
    def test_pinned_source_notice_and_checksum(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            crates = root / "crates"
            crates.mkdir()
            crate = crates / "example-1.0.0.crate"
            with tarfile.open(crate, "w:gz") as archive:
                for name, data in [
                    ("Cargo.toml", b'[package]\nname="example"\nversion="1.0.0"\nlicense-file="LEGAL"\n'),
                    ("LEGAL", b"example notice"),
                ]:
                    member = tarfile.TarInfo("example-1.0.0/" + name)
                    member.size = len(data)
                    archive.addfile(member, BytesIO(data))
            lock = root / "Cargo.lock"
            digest = hashlib.sha256(crate.read_bytes()).hexdigest()
            lock.write_text(f'[[package]]\nname="example"\nversion="1.0.0"\n'
                            'source="registry+https://github.com/rust-lang/crates.io-index"\n'
                            f'checksum="{digest}"\n')
            result = collect(lock, crates, verify_only=True)
            self.assertEqual(result["registry_packages"], 1)
            self.assertEqual(result["packages"][0]["verified_license_file"], "example-1.0.0/LEGAL")
            self.assertEqual(result["missing_notice_named_members"], 0)
            crate.write_bytes(b"wrong")
            with self.assertRaisesRegex(ValueError, "Checksum mismatch"):
                collect(lock, crates, verify_only=True)

    def test_reject_unpinned_and_unsupported(self):
        with TemporaryDirectory() as tmp:
            lock = Path(tmp) / "Cargo.lock"
            lock.write_text('[[package]]\nname="example"\nversion="1"\nsource="git+https://example.org"\n')
            with self.assertRaisesRegex(ValueError, "Unsupported"):
                locked_registry_packages(lock)


if __name__ == "__main__":
    unittest.main()
