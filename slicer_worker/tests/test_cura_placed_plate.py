"""Prepared models preserve Cura XY origin while retaining signed bed checks."""
import json
from pathlib import Path
import struct
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch

from slicer_worker.cura_placed_plate import CuraPlate, native_placed_stl, signed_cura_plate
from slicer_worker.runner import WorkerError


def solid_facet(x, y, z, height):
    values = (0., 0., 1., x, y, z, x + 5, y, z, x, y + 5, z + height, 0)
    return bytes(80) + struct.pack("<I12fH", 1, *values)


class CuraPlacedModelTests(unittest.TestCase):
    def setUp(self):
        self.plate = CuraPlate(200, 220, 250, False, ((0, 0, 200, 10),))

    def test_corner_space_translates_to_cura_input_space(self):
        for centre in (False, True):
            plate = CuraPlate(200, 220, 250, centre, ())
            placed, faces = native_placed_stl(plate, solid_facet(30, 60, 0, 15))
            self.assertEqual(faces, 1)
            row = struct.unpack_from("<12fH", placed, 84)
            self.assertEqual(row[3:6], (-70, -50, 0))
            self.assertEqual(row[9:12], (-70, -45, 15))

    def test_bed_height_clipping_elevation_and_aggregate_budget(self):
        for raw in (solid_facet(199, 60, 0, 15), solid_facet(30, 60, 0, 255),
                    solid_facet(30, 5, 0, 15), solid_facet(30, 60, 20, 15),
                    solid_facet(float("nan"), 60, 0, 15)):
            with self.assertRaises(WorkerError):
                native_placed_stl(self.plate, raw)
        with self.assertRaises(WorkerError):
            native_placed_stl(self.plate, solid_facet(30, 60, 0, 15), remaining_faces=0)

    @patch("slicer_worker.cura_placed_plate.read_cura_resource_manifest", return_value={})
    @patch("slicer_worker.cura_placed_plate._lineage")
    def test_only_signed_single_tool_rectangular_static_bed_is_admitted(self, ancestry, manifest):
        def defn(shape, trains):
            return json.dumps({
                "version": 2, "name": "fixture", "metadata": {"visible": True, "machine_extruder_trains": trains},
                "settings": {key: {"default_value": value} for key, value in (
                    ("machine_shape", shape), ("machine_width", 200), ("machine_depth", 220),
                    ("machine_height", 250), ("machine_center_is_zero", False),
                    ("machine_disallowed_areas", [[[-100, -110], [100, -110], [100, -100], [-100, -100]]]),
                    ("nozzle_disallowed_areas", []),)},
            }).encode()
        for shape, trains in (("elliptic", {"0":"e0"}), ("rectangular", {"0":"e0", "1":"e1"})):
            ancestry.return_value = {"fixture": defn(shape, trains)}
            with self.assertRaises(WorkerError):
                signed_cura_plate(Path("/native/5.14.0"), "5.14.0", "fixture")
        ancestry.return_value = {"fixture": defn("rectangular", {"0":"e0"})}
        actual = signed_cura_plate(Path("/native/5.14.0"), "5.14.0", "fixture")
        self.assertEqual(actual, self.plate)

    def test_public_exclusions_match_visible_worker_limits(self):
        plate = CuraPlate(200, 220, 250, True, ((-5, 209, 25, 226), (185, -5, 204, 32),
                                              (-20, -20, -10, -10)))
        self.assertEqual(plate.public()["exclusion_rects_mm"], [[0, 209, 25, 220], [185, 0, 200, 32]])
        with self.assertRaisesRegex(WorkerError, "exclusion zone"):
            native_placed_stl(plate, solid_facet(5, 211, 0, 10))
        self.assertNotIn("exclusion_rects_mm", CuraPlate(200, 220, 250, False, ()).public())

    def test_tower_reserves_signed_base_and_converts_its_anchor(self):
        from slicer_worker.cura_placed_plate import CuraTowerPlacementError, native_prime_tower

        plate = CuraPlate(330, 240, 300, False, ((70, 90, 110, 130),), 2,
                         ((0, 0), (22, 0)), True)
        self.assertEqual(plate.public()["tower_width_mm"], 40)
        bounds = [(210, 130, 230, 140)]
        self.assertEqual(native_prime_tower(plate, {"x": 140, "y": 90}, bounds),
                         ((170, 100), (140, 90, 180, 130)))
        for x, y in ((3, 90), (293, 90), (70, 90), (170, 100)):
            with self.subTest(x=x, y=y), self.assertRaises(CuraTowerPlacementError):
                native_prime_tower(plate, {"x": x, "y": y}, bounds)
        self.assertNotIn("tower_width_mm", self.plate.public())
        with self.assertRaises(CuraTowerPlacementError):
            native_prime_tower(self.plate, {"x": 140, "y": 90}, bounds)

    def test_reviewed_dual_printers_do_not_transfer_between_receipts_or_versions(self):
        import hashlib
        from slicer_worker.cura_placed_plate import _qualified_tool_count

        size_identity = "988a2a67cce7ee7b9b9a843aad65ec4754d2ceb0a72e70eeaf884b995b75990f"
        raw = json.dumps({"appimage_sha256": size_identity}).encode()
        receipt = hashlib.sha256(raw).hexdigest()
        trains = {"0": "left", "1": "right"}
        with TemporaryDirectory() as tmp:
            evidence = Path(tmp) / "source-receipt.json"
            evidence.write_bytes(raw)
            for model in ("ultimaker_s3", "ultimaker_s5", "ultimaker_s7", "ultimaker_s8", "ultimaker3", "ultimaker3_extended"):
                self.assertEqual(_qualified_tool_count(tmp, "5.14.0", model, receipt, trains), 2)
            for version, model, digest in (("5.15.0", "ultimaker_s5", receipt),
                                          ("5.14.0", "ultimaker_factor4", receipt),
                                          ("5.14.0", "ultimaker_s3", "e"*64)):
                with self.assertRaises(WorkerError):
                    _qualified_tool_count(tmp, version, model, digest, trains)
            altered = b'{"appimage_sha256":"' + b'f' * 64 + b'"}'
            evidence.write_bytes(altered)
            with self.assertRaises(WorkerError):
                _qualified_tool_count(tmp, "5.14.0", "ultimaker_s7", hashlib.sha256(altered).hexdigest(), trains)
