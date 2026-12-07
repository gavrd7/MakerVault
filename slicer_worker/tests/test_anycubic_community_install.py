import hashlib
import json
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import subprocess

from slicer_worker.anycubic_community_policy import (
    REVIEWED_ARCHIVES, eligible_community_candidates,
)
from slicer_worker.anycubic_community_distribution import community_candidates


class ReviewedCommunityInstallerTests(unittest.TestCase):
    def release(self):
        provider, version = "MineTech13/anycubic-slicer-next", "2.0.0.7"
        digest, size = REVIEWED_ARCHIVES[(provider, version)]
        name = f"AnycubicSlicer-{version}-x86_64.AppImage"
        tag = "v" + version
        return eligible_community_candidates(community_candidates(provider, [{
            "tag_name": tag, "draft": False, "prerelease": False,
            "assets": [{
                "name": name, "digest": "sha256:" + digest,
                "size": size, "browser_download_url":
                    f"https://github.com/{provider}/releases/download/{tag}/{name}",
            }],
        }]))[0]

    def test_dispatches_only_community_release_to_community_installer(self):
        from slicer_worker.engine_installer_service import _install
        with patch("slicer_worker.engine_installer_service._install_community_anycubic") as community, patch(
                "slicer_worker.engine_installer_service._install_official_anycubic") as official:
            row = self.release()
            _install("operation", row)
            community.assert_called_once_with("operation", row)
            official.assert_not_called()

    def test_invalid_release_fails_before_network_or_store_mutation(self):
        from slicer_worker.engine_installer_service import _install_community_anycubic
        with TemporaryDirectory() as tmp, patch(
                "slicer_worker.engine_installer_service.STORE", Path(tmp)), patch(
                "slicer_worker.engine_installer_service._download") as download:
            row = {**self.release(), "bundle_sha256": "e"*64}
            _install_community_anycubic("missing", row)
            download.assert_not_called()
            self.assertFalse((Path(tmp) / "versions/anycubicslicernext").exists())

    def test_first_reviewed_community_install_stages_source_bound_candidate(self):
        import struct
        from slicer_worker.anycubic_community_inspection import (
            inspect_tree, native_manifest_sha256,
        )
        from slicer_worker.engine_installer_service import _install_community_anycubic
        from slicer_worker.engine_compatibility_qualification import read_qualification
        with TemporaryDirectory() as tmp:
            store = Path(tmp)
            (store / "versions").mkdir()
            row = self.release()
            saved = []
            elf = bytearray(64)
            elf[:7] = b"\x7fELF\x02\x01\x01"
            struct.pack_into("<H", elf, 18, 62)
            digest = hashlib.sha256(elf).hexdigest()

            def download(release, path, progress):
                path.write_bytes(b"preverified-by-transport")
                progress(60)

            def stage(archive, target, **identity):
                target.mkdir()
                for name in ("bin", "lib", "resources/profiles"):
                    (target / name).mkdir(parents=True)
                (target / "bin/AnycubicSlicerNext").write_bytes(elf)
                (target / "bin/AnycubicSlicerNext").chmod(0o755)
                (target / "resources/build-version.txt").write_text("2.0.0.7")
                launcher = target / "AppRun"
                launcher.write_text("#!/bin/sh\nexit 0\n")
                launcher.chmod(0o555)
                files = inspect_tree(target, "2.0.0.7")["files"]
                return {"application_version": "2.0.0.7",
                        "archive_sha256": row["bundle_sha256"],
                        "native_elf_sha256": digest,
                        "launcher_sha256": hashlib.sha256(launcher.read_bytes()).hexdigest(),
                        "payload_manifest_sha256": native_manifest_sha256(files),
                        "staged_files": files}

            def cli_in_disposable_workdir(command, **kwargs):
                work = kwargs["cwd"]
                self.assertEqual(work.name, ".startup-probe")
                self.assertNotIn("runtime", work.parts)
                (work / "result.json").write_text('{"status": "completed"}')
                return subprocess.CompletedProcess(command, 0)

            with (patch("slicer_worker.engine_installer_service.STORE", store),
                  patch("slicer_worker.engine_installer_service._download", side_effect=download),
                  patch("slicer_worker.engine_installer_service.stage_community_candidate",
                        side_effect=stage),
                  patch("slicer_worker.engine_installer_service.subprocess.run",
                        side_effect=cli_in_disposable_workdir),
                  patch("slicer_worker.engine_installer_service._manifest",
                        return_value={"schema_version": 1, "engines": {}}),
                  patch("slicer_worker.engine_installer_service._write",
                        side_effect=lambda root, record: saved.append(record)),
                  patch("slicer_worker.engine_installer_service._write_operation"),
                  patch.dict("slicer_worker.anycubic_community_policy.REVIEWED_NATIVE_ELF",
                             {("MineTech13/anycubic-slicer-next", "2.0.0.7"): digest}),
                  patch("slicer_worker.engine_installer_service.reviewed_community_offline_receipt",
                        return_value=None)):
                _install_community_anycubic("synthetic-first", row)
            target = store / "versions/anycubicslicernext/2.0.0.7"
            self.assertTrue((target / "runtime/AppRun").is_file())
            self.assertFalse((target / "result.json").exists())
            self.assertFalse((target / "runtime/result.json").exists())
            self.assertFalse((target / ".startup-probe").exists())
            provenance = json.loads((target / "anycubic-origin.json").read_text())
            self.assertEqual(provenance["source"], "community-anycubic-appimage")
            self.assertEqual(provenance["native_elf_sha256"], digest)
            self.assertEqual(saved[0]["engines"]["anycubicslicernext"]["version"], "2.0.0.7")
            receipt = read_qualification(store, "anycubicslicernext", "2.0.0.7",
                                         saved[0]["engines"]["anycubicslicernext"]["binary_sha256"])
            self.assertEqual(receipt["features"]["colour_painting"], "not_tested")
            self.assertEqual(receipt["features"]["printer_submission"], "not_tested")
