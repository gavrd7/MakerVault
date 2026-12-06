"""Published Anycubic ELF cannot change underneath a trusted AppRun."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from slicer_worker.anycubic_native_identity import verify_anycubic_native_elf


def digest_file(path, size, mtime_ns, inode):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class AnycubicPublisherNativeIdentityTests(TestCase):
    def make_staged(self, folder):
        root = Path(folder) / "versions/anycubicslicernext/2.0.0.7"
        bin_dir = root / "runtime/bin"
        bin_dir.mkdir(parents=True)
        binary = bin_dir / "AnycubicSlicerNext"
        binary.write_bytes(b"\x7fELFofficial-vendor-fixture")
        wrapper = root / "runtime/AppRun"
        wrapper.write_text("#!/bin/sh\nexec ./bin/AnycubicSlicerNext\n")
        data = {
            "source": "official-anycubic-apt",
            "application_version": "2.0.0.7",
            "native_elf_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
            "package_sha256": "a"*64,
        }
        (root / "anycubic-origin.json").write_text(json.dumps(data))
        return root, binary, wrapper, data

    def test_worker_registry_rejects_tampered_vendor_elf_with_intact_launcher(self):
        from slicer_worker.engine_registry import configured_engines
        with TemporaryDirectory() as folder:
            root, native, wrapper, metadata = self.make_staged(folder)
            wrapper.chmod(0o555)
            installed = {
                "schema_version": 1,
                "engines": {"anycubicslicernext": {
                    "binary": str(wrapper), "version": "2.0.0.7",
                    "binary_sha256": hashlib.sha256(wrapper.read_bytes()).hexdigest(),
                }},
            }
            manifest = Path(folder) / "active.json"
            manifest.write_text(json.dumps(installed))
            with patch("slicer_worker.engine_registry.ENGINE_STORE", Path(folder)), patch(
                    "slicer_worker.engine_registry.ACTIVE_MANIFEST", manifest), patch.dict(
                    "os.environ", {"SLICER_WORKER_TOKEN": "t"*40}):
                self.assertIn("anycubicslicernext", configured_engines())
                native.write_bytes(b"\x7fELFreplaced-without-wrapper-modification")
                self.assertNotIn("anycubicslicernext", configured_engines())

    def test_matching_vendor_executable_and_launcher_are_accepted(self):
        with TemporaryDirectory() as folder:
            root, binary, wrapper, data = self.make_staged(folder)
            self.assertTrue(verify_anycubic_native_elf(
                folder, "2.0.0.7", wrapper, digest_file=digest_file))

    def test_replaced_elf_cannot_reuse_unchanged_launcher_checksum(self):
        with TemporaryDirectory() as folder:
            root, binary, wrapper, data = self.make_staged(folder)
            wrapper_hash = hashlib.sha256(wrapper.read_bytes()).hexdigest()
            binary.write_bytes(b"\x7fELFtampered-but-still-executable")
            self.assertEqual(
                wrapper_hash, hashlib.sha256(wrapper.read_bytes()).hexdigest())
            self.assertFalse(verify_anycubic_native_elf(
                folder, "2.0.0.7", wrapper, digest_file=digest_file))

    def test_invalid_provenance_path_and_version_fail_closed(self):
        with TemporaryDirectory() as folder:
            root, binary, wrapper, data = self.make_staged(folder)
            self.assertFalse(verify_anycubic_native_elf(
                folder, "2.0.0.8", wrapper, digest_file=digest_file))
            self.assertFalse(verify_anycubic_native_elf(
                folder, "../../bin", wrapper, digest_file=digest_file))
            origin = root / "anycubic-origin.json"
            for mutation in (
                {"source": "community-image"},
                {"application_version": "2.0.0.8"},
                {"native_elf_sha256": "f"*64},
                {"package_sha256": "not-a-digest"},
            ):
                with self.subTest(mutation=mutation):
                    origin.write_text(json.dumps({**data, **mutation}))
                    self.assertFalse(verify_anycubic_native_elf(
                        folder, "2.0.0.7", wrapper, digest_file=digest_file))
            origin.unlink()
            origin.symlink_to("/etc/passwd")
            self.assertFalse(verify_anycubic_native_elf(
                folder, "2.0.0.7", wrapper, digest_file=digest_file))

    def test_vendor_executable_symlink_escape_is_rejected(self):
        with TemporaryDirectory() as folder:
            root, binary, wrapper, data = self.make_staged(folder)
            external = Path(folder) / "external"
            external.write_bytes(binary.read_bytes())
            binary.unlink()
            binary.symlink_to(external)
            self.assertFalse(verify_anycubic_native_elf(
                folder, "2.0.0.7", wrapper, digest_file=digest_file))

    def test_reviewed_community_payload_bound_to_archive_and_files(self):
        from slicer_worker.anycubic_community_inspection import inspect_tree, native_manifest_sha256
        with TemporaryDirectory() as folder:
            root, binary, wrapper, data = self.make_staged(folder)
            runtime = root / "runtime"
            for path in ("lib", "resources/profiles"):
                (runtime / path).mkdir(parents=True)
            (runtime / "resources/build-version.txt").write_text("2.0.0.7")
            import struct
            original_native = bytearray(64)
            original_native[:7] = b"\x7fELF\x02\x01\x01"
            struct.pack_into("<H", original_native, 18, 62)
            binary.write_bytes(original_native)
            digest = "df56cbca6ff6a2b7c148b03e717e345ec2744285e4b841d7afc83ce8344ab5bf"
            data = {
                "source": "community-anycubic-appimage",
                "provider": "MineTech13/anycubic-slicer-next",
                "application_version": "2.0.0.7",
                "native_elf_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
                "archive_sha256": digest, "archive_size": 144144888,
                "payload_manifest_sha256": native_manifest_sha256(
                    inspect_tree(runtime, "2.0.0.7")["files"]),
            }
            (root / "anycubic-origin.json").write_text(json.dumps(data))
            with patch.dict("slicer_worker.anycubic_community_policy.REVIEWED_NATIVE_ELF",
                            {("MineTech13/anycubic-slicer-next", "2.0.0.7"):
                             data["native_elf_sha256"]}):
                self.assertTrue(verify_anycubic_native_elf(
                    folder, "2.0.0.7", wrapper, digest_file=digest_file))
                (runtime / "lib/extra.so").write_bytes(b"replaced")
                self.assertFalse(verify_anycubic_native_elf(
                    folder, "2.0.0.7", wrapper, digest_file=digest_file))
                (runtime / "lib/extra.so").unlink()
                (root / "anycubic-origin.json").write_text(json.dumps({
                    **data, "archive_sha256": "a"*64}))
                self.assertFalse(verify_anycubic_native_elf(
                    folder, "2.0.0.7", wrapper, digest_file=digest_file))
