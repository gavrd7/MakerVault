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

    def test_prusa_negative_geometry_uses_shared_boolean_renderer(self):
        from unittest.mock import patch
        from scripts.prusa_real_binary_smoke import cube_stl
        from scripts.prusa_native_colour_composition_smoke import primitive
        from core.slicer_mesh_thumbnails import prepared_plate_thumbnails
        item={"asset_id":"model","x_mm":0,"y_mm":0,"z_mm":0,
              "rotation_deg":0,"scale_percent":100,
              "modifier_volumes":[primitive("negative",0)]}
        with patch("core.slicer_mesh_boolean_thumbnails.render_boolean_mesh_thumbnails",
                   return_value={96:b"small",300:b"large"}) as boolean:
            result=prepared_plate_thumbnails(
                [(item,cube_stl())],("#FADD4D",),model_tools=[0])
        self.assertEqual(result,{96:b"small",300:b"large"})
        self.assertEqual(len(boolean.call_args.args[0]),1)
        self.assertEqual(len(boolean.call_args.args[2]),1)

    def test_prusa_painted_v2_facets_use_shared_logical_tool_palette(self):
        from unittest.mock import patch
        from core.slicer_mesh_thumbnails import prepared_plate_thumbnails
        left=((0.,0.,0.),(1.,0.,0.),(0.,1.,0.))
        right=((3.,0.,0.),(4.,0.,0.),(3.,1.,0.))
        palette=[{"color":"#F2754E"} for _ in range(4)]
        valid_paint={"version":2,"signature":"2:verified",
                     "palette":palette,
                     "regions":[{"slot":3,"patches":[
                         {"face":1,"polygon":[list(p) for p in right]}]}]}
        with (patch("core.slicer_mesh.inspect_stl",
                    return_value={"triangles":2,"format":"binary"}),
              patch("core.slicer_plate_3mf._triangles",
                    return_value=iter([left,right])),
              patch("core.slicer_plate_3mf._transform",
                    return_value="1 0 0 0 1 0 0 0 1 0 0 0"),
              patch("core.slicer_colour_painting.validate_colour_paint",
                    return_value=valid_paint),
              patch("core.slicer_mesh_thumbnails.render_mesh_thumbnails",
                    return_value={96:b"small",300:b"large"}) as render):
            result=prepared_plate_thumbnails(
                [({"color":"#F2754E","z_mm":0,"colour_paint":valid_paint},
                  b"private-stl")],
                ("#FADD4D","#7C7D7E"), model_tools=[0],
                paint_tools={3:1})
        self.assertEqual(result,{96:b"small",300:b"large"})
        self.assertEqual(render.call_args.args[1],
                         [(250,221,77),(124,125,126)])
        self.assertEqual([len(group) for group in render.call_args.args[0]],
                         [2,1])

    def test_painted_surface_without_verified_tools_does_not_fake_colour(self):
        from scripts.prusa_generate_mmu_paint import fixture
        from core.slicer_mesh_thumbnails import prepared_plate_thumbnails
        source, _painted, _attrs, paint = fixture(include_paint=True)
        item={"asset_id":"painted","x_mm":0,"y_mm":0,"z_mm":0,
              "rotation_deg":0,"scale_percent":100,
              "colour_paint":paint}
        # A real V2 source with no authenticated native paint-tool index
        # must not display the saved RGB as an assigned physical filament.
        self.assertEqual(prepared_plate_thumbnails(
            [(item,source)],("#FADD4D","#7C7D7E"),
            model_tools=[0],paint_tools={}), {})

    def test_closed_ring_has_actual_open_center_not_triangulated_fill(self):
        def quad(x0,y0,x1,y1):
            a,b,c,d=((x0,y0,0.),(x1,y0,0.),(x1,y1,0.),(x0,y1,0.))
            return [(a,b,c),(a,c,d)]
        # Four mesh strips form a square hole; it is NOT a negative
        # modifier and its empty centre must remain transparent.
        ring=(quad(-6,-6,6,-3)+quad(-6,3,6,6)+
              quad(-6,-3,-3,3)+quad(3,-3,6,3))
        images=render_mesh_thumbnails([ring],[(250,221,77)])
        with Image.open(BytesIO(images[300])) as img:
            self.assertEqual(img.getpixel((150,150))[3],0)
            self.assertGreater(img.getchannel("A").getextrema()[1],0)

    def test_native_thumbnail_is_preserved_and_path_art_is_not_substituted(self):
        commands=b"G90\\nM83\\nG1 X0 Y0 E1\\nG1 X5 Y0 E1\\n"
        unchanged,sizes=add_gcode_thumbnails(
            commands, allow_path_fallback=False)
        self.assertEqual((unchanged,sizes),(commands,()))
        native=(b"; thumbnail begin 96x96 4\\n; dGVz\\n; thumbnail end\\n"
                +commands)
        self.assertEqual(add_gcode_thumbnails(
            native, allow_path_fallback=False),(native,()))
        # Supplying genuinely evaluated triangles still embeds geometry.
        geometry=render_mesh_thumbnails([
            [((0.,0.,0.),(4.,0.,0.),(0.,4.,0.))]],[(250,221,77)])
        out, embedded=add_gcode_thumbnails(
            commands, mesh_pngs=geometry, allow_path_fallback=False)
        self.assertEqual(embedded,(96,300))
        self.assertTrue(out.endswith(commands))
        self.assertEqual(
            [line for line in out.splitlines() if line.startswith(b"G")],
            [line for line in commands.splitlines() if line.startswith(b"G")])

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
