import unittest
from slicer_worker.prusa3_candidate_identity import CandidateReceipt,CandidateIdentityError,VERSION,SOURCE,RECIPE,RUNTIME

class TestCandidateReceipt(unittest.TestCase):
    def test_provenance_is_exact(self):
        row=dict(version=VERSION,source_commit=SOURCE,recipe_commit=RECIPE,runtime_commit=RUNTIME,
                 sdk_commit="1"*64,recipe_patch_sha256="2"*64,binary_sha256="3"*64,loader_sha256="4"*64,
                 archive_sha256="5"*64,archive_size=123)
        self.assertEqual(CandidateReceipt.parse(row).archive_size,123)
        for change in ({"version":"3.0.0"},{"source_commit":"0"*40},{"archive_size":True},
                       {"archive_sha256":"bad"},{"extra":"unexpected"}):
            with self.assertRaises(CandidateIdentityError):
                CandidateReceipt.parse({**row,**change})
        with self.assertRaises(CandidateIdentityError):
            CandidateReceipt.parse(row).verify_archive("/not-read",approved_digest="0"*64)
