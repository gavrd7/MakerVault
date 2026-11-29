"""Guard 24 heterogeneous U1 source footprints against missing deposition."""
import unittest

from slicer_worker.runner import WorkerError
from slicer_worker.snapmaker_mixed_bed_probe import verify_native_mixed_bed, POSITIONS


class SnapmakerMixedBedTests(unittest.TestCase):
    def test_builder_preserves_independent_mixed_source_geometry(self):
        self.assertEqual(len(POSITIONS),24)
        try:
            import defusedxml  # noqa: F401 - required by the backend 3MF builder
        except ImportError:
            self.skipTest("Backend-only 3MF dependencies are not installed in isolated worker units.")
        from scripts.build_snapmaker_mixed_plate_fixture import build_fixture
        from slicer_worker.three_mf_validation import validate_worker_3mf
        self.assertTrue(validate_worker_3mf(build_fixture()))

    def _gcode(self, *, missing=None):
        lines=["G90","M82","G92 E0"]
        e=0.
        for index,(dx,dy) in enumerate(POSITIONS):
            if index==missing:
                continue
            x,y=110+dx,110+dy
            lines.append(f"G0 X{x} Y{y} Z1")
            for n in range(25):
                e+=.1
                lines.append(f"G1 X{x+n*.1:.3f} Y{y:.3f} E{e:.3f}")
        return ("\n".join(lines)+"\n").encode()

    def test_all_placed_models_need_real_moving_extrusion(self):
        evidence=verify_native_mixed_bed(self._gcode())
        self.assertEqual(evidence["source_objects"],24)
        self.assertTrue(all(c>=20 for c in evidence["positive_e_moves_per_source"]))
        with self.assertRaisesRegex(WorkerError,"omitted"):
            verify_native_mixed_bed(self._gcode(missing=3))

    def test_non_extruding_paths_cannot_fake_a_complete_plate(self):
        fake=self._gcode().replace(b"G1 X",b"G0 X")
        with self.assertRaisesRegex(WorkerError,"omitted"):
            verify_native_mixed_bed(fake)
