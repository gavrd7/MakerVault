from io import BytesIO
from unittest import TestCase

from PIL import Image

from core.slicer_mesh_thumbnails import render_mesh_thumbnails, _patch_lies_on_face, prepared_plate_thumbnails
from core.slicer_gcode_thumbnails import add_gcode_thumbnails


class SolidThumbnailTests(TestCase):
    def test_disconnected_geometry_has_transparent_gap(self):
        # Two separated coplanar squares; no triangle can span the opening.
        def square(x):
            a,b,c,d=(x,0,0),(x+1,0,0),(x+1,1,0),(x,1,0)
            return [(a,b,c),(a,c,d)]
        result=render_mesh_thumbnails([square(-5),square(5)],
                                      [(250,221,77),(250,221,77)])
        for size, png in result.items():
            with Image.open(BytesIO(png)) as image:
                self.assertEqual(image.size,(size,size))
                self.assertEqual(image.mode,"RGBA")
                self.assertEqual(image.getpixel((size//2,size//2))[3],0)
                self.assertGreater(image.getchannel("A").getextrema()[1],0)

    def test_mesh_thumbnail_embedding_does_not_change_motion(self):
        triangle=[((0,0,0),(1,0,0),(0,1,0))]
        images=render_mesh_thumbnails([triangle],[(250,221,77)])
        raw=b"G90\nM83\nG1 X10 Y10 E1\n"
        enriched,sizes=add_gcode_thumbnails(raw,mesh_pngs=images)
        self.assertEqual(sizes,(96,300))
        self.assertTrue(enriched.endswith(raw))
        self.assertEqual(add_gcode_thumbnails(enriched,mesh_pngs=images),(enriched,()))

    def test_painted_patch_cannot_cover_an_open_area(self):
        face=((0,0,0),(2,0,0),(0,2,0))
        self.assertTrue(_patch_lies_on_face([(0,0,0),(1,0,0),(0,1,0)],face))
        self.assertFalse(_patch_lies_on_face([(0,0,0),(2,0,0),(2,2,0)],face))
        self.assertFalse(_patch_lies_on_face([(0,0,0),(1,0,0),(0,1,1)],face))

    def test_independent_negative_volume_cannot_render_uncut_mesh(self):
        self.assertEqual(prepared_plate_thumbnails(
            [], ("#FADD4D",), plate_volumes=[{"kind":"negative"}]), {})

    def test_known_model_without_mesh_never_embeds_misleading_lines(self):
        raw = b"G90\\nM83\\nG1 X10 Y10 E1\\nG1 X12 Y10 E1\\n"
        self.assertEqual(add_gcode_thumbnails(raw, allow_path_fallback=False),
                         (raw, ()))

    def test_nearer_surface_occludes_farther_surface_independent_of_order(self):
        # Equal screen-space projection but different camera depth.
        back = [((-5,-5,0), (5,-5,0), (-5,5,0))]
        front = [tuple((x+10,y+10,z+10) for x,y,z in tri) for tri in back]
        image_a = render_mesh_thumbnails(
            [back,front], [(100,20,20),(250,221,77)])[96]
        image_b = render_mesh_thumbnails(
            [front,back], [(250,221,77),(100,20,20)])[96]
        with Image.open(BytesIO(image_a)) as one, Image.open(BytesIO(image_b)) as two:
            self.assertEqual(one.tobytes(),two.tobytes())
            self.assertGreater(one.getpixel((48,48))[0], 120)
