import hashlib
from pathlib import Path
import tempfile
import unittest
import zipfile
from scripts.prusa3_companion_review import notice_payloads

class CompanionReviewTests(unittest.TestCase):
    def test_exact_notice_bytes_and_drift_rejection(self):
        with tempfile.TemporaryDirectory() as d:
            source=Path(d)/"source.zip"
            with zipfile.ZipFile(source,"w") as archive:
                archive.writestr("src/LICENSE",b"notice")
            row={"type":"file","url":"https://example.invalid/source.zip","notices":[{"path":"src/LICENSE","sha256":hashlib.sha256(b"notice").hexdigest()}]}
            self.assertEqual(notice_payloads(source,row)["src/LICENSE"][1],b"notice")
            row["notices"][0]["sha256"]="a"*64
            with self.assertRaises(ValueError):notice_payloads(source,row)
