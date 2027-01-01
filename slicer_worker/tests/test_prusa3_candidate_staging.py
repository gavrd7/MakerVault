import hashlib
import io
from pathlib import Path
import tarfile
import tempfile
import unittest
from dataclasses import replace

from slicer_worker.prusa3_candidate_identity import CandidateReceipt, VERSION, SOURCE, RECIPE, RUNTIME, sha256_file
from slicer_worker.prusa3_candidate_staging import BINARY, LOADER, stage_reviewed_prusa3, reviewed_prusa3_exec_prefix
from slicer_worker.engine_store_admin import _manifest, _write
from slicer_worker.engine_store_lifecycle import activate_installed, installed_versions


class Prusa3StagingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = self.root / "store"
        self.old = self.store / "versions/prusaslicer/2.9.8/prusa-slicer"
        self.old.parent.mkdir(parents=True)
        self.old.write_bytes(b"old")
        self.old.chmod(0o755)
        self.active = {"schema_version": 1, "engines": {"prusaslicer": {
            "version": "2.9.8", "binary": str(self.old),
            "binary_sha256": sha256_file(self.old)[0]}}}
        _write(self.store, self.active)

    def package(self, extra=None):
        archive = self.root / "package.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            for path in ("app", "app/bin", "app/resources", "app/resources/presets", "runtime"):
                entry = tarfile.TarInfo(path)
                entry.type, entry.mode = tarfile.DIRTYPE, 0o755
                tar.addfile(entry)
            for path, data in ((BINARY, b"candidate"), (LOADER, b"loader")):
                entry = tarfile.TarInfo(path)
                entry.size, entry.mode = len(data), 0o755
                tar.addfile(entry, io.BytesIO(data))
            if extra:
                tar.addfile(extra)
        digest, size = sha256_file(archive)
        return archive, CandidateReceipt(VERSION, SOURCE, RECIPE, RUNTIME, "a"*64,
            "b"*64, hashlib.sha256(b"candidate").hexdigest(),
            hashlib.sha256(b"loader").hexdigest(), digest, size)

    def test_inactive_install_switch_and_rollback(self):
        archive, receipt = self.package()
        dest = stage_reviewed_prusa3(self.store, archive, receipt, approved_digest=receipt.archive_sha256)
        self.assertEqual(_manifest(self.store), self.active)
        versions = installed_versions(self.store)["prusaslicer"]
        self.assertEqual({v["version"]: v["active"] for v in versions}, {"2.9.8": True, VERSION: False})
        self.assertEqual(reviewed_prusa3_exec_prefix(dest / BINARY, receipt, approved_digest=receipt.archive_sha256)[0], str(dest / LOADER))
        self.assertEqual(activate_installed(self.store, "prusaslicer", VERSION)["engines"]["prusaslicer"]["version"], VERSION)
        self.assertEqual(activate_installed(self.store, "prusaslicer", "2.9.8"), self.active)
        with self.assertRaises(ValueError):
            stage_reviewed_prusa3(self.store, archive, receipt, approved_digest=receipt.archive_sha256)
        (dest / LOADER).write_bytes(b"modified")
        with self.assertRaises(ValueError):
            reviewed_prusa3_exec_prefix(dest / BINARY, receipt, approved_digest=receipt.archive_sha256)

    def test_bad_identity_or_archive_leaves_old_selection_unchanged(self):
        archive, receipt = self.package()
        for invalid, approval in ((receipt, "c"*64),
            (replace(receipt, binary_sha256="d"*64), receipt.archive_sha256)):
            with self.subTest(approval=approval), self.assertRaises(ValueError):
                stage_reviewed_prusa3(self.store, archive, invalid, approved_digest=approval)
            self.assertEqual(_manifest(self.store), self.active)
            self.assertEqual(list(self.old.parent.parent.iterdir()), [self.old.parent])

    def test_escaping_symlinks_and_duplicate_members_refused(self):
        for name, link in (("app/escape", "/etc/passwd"), ("runtime/escape", "../../etc/passwd"), ("app/bin", "runtime")):
            entry = tarfile.TarInfo(name)
            entry.type, entry.linkname = tarfile.SYMTYPE, link
            archive, receipt = self.package(entry)
            with self.subTest(name=name), self.assertRaises(ValueError):
                stage_reviewed_prusa3(self.store, archive, receipt, approved_digest=receipt.archive_sha256)
            self.assertEqual(_manifest(self.store), self.active)
            self.assertEqual(list(self.old.parent.parent.iterdir()), [self.old.parent])

    def test_failed_native_acceptance_never_publishes_candidate(self):
        archive, receipt = self.package()
        def fail(staging):
            self.assertTrue(staging.name.startswith(".prusa3-stage-"))
            self.assertFalse((staging.parent / VERSION).exists())
            raise ValueError("native test failed")
        with self.assertRaisesRegex(ValueError, "native test failed"):
            stage_reviewed_prusa3(self.store, archive, receipt,
                                  approved_digest=receipt.archive_sha256, qualify=fail)
        self.assertEqual(_manifest(self.store), self.active)
        self.assertEqual(list(self.old.parent.parent.iterdir()), [self.old.parent])
