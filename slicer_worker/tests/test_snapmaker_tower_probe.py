"""Bounded positive-E tower placement auditor regression tests."""
import unittest

from slicer_worker.runner import WorkerError
from slicer_worker.snapmaker_tower_probe import tower_extrusion_bounds


class SnapmakerTowerPlacementAuditTests(unittest.TestCase):
    @staticmethod
    def fixture():
        lines = [
            "G90", "M82", "G92 E0",
            "; FEATURE: Prime tower",
        ]
        for i in range(24):
            lines.append(f"G1 X{15 + i * .1:.3f} Y{20 + i * .1:.3f} E{(i + 1) * .12:.3f}")
        lines.extend([
            "; FEATURE: Outer wall",
            "G1 X110 Y110 E1000",
        ])
        return ("\n".join(lines) + "\n").encode()

    def test_only_native_positive_extrusion_tower_bounds_are_counted(self):
        report = tower_extrusion_bounds(self.fixture())
        self.assertEqual(report["count"], 24)
        self.assertAlmostEqual(report["positive_e_mm"], 2.88, places=2)
        self.assertGreater(report["bounds_mm"][0], 14)
        self.assertLess(report["bounds_mm"][2], 20)
        self.assertLess(report["bounds_mm"][3], 24)

    def test_unlabelled_or_non_depositing_paths_cannot_qualify_tower(self):
        raw = b"G90\nM82\n;FEATURE: Outer wall\n" + b"".join(
            f"G1 X{i} Y{i} E{i}\n".encode() for i in range(30))
        with self.assertRaisesRegex(WorkerError, "prime tower"):
            tower_extrusion_bounds(raw)

    def test_relative_e_and_negative_extrusion_are_not_confused(self):
        lines = ["G90", "M83", ";TYPE:Prime tower"]
        lines.extend(f"G1 X{i} Y{i} E{1 if i % 2 == 0 else -1}"
                     for i in range(50))
        report = tower_extrusion_bounds(("\n".join(lines) + "\n").encode())
        self.assertEqual(report["count"], 24)


if __name__ == "__main__":
    unittest.main()
