import tempfile
import unittest
import zipfile
from pathlib import Path
from scripts.prusa3_source_review import records, scan_notices, read_evidence


class Prusa3SourceReviewTests(unittest.TestCase):
    def test_deduplicate_exact_source_and_respect_architecture(self):
        row={"type":"file","url":"https://example.invalid/foo.tar.gz","sha256":"a"*64}
        document={"modules":[{"name":"a","sources":[row,{"type":"patch","path":"a.patch"}]},
                    {"name":"b","sources":[row, {**row,"url":"https://example.invalid/arm.tar.gz",
                    "only-arches":["aarch64"]}]}]}
        remote,local=records(document,app=True)
        self.assertEqual(len(remote),1)
        self.assertEqual(remote[0]["modules"],["a","b"])
        self.assertEqual(local,[{"module":"a","type":"patch","path":"a.patch"}])

    def test_no_unpinned_or_non_https_source_identity(self):
        for row in ({"type":"git","url":"https://example.invalid/repo","commit":"master"},
                    {"type":"archive","url":"http://example.invalid/tar","sha256":"a"*64},
                    {"type":"file","url":"https://user:secret@example.invalid/a","sha256":"a"*64}):
            with self.assertRaises(ValueError):
                records({"modules":[{"name":"bad","sources":[row]}]})

    def test_archive_notices_only_no_extract(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"source.zip"
            with zipfile.ZipFile(p,"w") as z:
                z.writestr("src/LICENSE","license text")
                z.writestr("../NOTICE","not a valid notice path")
                z.writestr("src/code.cpp","source")
            notices=scan_notices(p)
            self.assertEqual([n["path"] for n in notices],["src/LICENSE"])
            self.assertFalse((Path(t).parent/"NOTICE").exists())

    def test_other_manifest_artifact_is_rejected(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"evidence.zip"
            with zipfile.ZipFile(p,"w") as z:
                z.writestr("app-manifest.json","{}")
                z.writestr("runtime-manifest.json","{}")
            with self.assertRaises(ValueError):
                read_evidence(p)
