"""Anycubic uses the existing authenticated worker protocol without engine aliasing."""
import base64
import hashlib
import json
import uuid
from unittest.mock import Mock, patch

from django.test import SimpleTestCase

from core.slicer_worker_client import health, run_remote_job, SlicerWorkerError


class AnycubicWorkerTransportTests(SimpleTestCase):
    def setUp(self):
        super().setUp()
        # Protocol fixtures assert transport shape, not executable approval.
        # Installed ELF/feature admission is tested independently.
        gate = patch("core.slicer_native_version_qualification.anycubic_native_3mf_qualified",
                     return_value=True)
        gate.start()
        self.addCleanup(gate.stop)

    @patch("core.slicer_worker_client._session")
    @patch("core.slicer_worker_client.worker_settings",
           return_value=("http://slicer-worker:8088", "x" * 40))
    def test_managed_anycubic_health_identity_is_preserved(self, _settings, session):
        response = Mock()
        response.status_code = 200
        response.content = b"ok"
        response.json.return_value = {
            "ready": True,
            "engines": {"anycubicslicernext": {
                "ready": True, "version": "2.0.0.7",
                "binary_sha256": "a" * 64,
            }},
        }
        session.return_value.get.return_value = response
        actual = health()
        self.assertEqual(actual["engines"]["anycubicslicernext"]["version"], "2.0.0.7")

    @patch("core.slicer_worker_client._session")
    @patch("core.slicer_worker_client.worker_settings",
           return_value=("http://slicer-worker:8088", "x" * 40))
    def test_native_stl_transport_never_renames_anycubic_to_orca(self, _settings, session):
        gcode = b"; Anycubic native fixture\nG1 X1 Y1 E1\n"
        response = Mock()
        response.status_code = 200
        response.headers = {"Content-Length": "500"}
        response.iter_content.return_value = [json.dumps({
            "status": "completed", "gcode": base64.b64encode(gcode).decode(),
            "bytes": len(gcode),
            "sha256": hashlib.sha256(gcode).hexdigest(),
        }).encode()]
        session.return_value.post.return_value = response
        actual = run_remote_job(uuid.uuid4(), "anycubicslicernext", "2.0.0.7",
                                b"stl", b"machine json", b"filament json", b"process json")
        self.assertEqual(actual, gcode)
        request = json.loads(session.return_value.post.call_args.kwargs["data"])
        self.assertEqual(request["engine"], "anycubicslicernext")
        self.assertEqual(request["engine_version"], "2.0.0.7")
        with self.assertRaisesRegex(SlicerWorkerError, "Unsupported"):
            run_remote_job(uuid.uuid4(), "anycubicslicernext", "../../2",
                           b"stl", b"machine", b"filament", b"process")

    @patch("core.slicer_worker_client._session")
    @patch("core.slicer_worker_client.worker_settings",
           return_value=("http://slicer-worker:8088", "x" * 40))
    def test_native_common_3mf_transport_requires_explicit_approved_schema(self, _settings, session):
        gcode=b"; 3MF fixture\\nG1 X1 Y1 E1\\n"
        response=Mock()
        response.status_code=200
        response.headers={"Content-Length":"500"}
        response.iter_content.return_value=[json.dumps({
            "status":"completed","gcode":base64.b64encode(gcode).decode(),
            "bytes":len(gcode),"sha256":hashlib.sha256(gcode).hexdigest()
        }).encode()]
        session.return_value.post.return_value=response
        call=lambda **opts: run_remote_job(
            uuid.uuid4(),"anycubicslicernext","2.0.0.7",
            b"bounded maker project",b"machine",b"filament",b"process",
            model_format="3mf",**opts)
        with self.assertRaisesRegex(SlicerWorkerError,"conversion contract"):
            call()
        self.assertEqual(call(anycubic_native_project=True),gcode)
        with self.assertRaisesRegex(SlicerWorkerError,"Multiple native filaments"):
            call(anycubic_native_project=True,filament_profiles=(b"filament",)*5)
        request=json.loads(session.return_value.post.call_args.kwargs["data"])
        self.assertTrue(request["anycubic_native_project"])
        self.assertEqual(request["model_format"],"3mf")
        with self.assertRaisesRegex(SlicerWorkerError,"Anycubic"):
            call(anycubic_region_seam_project=True)
        with self.assertRaisesRegex(SlicerWorkerError,"Anycubic"):
            call(anycubic_native_project=True,anycubic_region_seam_project=True)
        with self.assertRaisesRegex(SlicerWorkerError,"Anycubic"):
            call(anycubic_native_project=True,snapmaker_painted_project=True)

    @patch("core.slicer_worker_client._session")
    @patch("core.slicer_worker_client.worker_settings",
           return_value=("http://slicer-worker:8088", "x" * 40))
    def test_future_native_3mf_transport_requires_exact_installed_binary_receipt(
            self, _settings, session):
        sample = b"; offline qualified 3MF fixture\nG1 X1 Y1 E1\n"
        response = Mock(status_code=200, headers={"Content-Length": "500"})
        response.iter_content.return_value = [json.dumps({
            "status": "completed", "gcode": base64.b64encode(sample).decode(),
            "bytes": len(sample), "sha256": hashlib.sha256(sample).hexdigest(),
        }).encode()]
        session.return_value.post.return_value = response
        def send():
            return run_remote_job(
                uuid.uuid4(), "anycubicslicernext", "2.0.0.8",
                b"native 3MF", b"machine", b"filament", b"process",
                model_format="3mf", anycubic_native_project=True)
        with patch("core.slicer_native_version_qualification.anycubic_native_3mf_qualified",
                   return_value=False):
            with self.assertRaisesRegex(SlicerWorkerError, "Unverified Anycubic"):
                send()
            session.return_value.post.assert_not_called()
        with patch("core.slicer_native_version_qualification.anycubic_native_3mf_qualified",
                   return_value=True):
            self.assertEqual(send(), sample)
        sent = json.loads(session.return_value.post.call_args.kwargs["data"])
        self.assertEqual(sent["engine_version"], "2.0.0.8")
        self.assertIs(sent["anycubic_native_project"], True)


    @patch("core.slicer_worker_client._session")
    @patch("core.slicer_worker_client.worker_settings",
           return_value=("http://slicer-worker:8088", "x" * 40))
    def test_painted_modifier_research_transport_is_opt_in_only(
            self, _settings, session):
        output = b"; bounded painted modifier test\nG1 X1 Y1 E1\n"
        response = Mock(status_code=200, headers={"Content-Length": "500"})
        response.iter_content.return_value = [json.dumps({
            "status": "completed",
            "gcode": base64.b64encode(output).decode(),
            "bytes": len(output), "sha256": hashlib.sha256(output).hexdigest(),
        }).encode()]
        session.return_value.post.return_value = response
        request = dict(model_format="3mf", anycubic_native_project=True,
                       native_modifier_project=True,
                       filament_profiles=(b"filament", b"paint"))
        def send(version="2.0.0.7", **changes):
            return run_remote_job(
                uuid.uuid4(), "anycubicslicernext", version,
                b"source verified model", b"machine", b"filament", b"process",
                **{**request, **changes})
        with self.assertRaisesRegex(SlicerWorkerError, "modifier"):
            send()
        session.return_value.post.assert_not_called()
        self.assertEqual(send(anycubic_painted_modifier_research=True), output)
        recorded = json.loads(session.return_value.post.call_args.kwargs["data"])
        self.assertIs(recorded["anycubic_painted_modifier_research"], True)
        self.assertEqual(len(recorded["filament_profiles"]), 2)
        for changes in (
            {"native_modifier_project": False},
            {"anycubic_region_seam_project": True},
            {"filament_profiles": (b"filament",)},
            {"filament_profiles": (b"filament", b"paint", b"other")},
            {"anycubic_painted_modifier_research": "true"},
        ):
            with self.subTest(changes=changes), self.assertRaises(SlicerWorkerError):
                send(**{"anycubic_painted_modifier_research": True, **changes})
        with patch("core.slicer_native_version_qualification.anycubic_native_3mf_qualified",
                   return_value=True):
            # Even after normal native-3MF approval, the research-only
            # painted modifier request remains exact-fixture version scoped.
            with self.assertRaises(SlicerWorkerError):
                send("2.0.0.8", anycubic_painted_modifier_research=True)
