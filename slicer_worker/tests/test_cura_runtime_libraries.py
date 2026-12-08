"""Signed Cura sidecar libraries must be pinned before ELF loader execution."""
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
import json
import struct
import unittest

from slicer_worker.cura_runtime_libraries import (
    REQUIRED_LIBRARIES, SYSTEM_LOADER, hash_staged_cura_library,
    verify_staged_cura_libraries,
)
from slicer_worker.cura_manifest_builder import build_cura_staging_manifest
from slicer_worker.cura_runtime_manifest import read_staged_cura_runtime
from slicer_worker.cura_runner import cura_offline_command
from slicer_worker.runner import WorkerError


def _mesh():
    return b"\x00" * 80 + struct.pack("<I", 1) + struct.pack(
        "<12fH", 0, 0, 1, 0, 0, 0, 10, 0, 0, 0, 10, 0, 0
    )


class CuraSystemLoaderTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.runtime = self.root / "version"
        self.defs = self.runtime / "resources" / "definitions"
        self.defs.mkdir(parents=True)
        self.binary = self.runtime / "CuraEngine"
        self.binary.write_bytes(b"fake Cura ELF with official-library-layout fixture")
        self.binary.chmod(0o500)
        (self.defs / "fdmprinter.def.json").write_bytes(
            b'{"version":2,"name":"FDM Printer Base Description"}'
        )
        for name in REQUIRED_LIBRARIES:
            (self.runtime / name).write_bytes(("official-" + name).encode())
        self.scratch = self.root / "scratch"
        self.scratch.mkdir()
        (self.scratch / "input.stl").write_bytes(_mesh())

    def _manifest(self):
        build_cura_staging_manifest(
            self.runtime, version="5.14.0", machine_id="fdmprinter"
        )
        return read_staged_cura_runtime(self.runtime)

    def _command(self, record):
        return cura_offline_command(
            record.binary, self.scratch, record.resources,
            definition=record.machine_id + ".def.json",
            definition_sha256=record.definition_sha256,
            binary_sha256=record.binary_sha256,
            parent_hashes=record.parent_hashes,
            loader_mode=record.loader_mode,
            library_hashes=record.library_hashes,
        )

    def test_signer_verified_library_layout_is_hash_pinned(self):
        runtime = self._manifest()
        self.assertEqual(runtime.loader_mode, "system-elf")
        self.assertEqual(set(runtime.library_hashes), set(REQUIRED_LIBRARIES))
        argv = self._command(runtime)
        self.assertEqual(argv[:3], [str(SYSTEM_LOADER), "--library-path",
                                    str(self.runtime)])
        self.assertEqual(argv[3:7], [str(self.binary), "slice", "--force-read-parent", "-j"])

    def test_tampered_shared_library_is_rejected_at_worker_admission(self):
        runtime = self._manifest()
        (self.runtime / "libArcus.so").write_bytes(b"modified")
        with self.assertRaises(WorkerError):
            self._command(runtime)

    def test_symlink_outside_release_is_rejected(self):
        outside = self.root / "outside.so"
        outside.write_bytes(b"untrusted source")
        (self.runtime / "libArcus.so").unlink()
        (self.runtime / "libArcus.so").symlink_to(outside)
        with self.assertRaises(WorkerError):
            hash_staged_cura_library(self.runtime, "libArcus.so")

    def test_relative_symlink_within_reviewed_bundle_is_supported(self):
        real = self.runtime / "libpolyclipping.so.22.0.0"
        real.write_bytes(b"actual packaged library")
        alias = self.runtime / "libpolyclipping.so.22"
        alias.unlink()
        alias.symlink_to(real.name)
        self.assertEqual(hash_staged_cura_library(self.runtime, alias.name),
                         sha256(real.read_bytes()).hexdigest())

    def test_missing_library_blocks_manifest_creation(self):
        (self.runtime / "libssl.so.3").unlink()
        with self.assertRaises(WorkerError):
            self._manifest()

    def test_bundled_library_mode_cannot_be_selected_without_hashes(self):
        runtime = self._manifest()
        with self.assertRaises(WorkerError):
            cura_offline_command(
                runtime.binary, self.scratch, runtime.resources,
                definition="fdmprinter.def.json",
                definition_sha256=runtime.definition_sha256,
                binary_sha256=runtime.binary_sha256,
                loader_mode="system-elf",
                library_hashes={},
            )
        with self.assertRaises(WorkerError):
            cura_offline_command(
                runtime.binary, self.scratch, runtime.resources,
                definition="fdmprinter.def.json",
                definition_sha256=runtime.definition_sha256,
                binary_sha256=runtime.binary_sha256,
                loader_mode="untrusted-loader",
            )

    def test_extra_library_manifest_key_is_refused(self):
        self._manifest()
        path = self.runtime / "runtime-manifest.json"
        item = json.loads(path.read_text())
        item["library_hashes"]["external.so"] = "a" * 64
        # The generated manifest is deliberately read-only. Simulate a
        # malicious installer replacing the inode, not an in-place edit.
        path.unlink()
        path.write_text(json.dumps(item))
        with self.assertRaises(WorkerError):
            read_staged_cura_runtime(self.runtime)


    def test_formulae_library_is_pinned_only_when_present_in_the_release(self):
        older = self._manifest()
        formulae = self.runtime / "libcura-formulae-engine.so"
        self.assertNotIn(formulae.name, older.library_hashes)
        self._command(older)
        formulae.write_bytes(b"signed formulae implementation")
        with self.assertRaises(WorkerError):
            self._command(older)
        # Simulate a separately staged package; publication would never edit an existing manifest.
        (self.runtime / "runtime-manifest.json").unlink()
        newer = self._manifest()
        self.assertEqual(newer.library_hashes[formulae.name], sha256(formulae.read_bytes()).hexdigest())
        self._command(newer)
        formulae.unlink()
        with self.assertRaises(WorkerError):
            self._command(newer)

    def test_formulae_library_must_not_escape_the_release(self):
        outside = self.root / "external-formulae.so"
        outside.write_bytes(b"outside the release")
        (self.runtime / "libcura-formulae-engine.so").symlink_to(outside)
        with self.assertRaises(WorkerError):
            self._manifest()

    def test_transitive_tbb_allocator_is_required_and_digest_pinned(self):
        self.assertIn("libtbbmalloc.so.2", REQUIRED_LIBRARIES)
        allocator = self.runtime / "libtbbmalloc.so.2"
        allocator.unlink()
        with self.assertRaises(WorkerError):
            self._manifest()
        allocator.write_bytes(b"verified allocator")
        runtime = self._manifest()
        self.assertEqual(runtime.library_hashes[allocator.name],
                         sha256(allocator.read_bytes()).hexdigest())
        allocator.write_bytes(b"modified allocator")
        with self.assertRaises(WorkerError):
            self._command(runtime)
