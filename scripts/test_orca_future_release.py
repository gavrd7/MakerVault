import hashlib
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from orca_future_release import asset_names, digest, load, manifest, relative, verify_bundle, write_checksums


class FutureReleaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.release = "9.8.7-mv2"
        self.tooling = "b" * 40
        self.data = {"release": self.release, "upstream": "a" * 40,
                     "patch": "scripts/orca-release-manifests/test.patch",
                     "patch_sha256": hashlib.sha256(b"patch").hexdigest(),
                     "sources": [{"name": "dep.tar.gz", "url": "https://example.org/dep.tar.gz",
                                  "sha256": hashlib.sha256(b"source").hexdigest(),
                                  "provenance": "fixture"}],
                     "review_requirements": ["Review the linked dependencies."]}
        self.config = self.root / "manifest.json"
        self.save()

    def save(self):
        self.config.write_text(json.dumps(self.data))

    def test_version_identity(self):
        self.assertEqual(manifest(self.config, self.release), self.data)
        self.assertEqual(asset_names(self.release), ("OrcaSlicer_Linux_V9.8.7_MakerVault.AppImage", "orca-9.8.7-mv2-source.tar.gz"))
        for version in ("../../test", "9.8.7", "9.8.7-mv0", "9.8.7-mv1;echo"):
            with self.assertRaises(ValueError):
                asset_names(version)
            with self.assertRaises(ValueError):
                load(self.root, version)

    def test_manifest_refuses_unpinned_or_unsafe_sources(self):
        for field, value in (("sha256", "latest"), ("url", "http://example.org/source"),
                             ("url", "https://name:pass@example.org/source"), ("name", "../source")):
            original = self.data["sources"][0][field]
            self.data["sources"][0][field] = value
            self.save()
            with self.assertRaises(ValueError):
                manifest(self.config, self.release)
            self.data["sources"][0][field] = original

    def test_paths(self):
        for path in ("../a", "/a", "a/../b", "a//b", ".", "a\\b"):
            with self.assertRaises(ValueError):
                relative(path)

    def bundle(self, *, wrong_identity=False, extra=None, omit=None):
        bundle = self.root / "bundle"
        bundle.mkdir(exist_ok=True)
        binary, archive = asset_names(self.release)
        (bundle / binary).write_bytes(b"\x7fELFfixture")
        identity = {"release": self.release, "upstream": self.data["upstream"],
                    "tooling": self.tooling, "binary_sha256": digest(bundle / binary)}
        if wrong_identity:
            identity["binary_sha256"] = "0" * 64
        names = ("patched-source.tar.gz", "build/tooling-commit.txt", "build/submodule-commits.txt",
                 "build/environment.txt", "build/link-inputs.txt", "build/dependency-inventory.txt",
                 "build/runtime-files.sha256", "build/runtime-elf.txt", "build/build.log",
                 "build/acceptance.log", "build/build-workflow.yml", "build/release-tool.py",
                 "build/build-script.sh", "build/candidate-fixtures.py", "build/candidate-probe.py",
                 "build/fixture-models.py", "build/probe-wrapper.py", "build/Dockerfile.bundle",
                 "build/captured-dependency-sources.tar.gz", "build/dependency-source-paths.txt",
                 "build/notices.tar.gz", "build/REVIEW_REQUIRED.txt", "build/applied.patch",
                 "build/link-configuration.tar.gz")
        contents = {name: b"fixture" for name in names}
        contents.update({"build/identity.json": json.dumps(identity).encode(),
                         "build/manifest.json": json.dumps(self.data).encode(),
                         "build/makervault.patch": b"patch", "external-sources/dep.tar.gz": b"source"})
        if omit:
            del contents[omit]
        with tarfile.open(bundle / archive, "w:gz") as tar:
            for name, value in list(contents.items()) + ([extra] if extra else []):
                info = tarfile.TarInfo(name)
                info.size = len(value)
                tar.addfile(info, io.BytesIO(value))
        write_checksums(bundle, (binary, archive))
        return bundle

    def verify(self, bundle, *args):
        with patch("orca_future_release.load", return_value=self.data):
            return verify_bundle(bundle, self.release, self.tooling, *args)

    def test_bundle_and_approved_hashes(self):
        bundle = self.bundle()
        binary, archive = asset_names(self.release)
        self.assertEqual(self.verify(bundle, digest(bundle / binary), digest(bundle / archive))[binary], digest(bundle / binary))
        with self.assertRaises(ValueError):
            self.verify(bundle, "0" * 64, digest(bundle / archive))
        (bundle / binary).write_bytes(b"\x7fELFchanged")
        with self.assertRaises(ValueError):
            self.verify(bundle)

    def test_missing_evidence_and_bad_identity(self):
        for kwargs in ({"wrong_identity": True}, {"omit": "build/runtime-elf.txt"},
                       {"extra": ("../escape", b"bad")}, {"extra": ("build/manifest.json", b"duplicate")}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.verify(self.bundle(**kwargs))


if __name__ == "__main__":
    unittest.main()
