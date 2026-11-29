"""Snapmaker semantic surface G-code comparison must ignore metadata-only changes."""
import unittest

from slicer_worker.snapmaker_semantic_probe import motion_summary


class SnapmakerSemanticMotionTests(unittest.TestCase):
    def test_identical_paths_with_different_comments_do_not_count_as_effect(self):
        base = ("\n".join(f"G1 X{i} Y{i} E{i} ; FEATURE: Outer wall"
                          for i in range(65)) + "\n").encode()
        annotated = ("\n".join(f"G1 X{i} Y{i} E{i} ; PAINTED"
                               for i in range(65)) + "\n").encode()
        self.assertEqual(motion_summary(base), motion_summary(annotated))

    def test_real_trajectory_change_changes_motion_digest(self):
        base = ("\n".join(f"G1 X{i} Y{i} E{i}" for i in range(65)) + "\n").encode()
        shifted = ("\n".join(f"G1 X{i+1} Y{i} E{i}"
                             for i in range(65)) + "\n").encode()
        self.assertNotEqual(
            motion_summary(base)["motion_sha256"],
            motion_summary(shifted)["motion_sha256"])


if __name__ == "__main__":
    unittest.main()
