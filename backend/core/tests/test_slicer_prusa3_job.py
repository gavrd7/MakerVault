import hashlib
from copy import deepcopy
from io import BytesIO
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from core.slicer_prusa3_job import (
    validate_stock_plate, audit_centred_stock_walls, read_stock_reference, validate_stock_job,
)
from core.slicer_prusa3_stock import (
    VERSION, BINARY_SHA256, SOURCE, descriptor, encode_descriptor, source_scope,
)


def stock_rows():
    return [{"asset_id":"mesh","instance_id":"instance","x_mm":0,"y_mm":0,
             "rotation_deg":0,"scale_percent":100,"z_mm":0,"color":"#ffffff"}]


class Prusa3StockJobTests(TestCase):
    def test_only_untouched_one_model_and_matching_canonical_plate(self):
        rows=stock_rows()
        settings={"plate_objects":rows,"plates":[{"id":"plate-1","name":"Plate 1",
                    "objects":rows,"volumes":[]}],"active_plate_id":"plate-1","plate_volumes":[]}
        validate_stock_plate(settings,"mesh")
        validate_stock_plate({"workflow":"quick"},"mesh")
        for delta in ({"multi_material_test":True},{"prime_tower":{"x_mm":1}},{"plate_volumes":[{}]},
                      {"flush_settings":{}},{"active_plate_id":"plate-2"},
                      {"plate_objects":[{**rows[0],"asset_id":"other"}]},
                      {"plate_objects":[{**rows[0],"material_slot":{}}]},
                      {"plate_objects":[{**rows[0],"x_mm":2}]},
                      {"plate_objects":[{**rows[0],"rotation_xyz_deg":[0,1]}]},
                      {"plate_objects":[{**rows[0],"scale_percent":99}]},
                      {"plate_objects":[{**rows[0],"modifier_volumes":[{}]}]},
                      {"plate_objects":[{**rows[0],"paint_asset_id":"private"}]}):
            with self.subTest(delta=delta),self.assertRaises(ValueError):
                validate_stock_plate({**settings,**delta},"mesh")

    def test_profile_owner_digest_and_exact_beta(self):
        raw=encode_descriptor(descriptor("printer","Stock 0.4","Stock 0.4"))
        asset=SimpleNamespace(owner_id=1,file=SimpleNamespace(name="stock.json",
            storage=SimpleNamespace(open=lambda *a:BytesIO(raw))))
        profile=SimpleNamespace(owner_id=1,engine="prusaslicer",engine_version=VERSION,
            kind="printer",name="Stock 0.4",provenance=SOURCE,source_scope=source_scope(descriptor(
            "printer","Stock 0.4","Stock 0.4")),content_sha256=hashlib.sha256(raw).hexdigest(),file_asset=asset)
        self.assertEqual(read_stock_reference(profile,1,"printer",profile.name)["name"],profile.name)
        with self.assertRaises(ValueError):
            read_stock_reference(profile,2,"printer",profile.name)
        profile.content_sha256="0"*64
        with self.assertRaises(ValueError):
            read_stock_reference(profile,1,"printer",profile.name)

    def test_actual_motion_envelope_not_purge(self):
        wall=b"G90\nM83\nG1 X5 Y5 E1\n;TYPE:External perimeter\nG1 X40.2 Y50.2\nG1 X59.8 Y50.2 E1\nG1 X59.8 Y69.8 E1\nG1 X40.2 Y69.8 E1\nG1 X40.2 Y50.2 E1\n"
        audit_centred_stock_walls(wall,[20,20,20],[100,120,200])
        for invalid in (wall.replace(b"X59.8",b"X65.8"),wall.replace(b";TYPE:External perimeter",b";TYPE:Skirt"),
                        wall.replace(b"G90",b"G91"),wall.replace(b"G1 X59.8 Y50.2",b"G2 X59.8 Y50.2")):
            with self.assertRaises(ValueError):
                audit_centred_stock_walls(invalid,[20,20,20],[100,120,200])

    def test_application_admission_requires_exact_binary_ownership_and_stock_profiles(self):
        printer="Stock 0.4"
        refs={"printer":descriptor("printer",printer,printer),
              "filament":descriptor("filament","PLA",printer),
              "process":descriptor("process","0.20mm",printer,"no tool")}
        job=SimpleNamespace(engine="prusaslicer",engine_version=VERSION,output_asset_id=None,
            plate="default",owner_id=1,printer=SimpleNamespace(is_active=True,owner_id=1),
            input_asset=SimpleNamespace(owner_id=1,category="mesh"),input_asset_id="mesh",
            spool_id=None,nozzle_mm="0.4",settings={"plate_objects":stock_rows(),
            "process_overrides":{"wall_loops":3}},**{kind+"_profile":kind for kind in refs},
            **{kind+"_preset":value["name"] for kind,value in refs.items()})
        installed={"prusaslicer":{"version":VERSION,"enabled":True,"verified":True,
            "image_digest":"sha256:"+"f"*64,"binary_sha256":BINARY_SHA256}}
        with patch("core.slicer_prusa3_job.read_stock_reference",
                   side_effect=lambda profile,*args:refs[profile]):
            self.assertEqual(validate_stock_job(job,installed)["controls"],{"perimeters":3})
            with self.assertRaises(ValueError):
                validate_stock_job(job,{"prusaslicer":{**installed["prusaslicer"],
                    "binary_sha256":"0"*64}})
            job.nozzle_mm="0.6"
            with self.assertRaises(ValueError):
                validate_stock_job(job,installed)
            job.nozzle_mm="0.4"
            refs["filament"]=descriptor("filament","PLA","Other 0.4")
            with self.assertRaises(ValueError):
                validate_stock_job(job,installed)
