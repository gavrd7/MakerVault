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
