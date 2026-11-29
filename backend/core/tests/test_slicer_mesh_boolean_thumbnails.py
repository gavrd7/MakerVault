"""Geometry regressions for shared native-negative thumbnail rasterisation."""
from io import BytesIO
from unittest import TestCase

from PIL import Image

from core.slicer_mesh_boolean_thumbnails import render_boolean_mesh_thumbnails
from core.slicer_mesh_thumbnails import render_mesh_thumbnails


def cube(x0, x1, y0, y1, z0, z1):
    points = [(x, y, z) for z in (z0, z1)
              for y in (y0, y1) for x in (x0, x1)]
    faces = ((0, 2, 1), (1, 2, 3), (4, 5, 6), (5, 7, 6),
             (0, 1, 4), (1, 5, 4), (2, 6, 3), (3, 6, 7),
             (0, 4, 2), (2, 4, 6), (1, 3, 5), (3, 7, 5))
    return [tuple(points[j] for j in face) for face in faces]


def png(image):
    with Image.open(BytesIO(image)) as im:
        return im.convert("RGBA").copy()


class NegativeVolumeThumbnailTests(TestCase):
    def test_full_boolean_cutter_cannot_leave_fabricated_surface(self):
        model = cube(-5, 5, -5, 5, 0, 10)
        cutter = cube(-6, 6, -6, 6, -1, 11)
        result = render_boolean_mesh_thumbnails(
            [model], [(250, 221, 77)], [(cutter, None)])
        self.assertEqual(set(result), {96, 300})
        self.assertEqual(png(result[96]).getchannel("A").getextrema(), (0, 0))

    def test_partial_cut_removes_solid_pixels_without_deleting_plate(self):
        model = cube(-5, 5, -5, 5, 0, 10)
        cutter = cube(-6, 0, -6, 6, -1, 11)
        plain = png(render_mesh_thumbnails([model], [(250, 221, 77)])[96])
        cut = png(render_boolean_mesh_thumbnails(
            [model], [(250, 221, 77)], [(cutter, None)])[96])
        base_area = sum(a > 0 for a in plain.getchannel("A").getdata())
        cut_area = sum(a > 0 for a in cut.getchannel("A").getdata())
        self.assertGreater(cut_area, 0)
        self.assertLess(cut_area, base_area)

    def test_independent_cutter_affects_models_on_both_sides(self):
        left = cube(-15, -7, -4, 4, 0, 8)
        right = cube(7, 15, -4, 4, 0, 8)
        cutter = cube(-16, -6, -5, 5, -1, 9)
        image = render_boolean_mesh_thumbnails(
            [left, right], [(250,221,77), (124,125,126)],
            [(cutter, None)])
        self.assertGreater(png(image[96]).getchannel("A").getextrema()[1], 0)

    def test_open_negative_volume_is_not_rendered_as_closed_solid(self):
        model = cube(-5, 5, -5, 5, 0, 10)
        cutter = [cube(-2, 2, -2, 2, -1, 11)[0]]
        image = render_boolean_mesh_thumbnails(
            [model], [(250,221,77)], [(cutter, None)])
        self.assertEqual(image, {})

    def test_nonintersecting_cutter_does_not_create_triangle_seams(self):
        model = cube(-5, 5, -5, 5, 0, 10)
        far_cutter = cube(50, 60, 50, 60, 0, 10)
        baseline = png(render_mesh_thumbnails([model], [(250,221,77)])[96])
        boolean = png(render_boolean_mesh_thumbnails(
            [model], [(250,221,77)], [(far_cutter,None)])[96])
        # Both renderers use the exact same camera and raster boundaries.
        a = baseline.getchannel("A").tobytes()
        b = boolean.getchannel("A").tobytes()
        differences = sum(abs(x-y) > 3 for x,y in zip(a,b))
        self.assertLessEqual(differences, max(10,len(a)//1000))
