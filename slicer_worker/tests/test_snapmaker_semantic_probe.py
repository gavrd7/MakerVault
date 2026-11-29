"""Snapmaker semantic surface G-code comparison must ignore metadata-only changes."""
import unittest

from slicer_worker.snapmaker_semantic_probe import (motion_summary,
    native_semantic_spatial_evidence, native_support_spatial_evidence)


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


    def test_native_u1_support_requires_positive_e_in_painted_region(self):
        lines = ["G90", "M82", "G92 E0", ";FEATURE: Support", "G0 X120 Y110 Z10"]
        for index in range(1, 31):
            lines.append(f"G1 X{120 + index*.2:.2f} Y110 Z10 E{index*.15:.3f}")
        report = native_support_spatial_evidence(("\n".join(lines)+"\n").encode())
        self.assertGreaterEqual(report["painted_right_support_e_moves"], 25)
        self.assertEqual(report["plain_left_support_e_moves"], 0)

    def test_native_u1_seam_and_fuzzy_evidence_excludes_unpainted_back(self):
        lines = ["G90", "M82", "G92 E0", ";FEATURE: Outer wall",
                 "G0 X100 Y100 Z10"]
        for index in range(1, 31):
            lines.append(f"G1 X{100+index*.25:.2f} Y100 Z10 E{index*.15:.3f}")
        report = native_semantic_spatial_evidence(("\n".join(lines)+"\n").encode())
        self.assertGreaterEqual(report["front_short_outer_e"], 25)
        self.assertEqual(report["back_short_outer_e"], 0)
        self.assertEqual(report["sampled_outer_layers"], 1)


    def test_other_native_seam_face_classifier_requires_real_first_external_e(self):
        from slicer_worker.snapmaker_semantic_probe import _native_cube_seam_starts
        for direction, (x,y) in {
            "front":(110,100.2),"back":(110,119.8),
            "left":(100.2,110),"right":(119.8,110),
        }.items():
            with self.subTest(direction=direction):
                rows=["G90","M82","G92 E0",";FEATURE: Outer wall"]
                for n in range(45):
                    rows.extend((
                        f"G0 X{x:.2f} Y{y:.2f} Z{2+n*.2:.3f}",
                        f"G1 X{x+.05:.2f} Y{y+.05:.2f} E{(n+1)*.2:.3f}",
                    ))
                audit=_native_cube_seam_starts(("\n".join(rows)+"\n").encode())
                self.assertEqual(audit["layers"],45)
                self.assertEqual(audit[direction],45)
                travel=("\n".join(rows)+"\n").replace("G1 X","G0 X").encode()
                self.assertEqual(_native_cube_seam_starts(travel)["layers"],0)


if __name__ == "__main__":
    unittest.main()
