"""Slicer drafts are private, inert, and never trigger printer actions."""
import json
import uuid

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase

from core.models import FileAsset, Printer, SliceJob, SlicerProfile


class SliceJobApiTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.owner = user_model.objects.create_user(username="slicer-owner", password="test-password")
        self.other = user_model.objects.create_user(username="slicer-other", password="test-password")
        permission = Permission.objects.get(codename="add_fileasset")
        self.owner.user_permissions.add(permission)
        self.printer = Printer.objects.create(owner=self.owner, name="Test printer", model="Test FDM")
        self.input_asset = FileAsset.objects.create(
            owner=self.owner, name="Printable Part", category="mesh",
            metadata={"extension": ".stl", "original_name": "part.stl"}
        )
        self.url = "/api/printing/slicer/jobs/"
        self.payload = {
            "input_asset_id": str(self.input_asset.pk),
            "printer_id": str(self.printer.pk),
            "engine": "prusaslicer",
            "engine_version": "2.9.4",
            "printer_preset": "Generic FDM",
            "filament_preset": "Generic PLA",
            "process_preset": "0.20mm Quality",
            "nozzle_mm": "0.4",
        }

    def post(self, data=None):
        return self.client.post(
            self.url, data=json.dumps(self.payload if data is None else data),
            content_type="application/json",
        )

    def test_job_progress_only_returns_owned_small_projection(self):
        from unittest.mock import patch

        self.client.force_login(self.owner)
        job = self.post().json()["job"]["id"]
        SliceJob.objects.filter(pk=job).update(status="queued", message="Queued.")
        self.client.force_login(self.other)
        self.other.user_permissions.add(Permission.objects.get(codename="add_fileasset"))
        foreign_asset = FileAsset.objects.create(owner=self.other, name="Other model", category="mesh",
            metadata={"extension": ".stl", "original_name": "other.stl"})
        foreign_printer = Printer.objects.create(owner=self.other, name="Other printer", model="Test FDM")
        payload = dict(self.payload)
        payload.update(input_asset_id=str(foreign_asset.pk), printer_id=str(foreign_printer.pk))
        other = self.post(payload).json()["job"]["id"]
        self.client.force_login(self.owner)
        with patch("core.slicer_api.verified_installation") as probe:
            response = self.client.get(self.url, {"progress_ids": f"{job},{other}"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "no-store")
        probe.assert_not_called()
        row, = response.json()["jobs"]
        self.assertEqual(set(row), {"id", "status", "message", "progress", "updated_at", "progress_phase", "native_progress"})
        self.assertEqual(row["id"], job)
        self.assertEqual(row["progress_phase"]["stage"], 1)

    def test_job_progress_reads_native_counter_only_while_eligible_job_is_running(self):
        from unittest.mock import patch
        from core.slicer_progress import IN_WORKER, PREPARING

        self.client.force_login(self.owner)
        job_id = self.post().json()["job"]["id"]
        counter = {"plate_index": 1, "plate_count": 1, "plate_percent": 42, "total_percent": 41}
        defaults = {"engine": "orcaslicer", "engine_version": "2.5.3",
                    "status": "running", "message": IN_WORKER}
        for engine, version in (("orcaslicer", "2.5.3"), ("orcaslicer", "2.5.0"),
                                ("bambustudio", "02.09.01.70"), ("elegooslicer", "1.5.3.5"),
                                ("snapmakerorca", "2.4.1")):
            with self.subTest(engine=engine, version=version):
                SliceJob.objects.filter(pk=job_id).update(**{**defaults, "engine": engine, "engine_version": version})
                with patch("core.slicer_worker_client.read_native_progress", return_value=counter) as read:
                    jobs = self.client.get(self.url, {"progress_ids": job_id}).json()["jobs"]
                    self.assertEqual(jobs[0]["native_progress"], counter)
                    read.assert_called_once_with(uuid.UUID(job_id))
        # Older workers or unqualified native versions reply with no frame.
        with patch("core.slicer_worker_client.read_native_progress", return_value=None):
            self.assertIsNone(self.client.get(self.url, {"progress_ids": job_id}).json()["jobs"][0]["native_progress"])
        for changes in ({"message": PREPARING}, {"engine": "prusaslicer"}, {"engine": "cura"}, {"status": "completed"}):
            SliceJob.objects.filter(pk=job_id).update(**{**defaults, **changes})
            with patch("core.slicer_worker_client.read_native_progress") as read:
                self.assertIsNone(self.client.get(self.url, {"progress_ids": job_id}).json()["jobs"][0]["native_progress"])
                read.assert_not_called()

    def test_job_progress_requires_authentication_and_bounds(self):
        value = str(uuid.uuid4())
        self.assertEqual(self.client.get(self.url, {"progress_ids": value}).status_code, 302)
        self.client.force_login(self.owner)
        for invalid in ("", "bogus", ",".join([value] * 101), [value, value]):
            with self.subTest(invalid=invalid):
                self.assertEqual(self.client.get(self.url, {"progress_ids": invalid}).status_code, 400)

    def test_named_plate_metadata_and_saved_job_agree_for_all_six_engines(self):
        from unittest.mock import patch

        self.client.force_login(self.owner)
        engines = {
            "orcaslicer": "2.5.3", "crealityprint": "7.3.1",
            "bambustudio": "02.09.01.70", "snapmakerorca": "2.4.1",
            "elegooslicer": "1.5.3.5", "anycubicslicernext": "1.3.0.0",
        }
        with (patch("core.slicer_plate_types.resolved_native_profile",
                    return_value=b'{"default_bed_type":["3"],"support_multi_bed_types":"1","not_support_bed_types":["Cool Plate"]}'),
              patch("core.slicer_api.inspect_orca_plate", return_value={}),
              patch("core.slicer_api.inspect_creality_plate", return_value={}),
              patch("core.slicer_api.inspect_bambu_plate", return_value={})):
            for engine, version in engines.items():
                with self.subTest(engine=engine):
                    profile = SlicerProfile.objects.create(
                        owner=self.owner, file_asset=self.input_asset, engine=engine,
                        engine_version=version, kind="printer", name="Native machine",
                        content_sha256="0" * 64,
                    )
                    url = f"/api/printing/slicer/profiles/{profile.pk}/plate/"
                    view = self.client.get(url)
                    self.assertEqual(view.status_code, 200, view.content)
                    self.assertEqual(view.json()["plate"]["bed_types"]["default"], "high_temp")
                    data = {**self.payload, "engine": engine, "engine_version": version,
                            "printer_preset": profile.name, "printer_profile_id": str(profile.pk)}
                    for requested, expected in [("default", "high_temp"), ("textured_pei", "textured_pei")]:
                        created = self.post({**data, "plate": requested})
                        self.assertEqual(created.status_code, 201, created.content)
                        self.assertEqual(created.json()["job"]["plate"], expected)
                    rejected = self.post({**data, "plate": "cool"})
                    self.assertEqual(rejected.status_code, 400, rejected.content)
                    self.assertIn("not supported", rejected.json()["error"])
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_elegoo_canvas_advertises_only_qualified_native_printer(self):
        from unittest.mock import patch

        self.client.force_login(self.owner)
        cases = [
            ("Elegoo Centauri Carbon 2 0.4 nozzle", "1.5.3.5", "1", "18", True),
            ("Elegoo Centauri Carbon 2 0.4 nozzle", "1.5.3.5", "0", "18", False),
            ("Elegoo Centauri Carbon 2 0.4 nozzle", "1.5.3.4", "1", "18", False),
            ("Creality K2 0.4 nozzle", "1.5.3.5", "1", "30", False),
            ("Creality K2 0.4 nozzle", "1.5.3.5", "1", "18", False),
        ]
        for name, version, mms, cut, ready in cases:
            with self.subTest(name=name, version=version, mms=mms, cut=cut):
                profile, _ = SlicerProfile.objects.get_or_create(
                    owner=self.owner, file_asset=self.input_asset,
                    engine="elegooslicer", engine_version=version, kind="printer",
                    name=name, content_sha256="0" * 64,
                )
                with patch("core.slicer_api.resolved_native_profile", return_value=json.dumps(
                        {"name": name, "nozzle_diameter": ["0.4"], "support_mms": mms,
                         "retraction_distances_when_cut": [cut]}).encode()), patch(
                        "core.slicer_api.inspect_orca_plate", return_value={}):
                    result = self.client.get(f"/api/printing/slicer/profiles/{profile.pk}/plate/")
                self.assertEqual(result.status_code, 200, result.content)
                topology = result.json()["plate"]["native_tool_topology"]
                self.assertEqual(topology.get("qualified_plain_canvas_plate", False), ready)
                self.assertEqual(topology.get("native_runtime_unavailable", False), cut == "30")
                if cut == "30":
                    self.assertIn("30 mm cut retraction", topology["reason"])

    def test_private_slicer_input_does_not_appear_in_files_and_can_be_drafted(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        import struct
        self.client.force_login(self.owner)
        # One non-degenerate binary STL triangle with a valid 80-byte header.
        triangle = struct.pack("<12fH", 0, 0, 1, 0, 0, 0, 10, 0, 0, 0, 10, 0, 0)
        stl = b" " * 80 + struct.pack("<I", 1) + triangle
        uploaded = self.client.post(
            "/api/printing/slicer/meshes/temporary/",
            {"file": SimpleUploadedFile("Temporary.stl", stl, content_type="model/stl")},
        )
        self.assertEqual(uploaded.status_code, 201, uploaded.content)
        asset = FileAsset.objects.get(pk=uploaded.json()["asset_id"])
        self.assertTrue(asset.metadata["slicer_temporary"])
        import hashlib
        self.assertEqual(asset.sha256, hashlib.sha256(stl).hexdigest())
        with asset.file.open("rb") as stored:
            self.assertEqual(stored.read(), stl)
        listed = self.client.get("/api/files/")
        self.assertNotIn(str(asset.pk), str(listed.json()))
        job = self.post({**self.payload, "input_asset_id": str(asset.pk)})
        self.assertEqual(job.status_code, 201, job.content)
        self.owner.user_permissions.add(Permission.objects.get(codename="delete_slicejob"))
        self.client.force_login(self.owner)
        deleted = self.client.delete(self.url + job.json()["job"]["id"] + "/")
        self.assertEqual(deleted.status_code, 200, deleted.content)
        self.assertTrue(FileAsset.objects.filter(pk=asset.pk).exists())
        # The temporary source remains private for any live unsaved editor session.
        self.assertNotIn(str(asset.pk), str(self.client.get("/api/files/").json()))

    def test_large_ascii_stl_is_admitted_by_live_budget_not_32_mib(self):
        from unittest.mock import patch
        from django.core.files.uploadedfile import SimpleUploadedFile

        # Low geometric complexity can still have a large ASCII representation, above even 64 MiB.
        # Use ordinary bounded lines, not a huge facet count or parser shortcut.
        blank = (b" " * 2047 + b"\n") * (32 * 1024 + 1)
        stl = (b"solid large\n" + blank +
               b"facet normal 0 0 1\nouter loop\nvertex 0 0 0\n"
               b"vertex 10 0 0\nvertex 0 10 1\nendloop\nendfacet\nendsolid large\n")
        self.assertGreater(len(stl), 64 * 1024 * 1024)
        self.client.force_login(self.owner)
        url = "/api/printing/slicer/meshes/temporary/"
        with patch("core.slicer_resource_budget.resource_snapshot",
                   return_value={"available_bytes": 1024 * 1024 * 1024}):
            uploaded = self.client.post(url, {
                "file": SimpleUploadedFile("Large.stl", stl, content_type="model/stl"),
            })
            self.assertEqual(uploaded.status_code, 201, uploaded.content)
            asset = FileAsset.objects.get(pk=uploaded.json()["asset_id"])
            self.assertEqual(asset.metadata["size_bytes"], len(stl))
            self.assertTrue(asset.metadata["slicer_temporary"])
            saved = self.post({**self.payload, "input_asset_id": str(asset.pk)})
            self.assertEqual(saved.status_code, 201, saved.content)
        with patch("core.slicer_resource_budget.resource_snapshot",
                   return_value={"available_bytes": 512 * 1024 * 1024}):
            rejected = self.client.post(url, {
                "file": SimpleUploadedFile("TooLargeForHeadroom.stl", stl, content_type="model/stl"),
            })
            self.assertEqual(rejected.status_code, 400, rejected.content)
            self.assertIn("available preparation memory", rejected.json()["error"])

    def test_multi_material_painted_plate_keeps_offline_flag_and_flush_settings(self):
        """One painted model using two filaments must not become a single-material job."""
        from core.slicer_api import _draft_plate_settings

        model = {
            "instance_id": str(uuid.uuid4()),
            "asset_id": str(self.input_asset.pk),
            "x_mm": 0, "y_mm": 0, "rotation_deg": 0,
            "scale_percent": 100, "color": "#abcdef",
        }
        supplied = {
            "plate_objects": [model], "plate_label": "Painted Benchy",
            "multi_material_test": True,
            "plates": [{"id": "plate-1", "name": "Painted Benchy", "objects": [model]}],
            "active_plate_id": "plate-1",
        }
        saved = _draft_plate_settings(self.owner, self.input_asset, supplied)
        self.assertIs(saved.get("multi_material_test"), True)
        self.assertEqual(len(saved["plate_objects"]), 1)
        self.assertEqual(saved["plate_objects"], saved["plates"][0]["objects"])
        self.client.force_login(self.owner)
        response = self.post({**self.payload, "settings": supplied})
        self.assertEqual(response.status_code, 201, response.content)
        job = SliceJob.objects.get(pk=response.json()["job"]["id"])
        self.assertIs(job.settings.get("multi_material_test"), True)
        self.assertEqual(len(job.settings["plate_objects"]), 1)

    def test_prusa_native_profile_topology_is_owner_scoped_and_not_guessed(self):
        from unittest.mock import patch
        profile = SlicerProfile.objects.create(
            owner=self.owner, file_asset=self.input_asset, engine="prusaslicer",
            engine_version="2.9.7", kind="printer", name="Native eight-tool fixture",
            content_sha256="0" * 64,
        )
        url = "/api/printing/slicer/profiles/?prusa_printer_topology_id=" + str(profile.pk)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.owner)
        with (patch("core.slicer_prusa_native_resolution.resolved_prusa_profile",
                    return_value=b"native-profile") as resolved,
              patch("core.slicer_prusa_machine_topology.prusa_machine_topology",
                    return_value={"kind": "indx", "logical_tool_count": 8,
                                  "physical_nozzle_count": 8}) as inspected):
            response = self.client.get(url)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["printer_profile_id"], str(profile.pk))
        self.assertEqual(response.json()["topology"]["logical_tool_count"], 8)
        self.assertEqual(response.json()["topology"]["kind"], "indx")
        resolved.assert_called_once()
        inspected.assert_called_once_with(b"native-profile")
        self.assertEqual(self.client.get(
            "/api/printing/slicer/profiles/?prusa_printer_topology_id=invalid"
        ).status_code, 422)

    def test_prusa_native_tool_draft_roundtrips_without_live_printer_slots(self):
        """Saving virtual MMU/XL mappings never implies any printer connection."""
        from core.slicer_api import _draft_plate_settings
        identifiers = [str(uuid.uuid4()) for _ in range(2)]
        filament_ids = [str(uuid.uuid4()) for _ in range(2)]
        objects = [{
            "instance_id": identity, "asset_id": str(self.input_asset.pk),
            "x_mm": -30 + index * 60, "y_mm": 0,
            "rotation_deg": 0, "scale_percent": 100, "color": "#abcdef",
        } for index, identity in enumerate(identifiers)]
        config = {
            "version": 1, "mode": "mmu", "tool_count": 2,
            "filament_profile_ids": filament_ids,
            "model_tools": [
                {"instance_id": identity, "tool": index + 1}
                for index, identity in enumerate(identifiers)],
            "purge_matrix": [[0, 80], [90, 0]],
        }
        settings = {
            "plate_objects": objects, "plate_label": "Prusa MMU",
            "multi_material_test": True, "prusa_native_tools": config,
            "prime_tower": {"x": 55, "y": 150},
            "plates": [{"id": "plate-1", "name": "Prusa MMU",
                        "objects": objects, "prime_tower": {"x": 55, "y": 150}}],
            "active_plate_id": "plate-1",
        }
        checked = _draft_plate_settings(self.owner, self.input_asset, settings)
        self.assertEqual(checked["prusa_native_tools"], config)
        self.client.force_login(self.owner)
        response = self.post({**self.payload, "engine_version": "2.9.7",
                              "settings": settings})
        self.assertEqual(response.status_code, 201, response.content)
        saved = SliceJob.objects.get(pk=response.json()["job"]["id"])
        self.assertEqual(saved.settings["prusa_native_tools"], config)
        self.assertTrue(saved.settings["multi_material_test"])
        self.assertFalse(saved.settings.get("material_tool_bindings"))
        self.assertFalse(saved.settings.get("slot_filament_profiles"))
        forbidden = self.post({**self.payload, "engine": "orcaslicer",
                               "engine_version": "2.5.0", "settings": settings})
        self.assertEqual(forbidden.status_code, 400)

    def test_native_volume_ids_cannot_collide_with_models_or_other_volumes(self):
        from core.slicer_api import _draft_plate_settings
        first_id, second_id = str(uuid.uuid4()), str(uuid.uuid4())
        volume_id = str(uuid.uuid4())
        def model(identity, volumes):
            return {
                "instance_id": identity, "asset_id": str(self.input_asset.pk),
                "x_mm": 0, "y_mm": 0, "rotation_deg": 0,
                "scale_percent": 100, "color": "#abcdef",
                "modifier_volumes": volumes,
            }
        def region(identity):
            return {
                "id": identity, "shape": "box",
                "width_mm": 15, "depth_mm": 15, "height_mm": 15,
                "x_mm": 0, "y_mm": 0, "z_mm": 8,
                "coordinate_space": "world",
                "rotation_xyz_deg": [0, 0, 0],
                "scale_xyz_percent": [100, 100, 100],
                "kind": "modifier", "assembly_id": None,
                "settings": {"sparse_infill_density": 50},
            }
        for models in (
            [model(first_id, [region(second_id)]), model(second_id, [])],
            [model(first_id, [region(volume_id)]), model(second_id, [region(volume_id)])],
        ):
            with self.subTest(models=models), self.assertRaisesRegex(ValueError, "unique"):
                _draft_plate_settings(self.owner, self.input_asset, {
                    "plate_objects": models, "plate_label": "Unique IDs",
                })

    def test_independent_plate_volume_storage_roundtrips_and_prevents_omission(self):
        from core.slicer_api import _draft_plate_settings

        model = {
            "instance_id": str(uuid.uuid4()), "asset_id": str(self.input_asset.pk),
            "x_mm": 0, "y_mm": 0, "rotation_deg": 0,
            "scale_percent": 100, "color": "#abcdef",
        }
        region = {
            "id": str(uuid.uuid4()), "shape": "box",
            "width_mm": 15, "depth_mm": 15, "height_mm": 15,
            "x_mm": 0, "y_mm": 0, "z_mm": 8,
            "coordinate_space": "world",
            "rotation_xyz_deg": [0, 0, 0],
            "scale_xyz_percent": [100, 100, 100],
            "kind": "negative", "assembly_id": None, "settings": {},
        }
        settings = {
            "plate_objects": [{**model, "modifier_volumes": [region]}],
            "plate_volumes": [region], "plate_label": "Independent regions",
            "plates": [{"id": "plate-1", "name": "Independent regions",
                        "objects": [model], "volumes": [region]}],
            "active_plate_id": "plate-1",
        }
        result = _draft_plate_settings(self.owner, self.input_asset, settings)
        self.assertNotIn("modifier_volumes", result["plates"][0]["objects"][0])
        self.assertEqual(result["plates"][0]["volumes"][0]["id"], region["id"])
        self.assertEqual(result["plate_volumes"][0]["id"], region["id"])
        self.assertEqual(result["plate_objects"][0]["modifier_volumes"][0]["id"], region["id"])

        # Drafts may retain an independently saved cutter even when the
        # temporary per-model editor adapter does not carry it. The native
        # execution gate will refuse slicing until every cutter is represented.
        detached = _draft_plate_settings(
            self.owner, self.input_asset,
            {**settings, "plate_objects": [model]},
        )
        self.assertEqual(detached["plate_volumes"][0]["id"], region["id"])
        self.assertNotIn("modifier_volumes", detached["plate_objects"][0])

        for tampered in (
            {**settings, "plate_volumes": []},
            {**settings, "plates": [{**settings["plates"][0], "volumes": []}]},
        ):
            with self.subTest(tampered=tampered), self.assertRaises(ValueError):
                _draft_plate_settings(self.owner, self.input_asset, tampered)

    def test_independent_plate_persists_more_than_twelve_regions_with_one_model(self):
        from core.slicer_api import _draft_plate_settings
        model = {
            "instance_id": str(uuid.uuid4()), "asset_id": str(self.input_asset.pk),
            "x_mm": 0, "y_mm": 0, "rotation_deg": 0,
            "scale_percent": 100, "color": "#abcdef",
        }
        volumes = [
            {
                "id": str(uuid.uuid4()), "shape": "box",
                "width_mm": 8, "depth_mm": 8, "height_mm": 8,
                "x_mm": index, "y_mm": 0, "z_mm": 4,
                "coordinate_space": "world",
                "rotation_xyz_deg": [0, 0, 0],
                "scale_xyz_percent": [100, 100, 100],
                "kind": "negative", "assembly_id": None, "settings": {},
            }
            for index in range(13)
        ]
        supplied = {
            "plate_objects": [{**model, "modifier_volumes": volumes[:12]}],
            "plate_volumes": volumes, "plate_label": "Thirteen free cutters",
            "plates": [{"id": "plate-1", "name": "Thirteen free cutters",
                        "objects": [model], "volumes": volumes}],
            "active_plate_id": "plate-1",
        }
        saved = _draft_plate_settings(self.owner, self.input_asset, supplied)
        self.assertEqual(len(saved["plate_volumes"]), 13)
        self.assertEqual(len(saved["plates"][0]["volumes"]), 13)
        self.assertEqual(len(saved["plate_objects"][0]["modifier_volumes"]), 12)

    def test_canonical_plate_rejects_conflicting_local_volume_ids_and_limits(self):
        from core.slicer_api import _draft_plate_settings
        model = {
            "instance_id": str(uuid.uuid4()), "asset_id": str(self.input_asset.pk),
            "x_mm": 0, "y_mm": 0, "rotation_deg": 0,
            "scale_percent": 100, "color": "#abcdef",
        }
        region_id = str(uuid.uuid4())
        native = {
            "id": region_id, "shape": "box",
            "width_mm": 10, "depth_mm": 10, "height_mm": 10,
            "x_mm": 0, "y_mm": 0, "z_mm": 5, "coordinate_space": "world",
            "rotation_xyz_deg": [0, 0, 0],
            "scale_xyz_percent": [100, 100, 100],
            "kind": "negative", "assembly_id": None, "settings": {},
        }
        legacy = {
            "id": region_id, "shape": "box",
            "width_mm": 10, "depth_mm": 10, "height_mm": 10,
            "x_mm": 0, "y_mm": 0, "z_mm": 5,
            "kind": "modifier", "assembly_id": None,
            "settings": {"sparse_infill_density": 50},
        }
        saved_plate = {"id": "plate-1", "name": "Volumes",
                       "objects": [{**model, "modifier_volumes": [legacy]}],
                       "volumes": [native]}
        with self.assertRaisesRegex(ValueError, "unique"):
            _draft_plate_settings(self.owner, self.input_asset, {
                "plate_objects": saved_plate["objects"],
                "plate_volumes": saved_plate["volumes"],
                "plates": [saved_plate], "active_plate_id": "plate-1",
            })
        too_many = [{**native, "id": str(uuid.uuid4())} for _ in range(48)]
        with self.assertRaisesRegex(ValueError, "Too many"):
            _draft_plate_settings(self.owner, self.input_asset, {
                "plate_objects": saved_plate["objects"],
                "plate_volumes": too_many,
                "plates": [{**saved_plate, "volumes": too_many}],
                "active_plate_id": "plate-1",
            })

    def test_empty_plate_can_preserve_independent_volumes_with_another_printable_plate(self):
        from core.slicer_api import _draft_plate_settings

        model = {
            "instance_id": str(uuid.uuid4()), "asset_id": str(self.input_asset.pk),
            "x_mm": 0, "y_mm": 0, "rotation_deg": 0,
            "scale_percent": 100, "color": "#abcdef",
        }
        region = {
            "id": str(uuid.uuid4()), "shape": "box",
            "width_mm": 10, "depth_mm": 10, "height_mm": 10,
            "x_mm": 0, "y_mm": 0, "z_mm": 5,
            "coordinate_space": "world",
            "rotation_xyz_deg": [0, 0, 0],
            "scale_xyz_percent": [100, 100, 100],
            "kind": "negative", "assembly_id": None, "settings": {},
        }
        submitted = {
            "plate_label": "Empty", "plate_volumes": [region],
            "plates": [
                {"id": "plate-1", "name": "Empty", "objects": [], "volumes": [region]},
                {"id": "plate-2", "name": "Printable", "objects": [model], "volumes": []},
            ],
            "active_plate_id": "plate-1",
        }
        saved = _draft_plate_settings(self.owner, self.input_asset, submitted)
        self.assertNotIn("plate_objects", saved)
        self.assertEqual(saved["plates"][0]["volumes"][0]["id"], region["id"])

    def test_prime_tower_per_plate_roundtrip_and_validation(self):
        from core.slicer_api import _draft_plate_settings
        model = {
            "instance_id": str(uuid.uuid4()),
            "asset_id": str(self.input_asset.pk),
            "x_mm": 0, "y_mm": 0, "rotation_deg": 0,
            "scale_percent": 100, "color": "#abcdef",
        }
        position = {"x": 105.5, "y": 208.0}
        base = {
            "plate_objects": [model], "plate_label": "Benchy",
            "prime_tower": position,
            "plates": [{"id": "plate-1", "name": "Benchy",
                        "objects": [model], "prime_tower": position}],
            "active_plate_id": "plate-1",
        }
        saved = _draft_plate_settings(self.owner, self.input_asset, base)
        self.assertEqual(saved["prime_tower"], position)
        self.assertEqual(saved["plates"][0]["prime_tower"], position)
        for invalid in (
            {"x": float("nan"), "y": 100},
            {"x": True, "y": 100},
            {"x": -1, "y": 100},
            {"x": 100, "y": 200, "gcode": "M104 S300"},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                _draft_plate_settings(self.owner, self.input_asset,
                                      {**base, "prime_tower": invalid})
        with self.assertRaises(ValueError):
            _draft_plate_settings(self.owner, self.input_asset,
                                  {**base, "prime_tower": {"x": 80, "y": 180}})

    def test_project_name_is_saved_and_validated(self):
        from core.slicer_api import _draft_plate_settings
        model = {
            "instance_id": str(uuid.uuid4()),
            "asset_id": str(self.input_asset.pk),
            "x_mm": 0, "y_mm": 0, "rotation_deg": 0,
            "scale_percent": 100, "color": "#abcdef",
        }
        settings = {
            "plate_objects": [model], "plate_label": "Plate 1",
            "project_name": "  Two-colour Benchy  ",
            "plates": [{"id": "plate-1", "name": "Plate 1", "objects": [model]}],
            "active_plate_id": "plate-1",
        }
        saved = _draft_plate_settings(self.owner, self.input_asset, settings)
        self.assertEqual(saved["project_name"], "Two-colour Benchy")
        for invalid in ("", " ", "x" * 81, "Bad\\nName", 123):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                _draft_plate_settings(self.owner, self.input_asset,
                                      {**settings, "project_name": invalid})

    def test_multi_material_mode_is_not_enabled_by_default(self):
        from core.slicer_api import _draft_plate_settings
        model = {
            "instance_id": str(uuid.uuid4()),
            "asset_id": str(self.input_asset.pk),
            "x_mm": 0, "y_mm": 0, "rotation_deg": 0,
            "scale_percent": 100, "color": "#abcdef",
        }
        result = _draft_plate_settings(self.owner, self.input_asset, {
            "plate_objects": [model], "plate_label": "Plain",
        })
        self.assertNotIn("multi_material_test", result)

    def test_saved_draft_list_skips_repeated_full_slicing_preflight(self):
        from unittest.mock import patch
        self.client.force_login(self.owner)
        for _ in range(3):
            created = self.post()
            self.assertEqual(created.status_code, 201, created.content)
        # Detailed start and single-job requests still validate fully. The
        # repeated list/poll endpoint must not expand every paint asset or
        # resolve every native parent profile on each refresh.
        with patch("core.slicer_api.verified_installation",
                   return_value={"prusaslicer": {"enabled": True}}), \
             patch("core.slicer_api.validate_scheduling",
                   side_effect=AssertionError("full preflight during list")):
            response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertGreaterEqual(len(response.json()["jobs"]), 3)

    def test_multi_plate_draft_preserves_empty_and_populated_plates(self):
        from core.slicer_api import _draft_plate_settings

        obj = {
            "instance_id": str(uuid.uuid4()),
            "asset_id": str(self.input_asset.pk),
            "x_mm": 0, "y_mm": 0, "rotation_deg": 0,
            "scale_percent": 100, "color": "#abcdef",
        }
        project = [
            {"id": "plate-1", "name": "Benchy", "objects": [obj]},
            {"id": "plate-2", "name": "Accessories", "objects": []},
        ]
        saved = _draft_plate_settings(self.owner, self.input_asset, {
            "plate_objects": [obj], "plate_label": "Benchy",
            "plates": project, "active_plate_id": "plate-1",
        })
        self.assertEqual(len(saved["plates"]), 2)
        self.assertEqual(saved["active_plate_id"], "plate-1")
        self.assertEqual(saved["plates"][1]["objects"], [])
        self.assertEqual(saved["plates"][0]["objects"][0]["asset_id"],
                         str(self.input_asset.pk))
        self.assertEqual(saved["plate_objects"], saved["plates"][0]["objects"])
        self.client.force_login(self.owner)
        created = self.post({**self.payload, "settings": {
            "plate_objects": [obj], "plate_label": "Benchy",
            "plates": project, "active_plate_id": "plate-1",
        }})
        self.assertEqual(created.status_code, 201, created.content)
        job_settings = created.json()["job"]["settings"]
        self.assertEqual(len(job_settings["plates"]), 2)
        self.assertEqual(job_settings["active_plate_id"], "plate-1")
        self.assertEqual(job_settings["plates"][1]["objects"], [])
        empty_selected = _draft_plate_settings(self.owner, self.input_asset, {
            "plate_label": "Accessories", "plates": project,
            "active_plate_id": "plate-2",
        })
        self.assertNotIn("plate_objects", empty_selected)
        self.assertEqual(len(empty_selected["plates"][0]["objects"]), 1)
        from core.slicer_execution import _validate_plate_execution, SlicerExecutionError
        empty_job = SliceJob(owner=self.owner, input_asset=self.input_asset,
                             settings=empty_selected)
        with self.assertRaisesRegex(SlicerExecutionError, "active build plate is empty"):
            _validate_plate_execution(empty_job)

        with self.assertRaisesRegex(ValueError, "active plate must match"):
            _draft_plate_settings(self.owner, self.input_asset, {
                "plate_objects": [obj], "plate_label": "Accessories",
                "plates": project, "active_plate_id": "plate-2",
            })
        with self.assertRaisesRegex(ValueError, "IDs must be unique"):
            _draft_plate_settings(self.owner, self.input_asset, {
                "plates": [project[0], {**project[1], "id": "plate-1"}],
                "active_plate_id": "plate-1",
            })

    def test_import_portable_3mf_restores_plates_and_private_stls(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from core.slicer_plate_3mf import build_makervault_project_3mf
        from core.slicer_approval import fixture_stl
        source_id=str(uuid.uuid4())
        item={"instance_id":str(uuid.uuid4()),"asset_id":source_id,
              "x_mm":18,"y_mm":-12,"z_mm":0,"rotation_deg":30,
              "scale_percent":95,"color":"#aabbcc",
              "process_overrides":{"wall_loops":3}}
        plates=[{"id":"plate-1","name":"Main hull","objects":[item]},
                {"id":"plate-2","name":"Accessories","objects":[]}]
        package=build_makervault_project_3mf(
            [("Main hull",[(item,fixture_stl())]),("Accessories",[])],
            bed_width=220,bed_depth=220,
            metadata={"format":"makervault-project-v1","plates":plates,
                      "active_plate_id":"plate-1","filament":{"preset":"PLA"},
                      "process":{"overrides":{"wall_loops":3}}})
        self.client.force_login(self.owner)
        result=self.client.post("/api/printing/slicer/projects/import/",
            {"file":SimpleUploadedFile("saved.3mf",package,content_type="model/3mf")})
        self.assertEqual(result.status_code,201,result.content)
        data=result.json()
        self.assertEqual(len(data["plates"]),2)
        self.assertEqual(data["plates"][0]["objects"][0]["x_mm"],18)
        self.assertEqual(data["plates"][0]["objects"][0]["process_overrides"]["wall_loops"],3)
        self.assertEqual(data["plates"][1]["objects"],[])
        new_id=data["plates"][0]["objects"][0]["asset_id"]
        self.assertNotEqual(new_id,source_id)
        owned=FileAsset.objects.get(pk=new_id)
        self.assertEqual(owned.owner_id,self.owner.pk)
        self.assertTrue(owned.metadata["slicer_temporary"])
        self.assertEqual(owned.metadata["uploaded_from"],"slicer-project")
        self.client.force_login(self.other)
        self.assertEqual(self.client.post("/api/printing/slicer/projects/import/",
            {"file":SimpleUploadedFile("saved.3mf",package)}).status_code,403)

    def test_import_project_restores_independent_volumes_not_as_stl_parts(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from core.slicer_plate_3mf import build_makervault_project_3mf
        from core.slicer_approval import fixture_stl

        source_id = str(uuid.uuid4())
        model = {
            "instance_id": str(uuid.uuid4()), "asset_id": source_id,
            "x_mm": 0, "y_mm": 0, "z_mm": 0, "rotation_deg": 0,
            "scale_percent": 100, "color": "#abcdef",
        }
        cut = {
            "id": str(uuid.uuid4()), "shape": "box",
            "width_mm": 20, "depth_mm": 12, "height_mm": 10,
            "x_mm": 0, "y_mm": 0, "z_mm": 8,
            "coordinate_space": "world", "rotation_xyz_deg": [0, 0, 45],
            "scale_xyz_percent": [110, 100, 100],
            "kind": "negative", "assembly_id": None, "settings": {},
        }
        plates = [
            {"id": "plate-1", "name": "Source", "objects": [model], "volumes": [cut]},
            {"id": "plate-2", "name": "Unattached", "objects": [], "volumes": [
                {**cut, "id": str(uuid.uuid4()), "x_mm": 32}]},
        ]
        archive = build_makervault_project_3mf(
            [("Source", [(model, fixture_stl())]), ("Unattached", [])],
            bed_width=220, bed_depth=220,
            metadata={"format": "makervault-project-v1", "plates": plates,
                      "active_plate_id": "plate-1"},
        )
        self.client.force_login(self.owner)
        response = self.client.post("/api/printing/slicer/projects/import/", {
            "file": SimpleUploadedFile("volumes.3mf", archive,
                                       content_type="model/3mf"),
        })
        self.assertEqual(response.status_code, 201, response.content)
        imported = response.json()["plates"]
        self.assertEqual(imported[0]["volumes"][0]["id"], cut["id"])
        self.assertEqual(imported[0]["volumes"][0]["rotation_xyz_deg"], [0.0, 0.0, 45.0])
        self.assertEqual(imported[1]["objects"], [])
        self.assertEqual(len(imported[1]["volumes"]), 1)
        self.assertNotIn("modifier_volumes", imported[0]["objects"][0])

        # Do not accept a second copy of a cutter disguised as a printable ID.
        altered = [{**plates[0], "volumes": [{**cut, "id": model["instance_id"]}]}]
        invalid_archive = build_makervault_project_3mf(
            [("Source", [(model, fixture_stl())])], bed_width=220,
            bed_depth=220,
            metadata={"format": "makervault-project-v1", "plates": altered,
                      "active_plate_id": "plate-1"},
        )
        invalid = self.client.post("/api/printing/slicer/projects/import/", {
            "file": SimpleUploadedFile("invalid.3mf", invalid_archive,
                                       content_type="model/3mf"),
        })
        self.assertEqual(invalid.status_code, 422, invalid.content)

    def test_import_project_restores_v2_painted_regions_from_3mf_sidecar(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from core.slicer_plate_3mf import build_makervault_project_3mf
        from core.slicer_approval import fixture_stl
        source_id = str(uuid.uuid4())
        paint = {"version": 2, "signature": "1:abcdef01",
                 "palette": [{"color": "#ff0000", "label": "Red"}],
                 "regions": [{"slot": 0, "patches": [
                     {"face": 0, "polygon": [[0, 0, 0], [2, 0, 0], [0, 2, 0]]}
                 ]}]}
        item = {"instance_id": str(uuid.uuid4()), "asset_id": source_id,
                "x_mm": 0, "y_mm": 0, "z_mm": 0, "rotation_deg": 0,
                "scale_percent": 100, "color": "#aabbcc", "colour_paint": paint}
        plates = [{"id": "plate-1", "name": "Painted", "objects": [item]}]
        archive = build_makervault_project_3mf(
            [("Painted", [(item, fixture_stl())])], bed_width=220, bed_depth=220,
            metadata={"format": "makervault-project-v1", "plates": plates,
                      "active_plate_id": "plate-1"})
        self.client.force_login(self.owner)
        response = self.client.post("/api/printing/slicer/projects/import/",
            {"file": SimpleUploadedFile("painted.3mf", archive,
                                       content_type="model/3mf")})
        self.assertEqual(response.status_code, 201, response.content)
        restored = response.json()["plates"][0]["objects"][0]["colour_paint"]
        self.assertEqual(restored["version"], 2)
        self.assertEqual(restored["regions"][0]["patches"][0]["polygon"],
                         [[0.0, 0.0, 0.0], [2.0, 0.0, 0.0], [0.0, 2.0, 0.0]])
        self.assertEqual(restored["palette"][0]["color"], "#ff0000")

    def test_gcode_library_preference_is_explicit_and_private(self):
        self.client.force_login(self.owner)
        response = self.post()
        self.assertEqual(response.status_code, 201, response.content)
        self.assertFalse(response.json()["job"]["settings"].get("save_gcode_to_library", False))
        chosen = self.post({**self.payload, "settings": {"save_gcode_to_library": True}})
        self.assertEqual(chosen.status_code, 201, chosen.content)
        self.assertTrue(chosen.json()["job"]["settings"]["save_gcode_to_library"])
        for invalid in ("yes", 1, None):
            with self.subTest(value=invalid):
                result = self.post({**self.payload, "settings": {"save_gcode_to_library": invalid}})
                self.assertEqual(result.status_code, 400)

    def test_customise_creality_profile_in_gui_preserves_original(self):
        from django.core.files.base import ContentFile
        import hashlib
        original = b'{"name":"Original PLA","nozzle_temperature":["210"],"bed_temperature":["60"]}'
        asset = FileAsset(owner=self.owner, name="Original PLA.json", category="source",
                          metadata={"extension": ".json", "original_name": "Original PLA.json"})
        asset.file = ContentFile(original, name="creality-test-original.json")
        asset.save()
        profile = SlicerProfile.objects.create(
            owner=self.owner, file_asset=asset, engine="crealityprint",
            engine_version="7.3.0", kind="filament", name="Original PLA",
            content_sha256=hashlib.sha256(original).hexdigest(),
            status="candidate",
        )
        url = f"/api/printing/slicer/profiles/{profile.pk}/customise/"
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.owner)
        inspected = self.client.get(url)
        self.assertEqual(inspected.status_code, 200, inspected.content)
        self.assertEqual(inspected.json()["settings"]["nozzle_temperature"]["current"], 210)
        response = self.client.post(url, data=json.dumps({
            "name": "Custom PLA 220", "settings": {"nozzle_temperature": 220},
        }), content_type="application/json")
        self.assertEqual(response.status_code, 201, response.content)
        custom = SlicerProfile.objects.get(pk=response.json()["profile"]["id"])
        self.assertEqual(custom.engine, "crealityprint")
        self.assertEqual(custom.status, "candidate")
        self.assertNotEqual(custom.file_asset_id, profile.file_asset_id)
        with custom.file_asset.file.open("rb") as stream:
            self.assertEqual(json.load(stream)["nozzle_temperature"], ["220"])
        with asset.file.open("rb") as stream:
            self.assertEqual(stream.read(), original)
        self.assertEqual(self.client.post(url, data=json.dumps({
            "name": "Unsafe", "settings": {"post_process": 1},
        }), content_type="application/json").status_code, 400)

    def test_save_interactive_process_settings_creates_separate_reusable_profile(self):
        from django.core.files.base import ContentFile
        import hashlib

        original = json.dumps({
            "type": "process", "name": "0.20mm Quality",
            "layer_height": "0.2", "wall_loops": "2",
            "sparse_infill_density": "15%",
            "machine_start_gcode": "START_PRINT EXTRUDER_TEMP=220",
        }).encode()
        asset = FileAsset(owner=self.owner, name="0.20mm Quality.json", category="source",
                          metadata={"extension": ".json", "original_name": "0.20mm Quality.json"})
        asset.file = ContentFile(original, name="slicer-original-process.json")
        asset.save()
        source = SlicerProfile.objects.create(
            owner=self.owner, file_asset=asset, engine="orcaslicer",
            engine_version="2.4.2", kind="process", name="0.20mm Quality",
            content_sha256=hashlib.sha256(original).hexdigest(), status="verified",
        )
        url = f"/api/printing/slicer/profiles/{source.pk}/save-process/"
        payload = {"name": "Benchy Quality Custom",
                   "settings": {"layer_height": 0.16, "wall_loops": 3,
                                "sparse_infill_density": 20}}
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(url, data=json.dumps(payload),
                                          content_type="application/json").status_code, 403)
        self.client.force_login(self.owner)
        response = self.client.post(url, data=json.dumps(payload),
                                    content_type="application/json")
        self.assertEqual(response.status_code, 201, response.content)
        custom = SlicerProfile.objects.get(pk=response.json()["profile"]["id"])
        self.assertEqual(custom.status, "candidate")
        self.assertEqual(custom.engine_version, source.engine_version)
        self.assertEqual(custom.kind, "process")
        self.assertNotEqual(custom.file_asset_id, source.file_asset_id)
        with custom.file_asset.file.open("rb") as stream:
            edited = json.load(stream)
        self.assertEqual(edited["name"], "Benchy Quality Custom")
        self.assertEqual(edited["layer_height"], "0.16")
        self.assertEqual(edited["wall_loops"], "3")
        self.assertEqual(edited["sparse_infill_density"], "20%")
        self.assertEqual(edited["machine_start_gcode"], "START_PRINT EXTRUDER_TEMP=220")
        with asset.file.open("rb") as stream:
            self.assertEqual(stream.read(), original)
        self.assertTrue(SlicerProfile.objects.filter(
            owner=self.owner, kind="process", name="Benchy Quality Custom"
        ).exists())
        duplicate = self.client.post(url, data=json.dumps(payload), content_type="application/json")
        self.assertEqual(duplicate.status_code, 409)
        for key, value in (
            ("machine_start_gcode", "G28"),
            ("wall_loops", 2.5),
            ("layer_height", -1),
        ):
            with self.subTest(key=key):
                result = self.client.post(url, data=json.dumps({
                    "name": "Unsafe setting " + key, "settings": {key: value},
                }), content_type="application/json")
                self.assertEqual(result.status_code, 400, result.content)

    def test_native_defaults_are_owned_engine_version_and_kind_scoped(self):
        from django.core.files.base import ContentFile
        from django.db import IntegrityError
        from django.db import transaction as db_transaction
        import hashlib

        def add_profile(name, engine="crealityprint", version="7.3.0", kind="filament"):
            raw = json.dumps({"type": kind, "name": name}).encode()
            asset = FileAsset(owner=self.owner, name=name, category="source",
                              metadata={"extension": ".json", "original_name": name + ".json"})
            asset.file = ContentFile(raw, name=name.replace(" ", "_") + ".json")
            asset.save()
            return SlicerProfile.objects.create(owner=self.owner, file_asset=asset,
                 engine=engine, engine_version=version, kind=kind, name=name,
                 content_sha256=hashlib.sha256(raw).hexdigest())

        petg = add_profile("Generic PETG")
        pla = add_profile("Generic PLA")
        orca = add_profile("Generic PETG Orca", engine="orcaslicer")
        self.client.force_login(self.other)
        url = f"/api/printing/slicer/profiles/{petg.pk}/default/"
        self.assertEqual(self.client.post(url, json.dumps({"default": True}),
            content_type="application/json").status_code, 404)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(url, json.dumps({"default": True}),
            content_type="application/json").status_code, 200)
        self.assertTrue(SlicerProfile.objects.get(pk=petg.pk).is_default)
        other_url = f"/api/printing/slicer/profiles/{pla.pk}/default/"
        self.assertEqual(self.client.post(other_url, json.dumps({"default": True}),
            content_type="application/json").status_code, 200)
        self.assertFalse(SlicerProfile.objects.get(pk=petg.pk).is_default)
        self.assertTrue(SlicerProfile.objects.get(pk=pla.pk).is_default)
        orca_url = f"/api/printing/slicer/profiles/{orca.pk}/default/"
        self.assertEqual(self.client.post(orca_url, json.dumps({"default": True}),
            content_type="application/json").status_code, 200)
        self.assertTrue(SlicerProfile.objects.get(pk=orca.pk).is_default)
        self.assertEqual(self.client.post(other_url, json.dumps({"default": False}),
            content_type="application/json").status_code, 200)
        self.assertFalse(SlicerProfile.objects.get(pk=pla.pk).is_default)
        self.assertTrue(SlicerProfile.objects.get(pk=orca.pk).is_default)
        self.assertEqual(self.client.post(orca_url, json.dumps({"default": "yes"}),
            content_type="application/json").status_code, 400)

    def test_preview_requires_admin_and_never_reports_worker_installed(self):
        from unittest.mock import patch
        url = "/api/printing/slicer/engines/"
        with patch.dict("os.environ", {"MAKERVAULT_SLICER_WORKER_URL": ""}):
            self.client.force_login(self.owner)
            result = self.client.get(url)
            self.assertFalse(result.json()["preview_enabled"])
            self.assertFalse(result.json()["worker_configured"])
            self.owner.is_superuser = True
            self.owner.save(update_fields=["is_superuser"])
            result = self.client.get(url)
            self.assertTrue(result.json()["preview_enabled"])
            self.assertFalse(result.json()["worker_configured"])
            self.assertFalse(result.json()["deployment_enabled"])

    def test_engine_summary_verifies_health_without_loading_engine_details(self):
        from unittest.mock import patch

        self.client.force_login(self.owner)
        with patch.dict("os.environ", {"MAKERVAULT_SLICER_WORKER_URL": "http://worker:8088"}), patch(
            "core.slicer_api.verified_installation",
            return_value={"anycubicslicernext": {"version": "2.0.0.7"}},
        ) as verify, patch("core.slicer_api.engine_catalogue") as catalogue:
            response = self.client.get("/api/printing/slicer/engines/?summary=1")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "worker_configured": True,
            "worker_status": "ready",
            "can_verify_profiles": False,
            "deployment_enabled": True,
            "preview_enabled": False,
        })
        verify.assert_called_once()
        catalogue.assert_not_called()

    def test_cura_and_anycubic_installer_reads_can_overlap(self):
        from threading import Event
        from unittest.mock import patch

        self.client.force_login(self.owner)
        self.owner.is_superuser = True
        self.owner.save(update_fields=["is_superuser"])
        cura_entered = Event()
        anycubic_entered = Event()

        def cura_inventory():
            cura_entered.set()
            self.assertTrue(anycubic_entered.wait(3))
            return [{"version": "5.14.1", "status": "baseline_qualified"}], "5.14.1"

        def installer_status(method, path):
            self.assertEqual((method, path), ("GET", "/status"))
            self.assertTrue(cura_entered.wait(3))
            anycubic_entered.set()
            return {}

        with patch("core.slicer_api.verified_installation", return_value={
            "anycubicslicernext": {"version": "2.0.0.7"},
        }), patch("core.slicer_cura_preview_contract.cura_workbench_enabled", return_value=True), patch(
            "core.slicer_cura_catalogue_api.cura_runtime_inventory", side_effect=cura_inventory,
        ), patch("core.slicer_engine_installer_client.installer_request", side_effect=installer_status) as status:
            response = self.client.get("/api/printing/slicer/engines/")
        self.assertEqual(response.status_code, 200)
        rows = {row["key"]: row for row in response.json()["engines"]}
        self.assertEqual(rows["cura"]["cura_selected_version"], "5.14.1")
        self.assertTrue(rows["anycubicslicernext"]["available"])
        self.assertFalse(rows["anycubicslicernext"]["native_3mf_reviewed"])
        status.assert_called_once()

    def test_slicer_reports_signed_cura_inventory_without_generic_worker_admission(self):
        from unittest.mock import patch
        url = "/api/printing/slicer/engines/"
        self.owner.is_superuser = True
        self.owner.save(update_fields=["is_superuser"])
        self.client.force_login(self.owner)
        receipt = "a" * 64
        inventory = {"engine": "cura", "status": "preview_only", "versions": [
            {"version": "5.14.1", "status": "baseline_qualified", "candidate_only": True,
             "source_receipt_sha256": receipt},
            {"version": "5.14.0", "status": "invalid", "candidate_only": True},
        ]}
        selected = {"engine": "cura", "status": "preview_only", "selection": {
            "version": "5.14.1", "candidate_only": True, "source_receipt_sha256": receipt,
        }}
        with patch.dict("os.environ", {"MAKERVAULT_CURA_PREVIEW_SLICING": "1",
                                      "MAKERVAULT_SLICER_WORKER_URL": ""}), patch(
            "core.slicer_cura_catalogue_api.installer_request", side_effect=[inventory, selected],
        ):
            result = self.client.get(url).json()
        cura = next(row for row in result["engines"] if row["key"] == "cura")
        self.assertEqual(cura["cura_installed_versions"], ["5.14.1"])
        self.assertEqual(cura["cura_selected_version"], "5.14.1")
        self.assertFalse(cura["available"])
        self.assertFalse(result["worker_configured"])

    def test_optional_slicer_deployment_reports_absent_or_unavailable(self):
        from unittest.mock import patch

        self.client.force_login(self.owner)
        url = "/api/printing/slicer/engines/"
        with patch.dict("os.environ", {"MAKERVAULT_SLICER_WORKER_URL": ""}):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertFalse(response.json()["deployment_enabled"])
            self.assertFalse(response.json()["worker_configured"])

        # A configured worker URL is not evidence of an installed/approved engine.
        with patch.dict("os.environ", {"MAKERVAULT_SLICER_WORKER_URL": "http://slicer-worker:8088"}):
            with patch("core.slicer_api.verified_installation", return_value={}):
                response = self.client.get(url)
                self.assertTrue(response.json()["deployment_enabled"])
                self.assertFalse(response.json()["worker_configured"])

        with patch.dict("os.environ", {"MAKERVAULT_SLICER_WORKER_URL": "http://slicer-worker:8088"}):
            with patch("core.slicer_api.verified_installation", return_value={
                "orcaslicer": {"version": "2.4.2", "enabled": True, "verified": True}
            }):
                response = self.client.get(url)
                self.assertTrue(response.json()["deployment_enabled"])
                self.assertTrue(response.json()["worker_configured"])

    def test_engine_inventory_distinguishes_unreachable_worker_from_empty_worker(self):
        from unittest.mock import patch
        self.client.force_login(self.owner)
        url = "/api/printing/slicer/engines/"
        digest = "sha256:" + "a" * 64
        with patch.dict("os.environ", {
            "MAKERVAULT_SLICER_WORKER_URL": "http://slicer-worker:8088",
            "MAKERVAULT_SLICER_WORKER_IMAGE": digest,
            "MAKERVAULT_SLICER_ENGINE_IMAGE_DIGEST": digest,
            "MAKERVAULT_SLICER_INSTALLER_URL": "http://slicer-worker:8091",
        }):
            with patch("core.slicer_execution.health", side_effect=ValueError("DNS failed")):
                result = self.client.get(url).json()
                self.assertEqual(result["worker_status"], "unreachable")
                self.assertTrue(all(row["status"] == "unknown" for row in result["engines"]))
            with patch("core.slicer_execution.health", return_value={"ready": True, "engines": {}}):
                result = self.client.get(url).json()
                self.assertEqual(result["worker_status"], "ready")
                self.assertFalse(result["worker_configured"])
                self.assertTrue(all(row["status"] != "unknown" for row in result["engines"]))

    def test_read_only_mesh_inspection_requires_ownership_and_valid_stl(self):
        from django.core.files.base import ContentFile
        stl = (b"solid sample\nfacet normal 0 0 1\nouter loop\n"
               b"vertex 0 0 0\nvertex 10 0 0\nvertex 0 10 2\n"
               b"endloop\nendfacet\nendsolid sample\n")
        self.input_asset.file = ContentFile(stl, name="part.stl")
        self.input_asset.save(update_fields=["file"])
        self.client.force_login(self.owner)
        url = f"/api/printing/slicer/meshes/{self.input_asset.pk}/inspection/"
        result = self.client.get(url)
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(result.json()["mesh"]["size_mm"], [10, 10, 2])
        self.assertEqual(result.json()["mesh"]["printer_fit"], "not_checked")
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.owner)
        self.input_asset.file.save("part.stl", ContentFile(b"not an STL"), save=True)
        self.assertEqual(self.client.get(url).status_code, 422)

    def test_object_process_overrides_are_instance_scoped_and_saved_in_draft(self):
        self.client.force_login(self.owner)
        first = {
            "instance_id": str(uuid.uuid4()), "asset_id": str(self.input_asset.pk),
            "x_mm": 0, "y_mm": 0, "rotation_deg": 0,
            "scale_percent": 100, "color": "#58b5e4",
            "process_overrides": {"wall_loops": 5, "enable_support": "1"},
        }
        second = {
            **first, "instance_id": str(uuid.uuid4()), "x_mm": 25,
            "process_overrides": {"wall_loops": 2},
        }
        response = self.post({**self.payload, "settings": {
            "plate_objects": [first, second],
        }})
        self.assertEqual(response.status_code, 201, response.content)
        job = SliceJob.objects.get(pk=response.json()["job"]["id"])
        stored = job.settings["plate_objects"]
        self.assertEqual(stored[0]["process_overrides"], {
            "wall_loops": 5, "enable_support": "1",
        })
        self.assertEqual(stored[1]["process_overrides"], {"wall_loops": 2})
        self.assertNotEqual(stored[0]["instance_id"], stored[1]["instance_id"])

        from core.slicer_execution import _validate_plate_execution, SlicerExecutionError
        # The real Orca two-cube fixture verifies wall/infill overrides.
        # Support toggles remain blocked pending their own engine verification.
        job.engine = "orcaslicer"
        with self.assertRaisesRegex(SlicerExecutionError, "not passed real Orca"):
            _validate_plate_execution(job)
        for saved in stored:
            saved["process_overrides"].pop("enable_support", None)
        job.settings["plate_objects"] = stored
        # The API draft deliberately has no native printer profile selected.
        # Mock its profile geometry to isolate per-object admission here.
        from types import SimpleNamespace
        from unittest.mock import patch
        validation_job = SimpleNamespace(
            settings=job.settings, engine="orcaslicer",
            printer_profile_id="fixture-printer",
            printer_profile=SimpleNamespace(kind="printer"),
        )
        with patch("core.slicer_execution.trusted_plate_dimensions", return_value=(220, 220)):
            self.assertTrue(_validate_plate_execution(validation_job))

    def test_material_slot_mapping_is_advisory_and_persists_across_draft_load(self):
        self.client.force_login(self.owner)
        instance = {
            "instance_id": str(uuid.uuid4()), "asset_id": str(self.input_asset.pk),
            "x_mm": 0, "y_mm": 0, "rotation_deg": 0,
            "scale_percent": 100, "color": "#58b5e4",
            "material_slot": {
                "printer_id": str(self.printer.pk),
                "slot_id": "cfs-slot-1",
                "slot_index": 0,
            },
        }
        response = self.post({**self.payload, "settings": {"plate_objects": [instance]}})
        self.assertEqual(response.status_code, 201, response.content)
        job = SliceJob.objects.get(pk=response.json()["job"]["id"])
        self.assertEqual(job.settings["plate_objects"][0]["material_slot"],
                         instance["material_slot"])
        self.assertEqual(job.filament_preset, self.payload["filament_preset"])

        for invalid in (
            {"printer_id": str(self.printer.pk), "slot_id": "A", "slot_index": -1},
            {"printer_id": str(self.printer.pk), "slot_id": "A", "slot_index": True},
            {"printer_id": str(self.printer.pk), "slot_id": "A", "slot_index": 0,
             "trusted_spool_id": "forged"},
        ):
            rejected = self.post({**self.payload, "settings": {
                "plate_objects": [{**instance, "material_slot": invalid}],
            }})
            self.assertEqual(rejected.status_code, 400, rejected.content)

    def test_native_tool_bindings_roundtrip_and_do_not_infer_physical_slot_order(self):
        self.client.force_login(self.owner)
        instance = {
            "instance_id": str(uuid.uuid4()), "asset_id": str(self.input_asset.pk),
            "x_mm": 0, "y_mm": 0, "rotation_deg": 0, "scale_percent": 100,
            "color": "#58b5e4",
            "material_slot": {"printer_id": str(self.printer.pk),
                              "slot_id": "bay-4", "slot_index": 3},
        }
        routing = [{"slot_id": "bay-4", "tool_index": 0},
                   {"slot_id": "bay-1", "tool_index": 1}]
        result = self.post({**self.payload, "settings": {
            "plate_objects": [instance],
            "material_tool_bindings": routing,
            "material_topology": "single_nozzle_changer",
        }})
        self.assertEqual(result.status_code, 201, result.content)
        saved = SliceJob.objects.get(pk=result.json()["job"]["id"]).settings
        self.assertEqual(saved["material_tool_bindings"], routing)
        self.assertEqual(saved["material_topology"], "single_nozzle_changer")
        # Draft mappings reflect explicit reported/capability data rather than
        # a legacy sixteen-tool UI ceiling. Native slice validation stays separate.
        extended = [{"slot_id": f"reported-bay-{index}", "tool_index": index}
                    for index in range(20)]
        accepted = self.post({**self.payload, "settings": {
            "plate_objects": [instance],
            "material_tool_bindings": extended,
            "material_topology": "single_nozzle_changer",
        }})
        self.assertEqual(accepted.status_code, 201, accepted.content)
        self.assertEqual(SliceJob.objects.get(pk=accepted.json()["job"]["id"]).settings[
            "material_tool_bindings"], extended)
        for invalid in (
            [{"slot_id": "bay-4", "tool_index": True}],
            [{"slot_id": "bay-4", "tool_index": -1}],
            [{"slot_id": "bay-4", "tool_index": 1024}],
            [{"slot_id": "bay-4", "tool_index": 0},
             {"slot_id": "bay-1", "tool_index": 0}],
            [{"slot_id": "bay-4", "tool_index": 0, "commands": "T3"}],
        ):
            with self.subTest(invalid=invalid):
                rejected = self.post({**self.payload, "settings": {
                    "plate_objects": [instance],
                    "material_tool_bindings": invalid,
                }})
                self.assertEqual(rejected.status_code, 400, rejected.content)

    def test_invalid_object_setting_is_rejected_before_draft_creation(self):
        self.client.force_login(self.owner)
        obj = {
            "instance_id": str(uuid.uuid4()), "asset_id": str(self.input_asset.pk),
            "x_mm": 0, "y_mm": 0, "rotation_deg": 0,
            "scale_percent": 100, "color": "#58b5e4",
            "process_overrides": {"machine_start_gcode": "M104 S300"},
        }
        response = self.post({**self.payload, "settings": {"plate_objects": [obj]}})
        self.assertEqual(response.status_code, 400, response.content)

    def test_visual_multi_stl_plate_requires_native_profiles_before_slicing(self):
        from core.slicer_execution import SlicerExecutionError, validate_scheduling
        self.client.force_login(self.owner)
        second = FileAsset.objects.create(
            owner=self.owner, name="second.stl", category="mesh",
            metadata={"extension": ".stl", "original_name": "second.stl"},
        )
        instances = [
            {"instance_id": str(uuid.uuid4()), "asset_id": str(self.input_asset.pk),
             "x_mm": 0, "y_mm": 0, "rotation_deg": 0, "scale_percent": 100,
             "color": "#58b5e4"},
            {"instance_id": str(uuid.uuid4()), "asset_id": str(second.pk),
             "x_mm": 25, "y_mm": 30, "rotation_deg": 90, "scale_percent": 80,
             "color": "#f59e0b"},
        ]
        result = self.post({**self.payload, "settings": {"plate_objects": instances}})
        self.assertEqual(result.status_code, 201, result.content)
        row = SliceJob.objects.get(pk=result.json()["job"]["id"])
        self.assertEqual(len(row.settings["plate_objects"]), 2)
        self.assertEqual(row.settings["plate_objects"][1]["rotation_deg"], 90.0)
        self.assertFalse(result.json()["job"]["can_slice"])
        with self.assertRaisesRegex(SlicerExecutionError, "native printer profile"):
            validate_scheduling(row, {"prusaslicer": {"enabled": True, "verified": True}})
        self.assertEqual(self.client.post(f"{self.url}{row.pk}/start/").status_code, 409)

    def test_elevation_is_saved_as_a_bounded_plate_coordinate(self):
        self.client.force_login(self.owner)
        item = {
            "instance_id": str(uuid.uuid4()), "asset_id": str(self.input_asset.pk),
            "x_mm": 0, "y_mm": 0, "z_mm": 15,
            "rotation_deg": 0, "scale_percent": 100, "color": "#58b5e4",
        }
        response = self.post({**self.payload, "settings": {"plate_objects": [item]}})
        self.assertEqual(response.status_code, 201, response.content)
        saved = SliceJob.objects.get(pk=response.json()["job"]["id"])
        self.assertEqual(saved.settings["plate_objects"][0]["z_mm"], 15.0)
        for bad in (-1, 1001, "15", True):
            invalid = self.post({**self.payload, "settings": {
                "plate_objects": [{**item, "z_mm": bad}],
            }})
            self.assertEqual(invalid.status_code, 400, invalid.content)

    def test_logical_assembly_id_round_trips_without_merging_meshes(self):
        self.client.force_login(self.owner)
        group_id = "assembly:" + str(uuid.uuid4())
        first = {
            "instance_id": str(uuid.uuid4()), "asset_id": str(self.input_asset.pk),
            "x_mm": 0, "y_mm": 0, "rotation_deg": 0, "scale_percent": 100,
            "color": "#58b5e4", "assembly_id": group_id,
        }
        second = {**first, "instance_id": str(uuid.uuid4()), "x_mm": 25}
        response = self.post({**self.payload, "settings": {"plate_objects": [first, second]}})
        self.assertEqual(response.status_code, 201, response.content)
        saved = SliceJob.objects.get(pk=response.json()["job"]["id"]).settings["plate_objects"]
        self.assertEqual([row["assembly_id"] for row in saved], [group_id, group_id])
        self.assertNotEqual(saved[0]["instance_id"], saved[1]["instance_id"])
        first["assembly_id"] = "not-an-assembly-id"
        invalid = self.post({**self.payload, "settings": {"plate_objects": [first]}})
        self.assertEqual(invalid.status_code, 400, invalid.content)

    def test_plate_label_is_saved_without_affecting_native_slicing_settings(self):
        self.client.force_login(self.owner)
        instance = {
            "instance_id": str(uuid.uuid4()), "asset_id": str(self.input_asset.pk),
            "x_mm": 0, "y_mm": 0, "rotation_deg": 0,
            "scale_percent": 100, "color": "#ffffff",
        }
        payload = {**self.payload, "settings": {
            "plate_objects": [instance], "plate_label": "Prototype A",
        }}
        response = self.post(payload)
        self.assertEqual(response.status_code, 201, response.content)
        row = SliceJob.objects.get(pk=response.json()["job"]["id"])
        self.assertEqual(row.settings["plate_label"], "Prototype A")
        self.assertEqual(response.json()["job"]["settings"]["plate_label"], "Prototype A")

        for invalid in ("", "a" * 65, "Bad\nPlate", 42):
            with self.subTest(invalid=invalid):
                payload["settings"]["plate_label"] = invalid
                self.assertEqual(self.post(payload).status_code, 400)
        payload["settings"]["plate_label"] = "Safe · Plate 1"
        self.assertEqual(self.post(payload).status_code, 201)

    def test_plate_only_draft_uses_first_model_without_separate_stl_selection(self):
        self.client.force_login(self.owner)
        uploaded = FileAsset.objects.create(
            owner=self.owner, name="New upload.stl", category="mesh",
            metadata={"extension": ".stl", "original_name": "New upload.stl"},
        )
        plate = [{
            "instance_id": str(uuid.uuid4()), "asset_id": str(uploaded.pk),
            "x_mm": 0, "y_mm": 0, "rotation_deg": 0,
            "scale_percent": 100, "color": "#f59e0b",
        }]
        payload = {key: value for key, value in self.payload.items()
                   if key != "input_asset_id"}
        payload["settings"] = {"plate_objects": plate}
        created = self.post(payload)
        self.assertEqual(created.status_code, 201, created.content)
        row = SliceJob.objects.get(pk=created.json()["job"]["id"])
        self.assertEqual(row.input_asset_id, uploaded.pk)
        self.assertEqual(row.settings["plate_objects"][0]["asset_id"], str(uploaded.pk))

        # A stale top-level selection cannot silently replace the visible plate.
        mismatch = self.post({**payload, "input_asset_id": str(self.input_asset.pk)})
        self.assertEqual(mismatch.status_code, 400, mismatch.content)

        # No chosen model remains invalid rather than selecting another file.
        missing = self.post({**payload, "settings": {"save_gcode_to_library": False}})
        self.assertEqual(missing.status_code, 400, missing.content)

    def test_visual_plate_rejects_foreign_files_and_untrusted_settings(self):
        self.client.force_login(self.owner)
        foreign = FileAsset.objects.create(
            owner=self.other, name="not-yours.stl", category="mesh",
            metadata={"extension": ".stl"},
        )
        valid = {"instance_id": str(uuid.uuid4()), "asset_id": str(self.input_asset.pk),
                 "x_mm": 0, "y_mm": 0, "rotation_deg": 0, "scale_percent": 100,
                 "color": "#58b5e4"}
        for obj in (
            {**valid, "asset_id": str(foreign.pk)},
            {**valid, "x_mm": float("inf")},
            {**valid, "scale_percent": 0},
            {**valid, "scale_xyz_percent": [0, 100, 100]},
            {**valid, "scale_xyz_percent": [100, 401, 100]},
            {**valid, "scale_xyz_percent": [100, True, 100]},
            {**valid, "scale_xyz_percent": [100, 100]},
            {**valid, "scale_xyz_percent": "100,100,100"},
            {**valid, "rotation_xyz_deg": [90]},
            {**valid, "rotation_xyz_deg": [90, 0, 20]},
            {**valid, "rotation_xyz_deg": [float("inf"), 0]},
            {**valid, "rotation_xyz_deg": [True, 0]},
            {**valid, "rotation_xyz_deg": "90,0"},
            {**valid, "color": "#red"},
            {**valid, "script": "M112"},
        ):
            with self.subTest(instance=obj):
                response = self.post({**self.payload, "settings": {"plate_objects": [obj]}})
                self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(SliceJob.objects.count(), 0)

    def test_lay_on_face_xyz_tilt_round_trips_through_slice_job(self):
        self.client.force_login(self.owner)
        source = {
            "instance_id": str(uuid.uuid4()), "asset_id": str(self.input_asset.pk),
            "x_mm": 0, "y_mm": 0, "rotation_deg": -35.123,
            "rotation_xyz_deg": [90, -15.5], "scale_percent": 100,
            "color": "#58b5e4",
        }
        response = self.post({**self.payload, "settings": {"plate_objects": [source]}})
        self.assertEqual(response.status_code, 201, response.content)
        saved = SliceJob.objects.get(pk=response.json()["job"]["id"])
        self.assertEqual(saved.settings["plate_objects"][0]["rotation_xyz_deg"], [90.0, -15.5])
        self.assertEqual(saved.settings["plate_objects"][0]["rotation_deg"], -35.123)

    def test_individual_xyz_scale_is_saved_without_changing_legacy_uniform_drafts(self):
        self.client.force_login(self.owner)
        source = {
            "instance_id": str(uuid.uuid4()), "asset_id": str(self.input_asset.pk),
            "x_mm": 0, "y_mm": 0, "rotation_deg": 90,
            "scale_percent": 100, "scale_xyz_percent": [150, 50, 200],
            "color": "#58b5e4",
        }
        result = self.post({**self.payload, "settings": {"plate_objects": [source]}})
        self.assertEqual(result.status_code, 201, result.content)
        job = SliceJob.objects.get(pk=result.json()["job"]["id"])
        self.assertEqual(job.settings["plate_objects"][0]["scale_xyz_percent"], [150.0, 50.0, 200.0])
        self.assertEqual(job.settings["plate_objects"][0]["scale_percent"], 100.0)

    def test_workflow_mode_persists_and_rejects_invalid_values(self):
        self.client.force_login(self.owner)
        for workflow in ("setup", "quick", "interactive"):
            with self.subTest(workflow=workflow):
                response = self.post({
                    **self.payload, "settings": {"workflow": workflow}
                })
                self.assertEqual(response.status_code, 201, response.content)
                job = SliceJob.objects.get(pk=response.json()["job"]["id"])
                self.assertEqual(job.settings["workflow"], workflow)
        for workflow in ("background", 10, [], {}, None):
            with self.subTest(invalid=workflow):
                response = self.post({
                    **self.payload, "settings": {"workflow": workflow}
                })
                self.assertEqual(response.status_code, 400, response.content)
        # Existing clients without an explicit workflow remain editable in
        # the interactive flow, with no automatic library promotion.
        legacy = self.post()
        self.assertEqual(legacy.status_code, 201, legacy.content)
        job = SliceJob.objects.get(pk=legacy.json()["job"]["id"])
        self.assertEqual(job.settings["workflow"], "interactive")
        self.assertFalse(job.settings["save_gcode_to_library"])

    def test_inert_draft_lifecycle_and_engine_catalogue(self):
        self.client.force_login(self.owner)
        engines = self.client.get("/api/printing/slicer/engines/")
        self.assertEqual(engines.status_code, 200)
        # CI is unconfigured, but staging intentionally has the approved
        # isolated slicer worker enabled. Drafts remain inert in either case.
        self.assertIsInstance(engines.json()["worker_configured"], bool)
        self.assertIsInstance(engines.json()["engines"][0]["available"], bool)
        created = self.post()
        self.assertEqual(created.status_code, 201, created.content)
        job = SliceJob.objects.get(id=created.json()["job"]["id"])
        self.assertEqual(job.status, "draft")
        self.assertEqual(job.progress, 0)
        self.assertIsNone(job.output_asset_id)
        self.assertEqual(self.client.get(self.url).json()["jobs"][0]["id"], str(job.pk))
        detail = self.client.get(f"{self.url}{job.pk}/")
        self.assertEqual(detail.status_code, 200)
        # Availability reflects the installed worker and engine approval,
        # not whether creating a draft automatically submitted it.
        self.assertIsInstance(detail.json()["execution_available"], bool)
        self.assertEqual(SliceJob.objects.get(pk=job.pk).status, "draft")
        self.assertIsNone(SliceJob.objects.get(pk=job.pk).output_asset_id)

    def test_stl_extension_is_taken_from_metadata_not_display_title(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.post().status_code, 201)
        self.input_asset.metadata = {"extension": ".3mf", "original_name": "part.3mf"}
        self.input_asset.save(update_fields=["metadata"])
        self.assertEqual(self.post().status_code, 400)

    def test_drafts_are_owner_scoped_even_when_id_known(self):
        self.client.force_login(self.owner)
        created = self.post()
        job_id = created.json()["job"]["id"]
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.url).json()["jobs"], [])
        self.assertEqual(self.client.get(f"{self.url}{job_id}/").status_code, 404)
        self.assertEqual(self.client.delete(f"{self.url}{job_id}/").status_code, 404)
        self.assertEqual(self.post().status_code, 403)

    def test_cross_owner_assets_and_printer_are_rejected(self):
        alien = FileAsset.objects.create(owner=self.other, name="private.stl", category="mesh")
        self.client.force_login(self.owner)
        self.assertEqual(self.post({**self.payload, "input_asset_id": str(alien.pk)}).status_code, 400)
        self.assertEqual(SliceJob.objects.count(), 0)
        self.assertEqual(self.post({**self.payload, "printer_id": str(uuid.uuid4())}).status_code, 400)

    def test_native_profile_selection_requires_matching_ownership_version_and_kind(self):
        source = FileAsset.objects.create(
            owner=self.owner, name="Saved native profiles", category="source",
            metadata={"extension": ".ini"},
        )
        profiles = {}
        for kind, label in (
            ("printer", "Generic FDM"),
            ("filament", "Generic PLA"),
            ("process", "0.20mm Quality"),
        ):
            profiles[kind] = SlicerProfile.objects.create(
                owner=self.owner, engine="prusaslicer", engine_version="2.9.4",
                kind=kind, name=label, file_asset=source,
                content_sha256="b" * 64,
            )
        self.client.force_login(self.owner)
        linked = {
            **self.payload,
            **{kind + "_profile_id": str(profile.pk) for kind, profile in profiles.items()},
        }
        created = self.post(linked)
        self.assertEqual(created.status_code, 201, created.content)
        row = SliceJob.objects.get(pk=created.json()["job"]["id"])
        self.assertEqual(row.printer_profile_id, profiles["printer"].pk)
        self.assertEqual(row.filament_profile_id, profiles["filament"].pk)
        self.assertEqual(row.process_profile_id, profiles["process"].pk)
        self.assertEqual(row.status, "draft")
        self.assertEqual(self.post({**linked, "engine_version": "2.9.7"}).status_code, 400)
        self.assertEqual(self.post({**linked, "printer_preset": "Different label"}).status_code, 400)
        foreign_source = FileAsset.objects.create(owner=self.other, name="Other.ini", category="source")
        foreign = SlicerProfile.objects.create(
            owner=self.other, engine="prusaslicer", engine_version="2.9.4",
            kind="printer", name="Generic FDM", file_asset=foreign_source,
            content_sha256="c" * 64,
        )
        self.assertEqual(self.post({**linked, "printer_profile_id": str(foreign.pk)}).status_code, 400)

    def test_assigned_cfs_slot_native_profile_overrides_main_filament(self):
        source = FileAsset.objects.create(
            owner=self.owner, name="Native presets", category="source",
            metadata={"extension": ".json"},
        )
        def profile(kind, name):
            return SlicerProfile.objects.create(
                owner=self.owner, engine="orcaslicer", engine_version="2.5.0",
                kind=kind, name=name, file_asset=source,
                content_sha256="b" * 64,
            )
        printer = profile("printer", "Creality K2 0.4 nozzle")
        process = profile("process", "0.20mm Standard")
        main = profile("filament", "Generic PLA Matte @System")
        slot_abs = profile("filament", "CR-ABS @Creality K2")
        model = {
            "instance_id": str(uuid.uuid4()), "asset_id": str(self.input_asset.pk),
            "x_mm": 0, "y_mm": 0, "rotation_deg": 0, "scale_percent": 100,
            "color": "#000000",
            "material_slot": {
                "printer_id": str(self.printer.pk),
                "slot_id": "cfs-abs-slot-2", "slot_index": 1,
            },
        }
        self.client.force_login(self.owner)
        payload = {
            **self.payload, "engine": "orcaslicer", "engine_version": "2.5.0",
            "printer_preset": printer.name, "printer_profile_id": str(printer.pk),
            "filament_preset": main.name, "filament_profile_id": str(main.pk),
            "process_preset": process.name, "process_profile_id": str(process.pk),
            "settings": {
                "plate_objects": [model],
                "slot_filament_profiles": [
                    {"slot_id": "cfs-abs-slot-2", "profile_id": str(slot_abs.pk)},
                ],
            },
        }
        response = self.post(payload)
        self.assertEqual(response.status_code, 201, response.content)
        job = SliceJob.objects.get(pk=response.json()["job"]["id"])
        self.assertEqual(job.filament_profile_id, slot_abs.pk)
        self.assertEqual(job.filament_preset, slot_abs.name)
        self.assertNotEqual(job.filament_profile_id, main.pk)
        self.assertEqual(job.settings["slot_filament_profiles"][0]["profile_id"], str(slot_abs.pk))

    def test_slot_profile_inheritance_for_generic_drafts_never_bypasses_cura_admission(self):
        source = FileAsset.objects.create(
            owner=self.owner, name="Engine native profiles", category="source",
            metadata={"extension": ".json"},
        )
        self.client.force_login(self.owner)
        # Generic draft/profile inheritance cannot create a signed Cura job.
        # This does NOT claim that all generic engines can execute yet.
        for engine, version in (
            ("orcaslicer", "2.5.0"),
            ("crealityprint", "7.3.0"),
            ("prusaslicer", "2.9.4"),
            ("bambustudio", "2.5.0"),
            ("snapmakerorca", "2.5.0"),
            ("elegooslicer", "1.0.0"),
            ("cura", "5.0.0"),
            ("anycubicslicernext", "1.0.0"),
        ):
            with self.subTest(engine=engine):
                def make(kind, name):
                    return SlicerProfile.objects.create(
                        owner=self.owner, engine=engine, engine_version=version,
                        kind=kind, name=name, file_asset=source,
                        content_sha256="b" * 64,
                    )
                printer = make("printer", "Test " + engine)
                process = make("process", "Standard " + engine)
                main = make("filament", "Generic PLA " + engine)
                slot = make("filament", "ABS " + engine)
                assigned_id = "material-bay-2"
                model = {
                    "instance_id": str(uuid.uuid4()),
                    "asset_id": str(self.input_asset.pk),
                    "x_mm": 0, "y_mm": 0, "rotation_deg": 0,
                    "scale_percent": 100, "color": "#121212",
                    "material_slot": {
                        "printer_id": str(self.printer.pk),
                        "slot_id": assigned_id, "slot_index": 1,
                    },
                }
                payload = {
                    **self.payload, "engine": engine, "engine_version": version,
                    "printer_preset": printer.name, "printer_profile_id": str(printer.pk),
                    "filament_preset": main.name, "filament_profile_id": str(main.pk),
                    "process_preset": process.name, "process_profile_id": str(process.pk),
                    "settings": {
                        "plate_objects": [model],
                        "slot_filament_profiles": [
                            {"slot_id": "unused-bay", "profile_id": str(main.pk)},
                            {"slot_id": assigned_id, "profile_id": str(slot.pk)},
                        ],
                    },
                }
                response = self.post(payload)
                if engine == "cura":
                    self.assertEqual(response.status_code, 400, response.content)
                    self.assertFalse(SliceJob.objects.filter(engine="cura").exists())
                    continue
                self.assertEqual(response.status_code, 201, response.content)
                job = SliceJob.objects.get(pk=response.json()["job"]["id"])
                self.assertEqual(job.filament_profile_id, slot.pk)
                self.assertEqual(job.filament_preset, slot.name)
                self.assertNotEqual(job.filament_profile_id, main.pk)
                self.assertEqual(job.settings["slot_filament_profiles"][1]["slot_id"], assigned_id)

    def test_rejects_untrusted_execution_fields_and_profile_paths(self):
        self.client.force_login(self.owner)
        for patch in (
            {"command": "rm -rf /"},
            {"settings": {"shell": "true"}},
            {"printer_preset": "../root/profile.ini"},
            {"filament_preset": "--export-gcode"},
            {"engine": "/usr/bin/python"},
            {"input_asset_id": "not-a-uuid"},
            {"nozzle_mm": "NaN"},
            {"nozzle_mm": "999"},
        ):
            with self.subTest(patch=patch):
                self.assertEqual(self.post({**self.payload, **patch}).status_code, 400)
        self.assertEqual(SliceJob.objects.count(), 0)

    def test_legacy_named_bed_draft_requires_a_verified_default_before_queueing(self):
        from unittest.mock import patch

        self.client.force_login(self.owner)
        profile = SlicerProfile.objects.create(
            owner=self.owner, file_asset=self.input_asset, engine="orcaslicer",
            engine_version="2.5.3", kind="printer", name="Legacy fixture",
            content_sha256="0" * 64,
        )
        job = SliceJob.objects.create(
            owner=self.owner, printer=self.printer, input_asset=self.input_asset,
            engine="orcaslicer", engine_version="2.5.3", printer_profile=profile,
            printer_preset=profile.name, filament_preset="PLA", process_preset="Standard",
            status="draft", nozzle_mm="0.4", plate="default",
        )
        url = f"{self.url}{job.pk}/start/"
        with (patch("core.slicer_execution.verified_installation", return_value={"orcaslicer": {}}),
              patch("core.slicer_execution.validate_scheduling", return_value=True),
              patch("core.slicer_execution.inspect_engine_plates") as inspect,
              patch("core.slicer_execution.publish_queued_slice") as publish):
            inspect.return_value = {"default": None}
            result = self.client.post(url)
            self.assertEqual(result.status_code, 409, result.content)
            self.assertIn("choose the fitted build plate", result.json()["error"])
            job.refresh_from_db()
            self.assertEqual((job.status, job.plate), ("draft", "default"))
            publish.assert_not_called()

            inspect.return_value = {"default": "high_temp"}
            result = self.client.post(url)
            self.assertEqual(result.status_code, 202, result.content)
            self.assertEqual(result.json()["job"]["plate"], "high_temp")
            job.refresh_from_db()
            self.assertEqual((job.status, job.plate), ("queued", "high_temp"))
            publish.assert_called_once()

    def test_executable_start_fails_closed_without_approved_worker(self):
        self.client.force_login(self.owner)
        job_id = self.post().json()["job"]["id"]
        response = self.client.post(f"{self.url}{job_id}/start/", "{}", content_type="application/json")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(SliceJob.objects.get(pk=job_id).status, "draft")

    def test_queued_job_fails_without_verified_worker_instead_of_sticking(self):
        from core.slicer_execution import process_queued_job
        from unittest.mock import patch
        self.client.force_login(self.owner)
        job_id = self.post().json()["job"]["id"]
        SliceJob.objects.filter(pk=job_id).update(status="queued")
        with patch("core.slicer_execution.verified_installation", return_value={}):
            result = process_queued_job(job_id)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(SliceJob.objects.get(pk=job_id).status, "failed")

    def test_cancel_queued_job_does_not_run_or_change_printer(self):
        from core.slicer_execution import process_queued_job
        from core.models import PrinterGcodeSubmission
        self.client.force_login(self.owner)
        job_id = self.post().json()["job"]["id"]
        self.owner.user_permissions.add(Permission.objects.get(codename="change_slicejob"))
        self.client.force_login(self.owner)
        SliceJob.objects.filter(pk=job_id).update(status="queued")
        count = PrinterGcodeSubmission.objects.count()
        result = self.client.post(f"{self.url}{job_id}/cancel/", "{}", content_type="application/json")
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(result.json()["job"]["status"], "cancelled")
        self.assertEqual(process_queued_job(job_id)["status"], "skipped")
        self.assertEqual(PrinterGcodeSubmission.objects.count(), count)
        self.assertEqual(self.client.post(f"{self.url}{job_id}/start/").status_code, 409)

    def test_cannot_cancel_running_job_or_another_owners_job(self):
        self.client.force_login(self.owner)
        job_id = self.post().json()["job"]["id"]
        self.owner.user_permissions.add(Permission.objects.get(codename="change_slicejob"))
        self.client.force_login(self.owner)
        SliceJob.objects.filter(pk=job_id).update(status="running")
        self.assertEqual(self.client.post(f"{self.url}{job_id}/cancel/").status_code, 409)
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(f"{self.url}{job_id}/cancel/").status_code, 404)

    def test_saved_drafts_list_exposes_delete_permission(self):
        self.client.force_login(self.owner)
        self.assertFalse(self.client.get(self.url).json()["can_delete"])
        self.owner.user_permissions.add(Permission.objects.get(codename="delete_slicejob"))
        self.client.force_login(self.owner)
        self.assertTrue(self.client.get(self.url).json()["can_delete"])

    def test_completed_and_inactive_jobs_can_be_deleted_but_active_jobs_cannot(self):
        self.client.force_login(self.owner)
        self.owner.user_permissions.add(Permission.objects.get(codename="delete_slicejob"))
        self.client.force_login(self.owner)
        for status in ("failed", "cancelled", "stale", "completed"):
            with self.subTest(status=status):
                job_id = self.post().json()["job"]["id"]
                SliceJob.objects.filter(pk=job_id).update(status=status)
                response = self.client.delete(f"{self.url}{job_id}/")
                self.assertEqual(response.status_code, 200, response.content)
                self.assertFalse(SliceJob.objects.filter(pk=job_id).exists())
        for status in ("queued", "running"):
            with self.subTest(status=status):
                job_id = self.post().json()["job"]["id"]
                SliceJob.objects.filter(pk=job_id).update(status=status)
                response = self.client.delete(f"{self.url}{job_id}/")
                self.assertEqual(response.status_code, 409, response.content)
                self.assertTrue(SliceJob.objects.filter(pk=job_id).exists())

    def test_deleting_completed_job_preserves_separately_saved_gcode(self):
        from core.models import FileAsset
        self.client.force_login(self.owner)
        self.owner.user_permissions.add(Permission.objects.get(codename="delete_slicejob"))
        self.client.force_login(self.owner)
        job_id = self.post().json()["job"]["id"]
        existing = SliceJob.objects.get(pk=job_id)
        output = FileAsset.objects.create(
            owner=self.owner, name="saved-benchy.gcode", category="gcode",
            file="files/saved-benchy.gcode",
            metadata={"extension": ".gcode", "slicer_library_status": "saved"},
        )
        existing.output_asset = output
        existing.status = "completed"
        existing.save(update_fields=["output_asset", "status"])
        response = self.client.delete(f"{self.url}{job_id}/")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(SliceJob.objects.filter(pk=job_id).exists())
        self.assertTrue(FileAsset.objects.filter(pk=output.pk).exists())

    def test_unscheduled_draft_delete_requires_permission(self):
        self.client.force_login(self.owner)
        job_id = self.post().json()["job"]["id"]
        self.assertEqual(self.client.delete(f"{self.url}{job_id}/").status_code, 403)
        self.owner.user_permissions.add(Permission.objects.get(codename="delete_slicejob"))
        # Re-fetch auth session permissions after grant.
        self.client.force_login(self.owner)
        self.assertEqual(self.client.delete(f"{self.url}{job_id}/").status_code, 200)
        self.assertFalse(SliceJob.objects.filter(pk=job_id).exists())

    def test_missing_3mf_model_is_not_offered_as_external_geometry(self):
        import io
        import zipfile
        from django.core.files.uploadedfile import SimpleUploadedFile
        self.client.force_login(self.owner)
        archive_bytes = io.BytesIO()
        with zipfile.ZipFile(archive_bytes, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("Metadata/project_settings.config", '{"invalid": true}')
        result = self.client.post("/api/printing/slicer/projects/import/", {
            "file": SimpleUploadedFile("no-model.3mf", archive_bytes.getvalue()),
        })
        self.assertEqual(result.status_code, 422, result.content)
        self.assertNotIn("code", result.json())
        self.assertIn("required 3MF package part", result.json()["error"])
