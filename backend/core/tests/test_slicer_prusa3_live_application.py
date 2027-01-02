"""End-to-end qualification against the exact staged, restricted native worker.

Only runs in the explicit disposable CI network. The test-only app release gate
patch neither publishes nor admits a permanent package. Celery dispatch is
captured to drive one synchronous worker claim while all profile/mesh/G-code
data flow through the real authenticated worker and PostgreSQL application.
"""
import hashlib
import os
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import TestCase

from core.models import FileAsset, Printer, SliceJob
from core import slicer_prusa3_release_policy as policy
from core.slicer_execution import process_queued_job, verified_installation
from core.slicer_prusa3_job import audit_centred_stock_walls
from core.slicer_prusa3_stock import VERSION, BINARY_SHA256
from slicer_worker.prusa_flatpak_native_acceptance import _cube
from slicer_worker.prusa_gcode_audit import audit_prusa_positive_e


@skipUnless(os.environ.get("MAKERVAULT_PRUSA3_DISPOSABLE_LIVE_TEST") == "1",
            "Requires exact reviewed native worker in isolated CI network")
class Prusa3LiveApplicationTests(TestCase):
    def test_normal_app_browse_import_settings_draft_queue_and_private_slice(self):
        user=get_user_model().objects.create_superuser(username="prusa3-live-ci",password="test")
        self.client.force_login(user)
        printer=Printer.objects.create(owner=user,name="Offline MK4S stock fixture",model="MK4S")
        model=_cube()
        source=FileAsset(owner=user,name="fixture.stl",category="mesh",
                         metadata={"extension":".stl","original_name":"fixture.stl"})
        source.file=ContentFile(model,name="fixture.stl")
        source.save()
        # A manually staged candidate must not become available by health alone.
        self.assertIsNone(policy.APPROVED_ASSET)
        self.assertNotIn("prusaslicer",verified_installation())
        with patch.object(policy,"APPROVED_ASSET",("isolated-test-only","candidate.tar.gz")):
            installed=verified_installation()
            self.assertEqual(installed["prusaslicer"]["version"],VERSION)
            self.assertEqual(installed["prusaslicer"]["binary_sha256"],BINARY_SHA256)
            api="/api/printing/slicer/official-profiles/"
            stock_printer="Prusa MK4S MMU3 0.4"
            stock_process="0.20mm STRUCTURAL @MK4S 0.4"
            stock_filament="Prusament PLA @MK4S 0.4"
            profiles={}
            for kind,name in (("printer",stock_printer),("process",stock_process),("filament",stock_filament)):
                response=self.client.get(api,{"engine":"prusaslicer","version":VERSION,"kind":kind,
                    "q":name, **({"model":stock_printer} if kind!="printer" else {})})
                self.assertEqual(response.status_code,200,response.content)
                row=next(row for row in response.json()["profiles"] if row["name"]==name)
                response=self.client.post(api,{"engine":"prusaslicer","engine_version":VERSION,
                    "kind":kind,**row},content_type="application/json")
                self.assertEqual(response.status_code,201,response.content)
                profiles[kind]=response.json()["profile"]
            response=self.client.get(f"/api/printing/slicer/profiles/{profiles['printer']['id']}/plate/")
            self.assertEqual(response.status_code,200,response.content)
            self.assertEqual(response.json()["plate"]["size_mm"],[250,210,220])
            response=self.client.get(f"/api/printing/slicer/profiles/{profiles['process']['id']}/settings/",
                {"printer_profile_id":profiles["printer"]["id"],"filament_profile_id":profiles["filament"]["id"]})
            self.assertEqual(response.status_code,200,response.content)
            self.assertEqual(set(response.json()["fields"]),{"layer_height","wall_loops","sparse_infill_density"})
            self.assertEqual(response.json()["fields"]["layer_height"]["current"],.2)
            obj={"asset_id":str(source.pk),"instance_id":str(source.pk),"x_mm":0,"y_mm":0,
                 "z_mm":0,"rotation_deg":0,"scale_percent":100,"color":"#77aa99"}
            payload={"engine":"prusaslicer","engine_version":VERSION,"input_asset_id":str(source.pk),
                "printer_id":str(printer.pk),"nozzle_mm":"0.4","plate":"default","spool_id":None,
                **{kind+"_profile_id":row["id"] for kind,row in profiles.items()},
                **{kind+"_preset":row["name"] for kind,row in profiles.items()},
                "settings":{"workflow":"interactive","plate_objects":[obj],"plate_volumes":[],
                    "plates":[{"id":"plate-1","name":"Plate 1","objects":[obj],"volumes":[]}],
                    "active_plate_id":"plate-1","plate_label":"Plate 1","save_gcode_to_library":True,
                    "process_overrides":{"layer_height":.24,"wall_loops":3,"sparse_infill_density":20}}}
            response=self.client.post("/api/printing/slicer/jobs/",payload,content_type="application/json")
            self.assertEqual(response.status_code,201,response.content)
            job_id=response.json()["job"]["id"]
            with patch("core.slicer_execution.publish_queued_slice") as publish:
                response=self.client.post(f"/api/printing/slicer/jobs/{job_id}/start/",{},content_type="application/json")
                self.assertEqual(response.status_code,202,response.content)
                publish.assert_called_once()
            with patch("core.tasks.warm_gcode_preview_task.delay"):
                result=process_queued_job(job_id)
            self.assertEqual(result["status"],"completed",result)
            job=SliceJob.objects.get(pk=job_id,owner=user)
            asset=job.output_asset
            self.assertEqual(asset.owner_id,user.pk)
            self.assertEqual(asset.category,"gcode")
            self.assertTrue(asset.metadata["prusa_offline_native"])
            self.assertIs(asset.metadata["printer_submission_verified"],False)
            with asset.file.storage.open(asset.file.name,"rb") as f:
                raw=f.read()
            if asset.sha256:
                self.assertEqual(hashlib.sha256(raw).hexdigest(),asset.sha256)
            audit_centred_stock_walls(raw,[20,20,20],[250,210,220])
            counts=audit_prusa_positive_e(raw)
            self.assertGreater(counts["positive_e_moves"],20)
            print("Real application stock browser/import/settings/queue/private output passed:",
                  counts, "bytes", len(raw), flush=True)
        self.assertIsNone(policy.APPROVED_ASSET)
