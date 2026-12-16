import base64
import hashlib
import uuid
from unittest.mock import Mock, patch
from django.test import SimpleTestCase
from core.slicer_worker_client import SlicerWorkerError, run_remote_job, worker_settings


class SlicerWorkerClientTests(SimpleTestCase):
    def test_streamed_encoding_handles_base64_padding_across_chunk_edges(self):
        import json
        from core.slicer_worker_client import _MODEL_CHUNK_BYTES, _StreamedModelRequest

        for trailing in (0, 1, 2):
            with self.subTest(trailing=trailing):
                model = bytes(range(256)) * (_MODEL_CHUNK_BYTES // 256) + b"xy"[:trailing]
                body = _StreamedModelRequest({"model_format": "3mf"}, model)
                encoded = b"".join(body)
                self.assertEqual(len(encoded), len(body))
                self.assertEqual(json.loads(encoded), {
                    "model_format": "3mf", "model": base64.b64encode(model).decode("ascii"),
                })

    def test_large_slice_uses_fixed_length_and_real_worker_decoder(self):
        import struct
        from core.tests.cura_test_transport import loopback
        from slicer_worker import service

        triangle_count = 21_000
        triangle = struct.pack("<12fH", 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0)
        model = bytes(80) + struct.pack("<I", triangle_count) + triangle * triangle_count
        output = b"M83\nG1 X10 Y10 E1\n" + b"; test padding\n" * 160
        token = "x" * 40
        requests = []

        class Handler(service.Handler):
            def do_POST(self):
                requests.append((self.path, self.headers.get("Content-Length"),
                                 self.headers.get("Transfer-Encoding"),
                                 self.headers.get("Content-Type")))
                return super().do_POST()

        def run_prusa(_binary, workdir, *, timeout_seconds):
            self.assertEqual((workdir / "input.stl").read_bytes(), model)
            self.assertEqual((workdir / "printer.ini").read_bytes(), b"machine")
            self.assertEqual((workdir / "filament.ini").read_bytes(), b"filament")
            self.assertEqual((workdir / "process.ini").read_bytes(), b"process")
            self.assertEqual(timeout_seconds, 1800)
            (workdir / "output.gcode").write_bytes(output)
            return {"bytes": len(output)}

        engine = {"engine": "prusaslicer", "version": "2.9.8",
                  "binary": "/unused-test-binary", "token": token}
        with (loopback(Handler) as url,
              patch("core.slicer_worker_client.worker_settings", return_value=(url, token)),
              patch.object(service, "configured_engines", return_value={"prusaslicer": engine}),
              patch.object(service, "run_prusa", side_effect=run_prusa) as runner):
            args = (uuid.uuid4(), "prusaslicer", "2.9.8", model,
                    b"machine", b"filament", b"process")
            self.assertEqual(run_remote_job(*args, native_timeout_seconds=1800), output)
            with patch("core.slicer_resource_budget.input_model_budget", return_value=len(model) - 1):
                with self.assertRaisesRegex(SlicerWorkerError, "missing or too large"):
                    run_remote_job(*args)
            with patch.object(service, "model_input_budget", return_value=len(model) - 1):
                with self.assertRaisesRegex(SlicerWorkerError, "validating model"):
                    run_remote_job(*args)
        self.assertEqual(runner.call_count, 1)
        self.assertEqual(len(requests), 2)
        for endpoint, size, transfer_encoding, content_type in requests:
            self.assertEqual(endpoint, "/v1/slice")
            self.assertGreater(int(size), len(model))
            self.assertIsNone(transfer_encoding)
            self.assertEqual(content_type, "application/json")

    @patch("core.slicer_worker_client._session")
    @patch("core.slicer_worker_client.worker_settings",
           return_value=("http://slicer-worker:8088", "x"*40))
    def test_all_five_engines_survive_shared_worker_health(self, _settings, session):
        from core.slicer_worker_client import health
        rows = {}
        for key, version in (
                ("orcaslicer","2.5.0"),("crealityprint","7.3.1"),
                ("prusaslicer","2.9.7"),("bambustudio","02.09.01.70"),
                ("snapmakerorca","2.4.1")):
            rows[key]={"ready":True,"version":version,"binary_sha256":"a"*64}
        response = Mock()
        response.status_code = 200
        response.content = b"ok"
        response.json.return_value = {"ready":True,"engines":rows}
        session.return_value.get.return_value=response
        actual=health()
        self.assertEqual(set(actual["engines"]),set(rows))
        self.assertEqual(actual["engines"]["snapmakerorca"]["version"],"2.4.1")

    @patch("core.slicer_worker_client._session")
    @patch("core.slicer_worker_client.worker_settings",
           return_value=("http://slicer-worker:8088", "x"*40))
    def test_snapmaker_paint_transport_requires_exact_native_four_head_contract(
            self, _settings, session):
        import json
        response=Mock()
        output=b"; native source-verified paint\\nG1 X110 Y110 E1\\n"
        response.status_code=200
        response.headers={"Content-Length":"500"}
        response.iter_content.return_value=[json.dumps({
            "status":"completed","gcode":base64.b64encode(output).decode(),
            "bytes":len(output),"sha256":hashlib.sha256(output).hexdigest()
        }).encode()]
        session.return_value.post.return_value=response
        job=uuid.uuid4()
        self.assertEqual(run_remote_job(
            job,"snapmakerorca","2.4.1",b"painted 3mf",
            b"machine",b"head 0",b"process",
            model_format="3mf",filament_profiles=(b"head 0",b"head 1"),
            snapmaker_painted_project=True),output)
        payload=json.loads(session.return_value.post.call_args.kwargs["data"])
        self.assertTrue(payload["snapmaker_painted_project"])
        self.assertEqual(len(payload["filament_profiles"]),2)
        with self.assertRaisesRegex(SlicerWorkerError,"Snapmaker"):
            run_remote_job(
                job,"orcaslicer","2.5.0",b"painted 3mf",
                b"machine",b"head 0",b"process",
                model_format="3mf",filament_profiles=(b"head 0",b"head 1"),
                snapmaker_painted_project=True)
        with self.assertRaisesRegex(SlicerWorkerError,"Snapmaker"):
            run_remote_job(
                job,"snapmakerorca","2.4.1",b"painted 3mf",
                b"machine",b"head 0",b"process",
                model_format="3mf",filament_profiles=(b"head 0",b"head 1"),
                snapmaker_painted_project=True,creality_native_project=True)

    @patch("core.slicer_worker_client._session")
    @patch("core.slicer_worker_client.worker_settings",
           return_value=("http://slicer-worker:8088", "x" * 40))
    def test_engine_neutral_native_timeout_is_validated_and_transported(
            self, settings, session):
        import json
        response = Mock()
        output = b"; test\\nG1 X1 Y1 E1\\n"
        response.status_code = 200
        response.headers = {"Content-Length": "500"}
        response.iter_content.return_value = [json.dumps({
            "status": "completed", "gcode": base64.b64encode(output).decode(),
            "bytes": len(output), "sha256": hashlib.sha256(output).hexdigest(),
        }).encode()]
        session.return_value.post.return_value = response
        self.assertEqual(run_remote_job(
            uuid.uuid4(), "orcaslicer", "2.5.0", b"model", b"machine",
            b"filament", b"process", native_timeout_seconds=1800), output)
        sent = json.loads(session.return_value.post.call_args.kwargs["data"])
        self.assertEqual(sent["slice_timeout_seconds"], 1800)
        self.assertEqual(session.return_value.post.call_args.kwargs["timeout"], (3, 1860))
        for invalid in (0, 10801, True, "1800"):
            with self.subTest(invalid=invalid), self.assertRaises(SlicerWorkerError):
                run_remote_job(
                    uuid.uuid4(), "orcaslicer", "2.5.0", b"model", b"machine",
                    b"filament", b"process", native_timeout_seconds=invalid)

    @patch("core.slicer_worker_client._session")
    @patch("core.slicer_worker_client.worker_settings",
           return_value=("http://slicer-worker:8088", "x" * 40))
    def test_creality_placed_stl_authenticates_raw_not_compressed_bytes(
            self, settings, session):
        import json
        import struct
        import zlib
        from core.slicer_worker_client import _StreamedModelRequest
        from slicer_worker.service import _decode_payload, WorkerError
        output = b"; test\\nG1 X1 Y1 E1\\n"
        response = Mock()
        response.status_code = 200
        response.headers = {"Content-Length": "500"}
        response.iter_content.return_value = [json.dumps({
            "status": "completed", "gcode": base64.b64encode(output).decode(),
            "bytes": len(output), "sha256": hashlib.sha256(output).hexdigest(),
        }).encode()]
        session.return_value.post.return_value = response
        model = bytes(80) + struct.pack("<I12fH", 1, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0)
        for threshold, streamed in ((1024 * 1024, False), (1, True)):
            with (self.subTest(streamed=streamed),
                  patch("core.slicer_worker_client._STREAM_MODEL_THRESHOLD", threshold)):
                self.assertEqual(run_remote_job(
                    uuid.uuid4(), "crealityprint", "7.3.1", model, b"printer",
                    b"filament", b"process", creality_placed_stl=True), output)
                body = session.return_value.post.call_args.kwargs["data"]
                self.assertEqual(isinstance(body, _StreamedModelRequest), streamed)
                sent = json.loads(b"".join(body) if streamed else body)
                self.assertTrue(sent["creality_placed_stl"])
                self.assertEqual(zlib.decompress(base64.b64decode(sent["model"])), model)
                self.assertEqual(sent["creality_model_raw_sha256"], hashlib.sha256(model).hexdigest())
                self.assertEqual(_decode_payload(sent)["model"], model)
                with self.assertRaisesRegex(WorkerError, "integrity"):
                    _decode_payload({**sent, "creality_model_raw_sha256": "0" * 64})

    def test_unconfigured_and_invalid_urls_are_rejected(self):
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(SlicerWorkerError):
                worker_settings()
        with patch.dict("os.environ", {
            "MAKERVAULT_SLICER_WORKER_URL": "http://evil.test/?start=true",
            "MAKERVAULT_SLICER_WORKER_TOKEN": "x" * 40,
        }):
            with self.assertRaises(SlicerWorkerError):
                worker_settings()

    @patch("core.slicer_worker_client._session")
    @patch("core.slicer_worker_client.worker_settings",
           return_value=("http://slicer-worker:8088", "x" * 40))
    def test_creality_placed_stl_request_is_explicit_and_engine_scoped(
            self, settings, session):
        import json
        gcode = b";Creality placed plate test\\nG1 X1 Y1 E1\\n"
        response = Mock()
        response.status_code = 200
        response.headers = {"Content-Length": "300"}
        response.iter_content.return_value = [json.dumps({
            "status": "completed", "gcode": base64.b64encode(gcode).decode(),
            "bytes": len(gcode), "sha256": hashlib.sha256(gcode).hexdigest(),
        }).encode()]
        session.return_value.post.return_value = response
        output = run_remote_job(
            uuid.uuid4(), "crealityprint", "7.3.1",
            b"composite", b"printer", b"filament", b"process",
            creality_placed_stl=True)
        self.assertEqual(output, gcode)
        sent = json.loads(session.return_value.post.call_args.kwargs["data"])
        self.assertIs(sent["creality_placed_stl"], True)
        import zlib
        self.assertEqual(zlib.decompress(base64.b64decode(sent["model"])), b"composite")
        self.assertEqual(sent["creality_model_raw_sha256"], hashlib.sha256(b"composite").hexdigest())
        for engine in ("orcaslicer", "bambustudio", "prusaslicer"):
            with self.subTest(engine=engine), self.assertRaises(SlicerWorkerError):
                run_remote_job(uuid.uuid4(), engine, "7.3.1",
                               b"composite", b"printer", b"filament",
                               b"process", creality_placed_stl=True)

    @patch("core.slicer_worker_client._session")
    @patch("core.slicer_worker_client.worker_settings",
           return_value=("http://slicer-worker:8088", "x" * 40))
    def test_creality_native_code_visible_without_raw_engine_output(self, settings, session):
        import json
        response = Mock()
        response.status_code = 422
        response.headers = {"Content-Length": "300"}
        response.iter_content.return_value = [json.dumps({
            "stage": "running slicer engine",
            "reason": "creality-cli-validation-error",
            "cli_exit_code": 205,
            "raw_output": "/private/secret/appimage-command --token=NEVER_DISPLAY",
        }).encode()]
        session.return_value.post.return_value = response
        with self.assertRaises(SlicerWorkerError) as caught:
            run_remote_job(uuid.uuid4(), "crealityprint", "7.3.1",
                           b"model", b"printer", b"filament", b"process")
        message = str(caught.exception)
        self.assertIn("exit 205 (CLI_VALIDATE_ERROR (-51))", message)
        self.assertIn("embedded project configuration", message)
        self.assertNotIn("NEVER_DISPLAY", message)
        self.assertNotIn("/private", message)

    @patch("core.slicer_worker_client._session")
    @patch("core.slicer_worker_client.worker_settings",
           return_value=("http://slicer-worker:8088", "x" * 40))
    def test_creality_unknown_numeric_code_is_reported_without_inventing_cause(self, settings, session):
        import json
        response = Mock()
        response.status_code = 422
        response.headers = {"Content-Length": "250"}
        response.iter_content.return_value = [json.dumps({
            "stage": "running slicer engine",
            "reason": "creality-cli-exited",
            "cli_exit_code": 201,
        }).encode()]
        session.return_value.post.return_value = response
        with self.assertRaises(SlicerWorkerError) as caught:
            run_remote_job(uuid.uuid4(), "crealityprint", "7.3.1",
                           b"model", b"printer", b"filament", b"process")
        self.assertIn("exit 201 (native CLI failure)", str(caught.exception))

    @patch("core.slicer_worker_client._session")
    @patch("core.slicer_worker_client.worker_settings",
           return_value=("http://slicer-worker:8088", "x" * 40))
    def test_creality_multistl_worker_request_uses_explicit_one_based_tools(
            self, settings, session):
        import json
        from unittest.mock import Mock
        gcode = b"; offline two-tool fixture\\nT0\\nT1\\n"
        response = Mock()
        response.status_code = 200
        response.headers = {"Content-Length": "300"}
        response.iter_content.return_value = [json.dumps({
            "status": "completed", "gcode": base64.b64encode(gcode).decode(),
            "bytes": len(gcode), "sha256": hashlib.sha256(gcode).hexdigest(),
        }).encode()]
        session.return_value.post.return_value = response
        result = run_remote_job(
            uuid.uuid4(), "crealityprint", "7.3.1",
            b"first", b"printer", b"filament-0", b"process",
            filament_profiles=[b"filament-0", b"filament-1"],
            creality_model_stls=[b"first", b"second"],
            creality_tool_ids=[2, 1])
        self.assertEqual(result, gcode)
        sent = json.loads(session.return_value.post.call_args.kwargs["data"])
        self.assertEqual(sent["creality_tool_ids"], [2, 1])
        self.assertEqual(
            [base64.b64decode(raw) for raw in sent["creality_model_stls"]],
            [b"first", b"second"])
        with self.assertRaises(SlicerWorkerError):
            run_remote_job(
                uuid.uuid4(), "crealityprint", "7.3.1",
                b"first", b"printer", b"filament-0", b"process",
                filament_profiles=[b"filament-0", b"filament-1"],
                creality_model_stls=[b"first", b"second"],
                creality_tool_ids=[0, 1])

    @patch("core.slicer_worker_client._session")
    @patch("core.slicer_worker_client.worker_settings", return_value=("http://slicer-worker:8088", "x" * 40))
    def test_strict_authenticated_transfer_and_checksum(self, settings, session):
        gcode = b"; mock slicer output\nG1 X1 Y2 E1\n"
        response = Mock()
        response.status_code = 200
        response.headers = {"Content-Length": "300"}
        response.iter_content.return_value = [__import__("json").dumps({
            "status": "completed", "gcode": base64.b64encode(gcode).decode(),
            "bytes": len(gcode), "sha256": hashlib.sha256(gcode).hexdigest(),
        }).encode()]
        sender = Mock()
        sender.post.return_value = response
        session.return_value = sender
        result = run_remote_job(uuid.uuid4(), "prusaslicer", "2.9.7", b"stl", b"machine", b"filament", b"process")
        self.assertEqual(result, gcode)
        kwargs = sender.post.call_args.kwargs
        self.assertFalse(kwargs["allow_redirects"])
        self.assertTrue(kwargs["headers"]["Authorization"].startswith("Bearer "))
        self.assertEqual(kwargs["timeout"], (3, 900))
        result = run_remote_job(uuid.uuid4(), "orcaslicer", "2.9.7", b"stl", b"machine", b"filament", b"process")
        self.assertEqual(result, gcode)

    @patch("core.slicer_worker_client._session")
    @patch("core.slicer_worker_client.worker_settings",
           return_value=("http://slicer-worker:8088", "x" * 40))
    def test_worker_profile_rejection_has_specific_allowlisted_category(self, settings, session):
        import json
        response = Mock()
        response.status_code = 422
        response.headers = {"Content-Length": "115"}
        response.iter_content.return_value = [json.dumps({
            "error": "Slicing input or output was rejected.",
            "stage": "running slicer engine", "reason": "unsafe-profile-settings",
        }).encode()]
        session.return_value.post.return_value = response
        with self.assertRaisesRegex(SlicerWorkerError, "unsafe-profile-settings"):
            run_remote_job(uuid.uuid4(), "orcaslicer", "2.4.2",
                           b"model", b"printer", b"filament", b"process")


    @patch("core.slicer_worker_client._session")
    @patch("core.slicer_worker_client.worker_settings",
           return_value=("http://slicer-worker:8088", "x" * 40))
    def test_native_palette_is_encoded_in_order_without_changing_legacy_request(self, settings, session):
        import json
        response = Mock()
        response.status_code = 200
        gcode = b"T0\\nM83\\nG1 X1 E1\\nT1\\nG1 X2 E1\\n"
        payload = json.dumps({
            "status": "completed", "gcode": base64.b64encode(gcode).decode(),
            "bytes": len(gcode), "sha256": hashlib.sha256(gcode).hexdigest(),
        }).encode()
        response.headers = {"Content-Length": str(len(payload))}
        response.iter_content.return_value = [payload]
        session.return_value.post.return_value = response
        result = run_remote_job(uuid.uuid4(), "orcaslicer", "2.4.2",
                                b"3mf", b"printer", b"filament-a", b"process",
                                model_format="3mf",
                                filament_profiles=[b"filament-a", b"filament-b"])
        self.assertEqual(result, gcode)
        sent = json.loads(session.return_value.post.call_args.kwargs["data"])
        self.assertEqual([base64.b64decode(x) for x in sent["filament_profiles"]],
                         [b"filament-a", b"filament-b"])
        self.assertEqual(base64.b64decode(sent["filament_profile"]), b"filament-a")

    def test_invalid_or_unsynchronised_native_palette_is_rejected(self):
        for profiles, engine, model_format in (
            ([b"one"], "orcaslicer", "3mf"),
            ([b"one", b"two"], "orcaslicer", "stl"),
            ([b"one", b"two"], "crealityprint", "3mf"),
            ([b"other", b"two"], "orcaslicer", "3mf"),
            ([b"one", "two"], "orcaslicer", "3mf"),
        ):
            with self.subTest(profiles=profiles, engine=engine, model_format=model_format):
                with self.assertRaises(SlicerWorkerError):
                    run_remote_job(uuid.uuid4(), engine, "2.4.2",
                                   b"model", b"printer", b"one", b"process",
                                   model_format=model_format, filament_profiles=profiles)


    @patch("core.slicer_worker_client._session")
    @patch("core.slicer_worker_client.worker_settings",
           return_value=("http://slicer-worker:8088", "x" * 40))
    def test_offline_prusa_mmu_client_uses_distinct_gated_contract(self, settings, session):
        import json
        gcode = b"; authenticated offline MMU fixture\\nT0\\nT1\\n"
        response = Mock(status_code=200,headers={"Content-Length":"300"})
        response.iter_content.return_value=[json.dumps({
            "status":"completed","gcode":base64.b64encode(gcode).decode(),
            "bytes":len(gcode),"sha256":hashlib.sha256(gcode).hexdigest(),
        }).encode()]
        session.return_value.post.return_value=response
        result=run_remote_job(
            uuid.uuid4(),"prusaslicer","2.9.7",b"project",b"printer",
            b"filament",b"process",model_format="3mf",
            prusa_offline_mmu={"tools":(1,2),"tower":(55,150,0,250,210)})
        self.assertEqual(result,gcode)
        sent=json.loads(session.return_value.post.call_args.kwargs["data"])
        self.assertEqual(sent["prusa_offline_mmu"],
                         {"tools":[1,2],"tower":[55,150,0,250,210]})
        self.assertNotIn("filament_profiles",sent)
        # Model count is independent of the number of native material tools.
        repeated = [1, 2, 3, 4, 5] * 3
        run_remote_job(uuid.uuid4(), "prusaslicer", "2.9.7", b"project",
                       b"printer", b"filament", b"process", model_format="3mf",
                       prusa_offline_mmu={"tools": repeated, "tower": [55,150,0,250,210]})
        sent = json.loads(session.return_value.post.call_args.kwargs["data"])
        self.assertEqual(sent["prusa_offline_mmu"]["tools"], repeated)
        independent = list(range(1, 9)) * 2
        run_remote_job(uuid.uuid4(), "prusaslicer", "2.9.7", b"project",
                       b"printer", b"filament", b"process", model_format="3mf",
                       prusa_offline_xl={"tools": independent})
        sent = json.loads(session.return_value.post.call_args.kwargs["data"])
        self.assertEqual(sent["prusa_offline_xl"]["tools"], independent)
        for change in (
            {"engine":"orcaslicer"},
            {"version":""},
            {"model_format":"stl"},
            {"prusa_offline_mmu":{"tools":[1,2],"tower":[float("nan"),150,0,250,210]}},
            {"prusa_offline_mmu":{"tools":[1,True],"tower":[55,150,0,250,210]}},
            {"prusa_offline_mmu":{"tools":[1,2],"tower":[55,150,0,250,210],"cmd":"unsafe"}},
        ):
            with self.subTest(change=change),self.assertRaises(SlicerWorkerError):
                arguments=dict(engine="prusaslicer",version="2.9.7",
                               model_format="3mf",prusa_offline_mmu={
                                   "tools":[1,2],"tower":[55,150,0,250,210]})
                arguments.update(change)
                run_remote_job(uuid.uuid4(),arguments.pop("engine"),
                               arguments.pop("version"),
                               b"project",b"printer",b"filament",b"process",**arguments)

    @patch("core.slicer_worker_client._session")
    @patch("core.slicer_worker_client.worker_settings",
           return_value=("http://slicer-worker:8088", "x" * 40))
    def test_prusa_painted_contracts_reach_worker(self, settings, session):
        import json
        gcode = b"; authenticated painted fixture\nT0\nT1\n"
        response = Mock(status_code=200, headers={"Content-Length": "300"})
        response.iter_content.return_value = [json.dumps({
            "status": "completed", "gcode": base64.b64encode(gcode).decode(),
            "bytes": len(gcode), "sha256": hashlib.sha256(gcode).hexdigest(),
        }).encode()]
        session.return_value.post.return_value = response
        contracts = (
            ("prusa_offline_colour", {"tools": [1, 2], "tower": [55,150,0,250,210]}),
            ("prusa_offline_xl_colour", {"tool": 4}),
            ("prusa_offline_xl_colour", {"tools": [1, 2]}),
        )
        for field, metadata in contracts:
            with self.subTest(field=field):
                self.assertEqual(run_remote_job(
                    uuid.uuid4(), "prusaslicer", "2.9.7", b"project",
                    b"printer", b"filament", b"process", model_format="3mf",
                    **{field: metadata}), gcode)
                sent = json.loads(session.return_value.post.call_args.kwargs["data"])
                self.assertEqual(sent[field], metadata)
        with self.assertRaises(SlicerWorkerError):
            run_remote_job(uuid.uuid4(), "prusaslicer", "2.9.7", b"project",
                           b"printer", b"filament", b"process", model_format="3mf",
                           prusa_offline_colour=contracts[0][1],
                           prusa_offline_xl_colour=contracts[1][1])

    def test_dangerous_engine_or_invalid_inputs_are_rejected_before_transport(self):
        with self.assertRaises(SlicerWorkerError):
            run_remote_job(uuid.uuid4(), "/bin/sh", "1", b"stl", b"p", b"f", b"process")
        with self.assertRaises(SlicerWorkerError):
            run_remote_job("not-uuid", "prusaslicer", "2.9.7", b"stl", b"p", b"f", b"process")

    @patch("core.slicer_worker_client._session")
    @patch("core.slicer_worker_client.worker_settings",
           return_value=("http://slicer-worker:8088", "x" * 40))
    def test_worker_rejection_exposes_only_allowlisted_stage_and_reason(self, settings, session):
        response = Mock()
        response.status_code = 422
        response.headers = {"Content-Length": "120"}
        response.iter_content.return_value = [__import__("json").dumps({
            "stage": "running slicer engine", "reason": "engine-exited",
            "error": "untrusted private data should never appear",
        }).encode()]
        session.return_value.post.return_value = response
        with self.assertRaises(SlicerWorkerError) as caught:
            run_remote_job(uuid.uuid4(), "orcaslicer", "2.4.2",
                           b"model", b"printer", b"filament", b"process")
        self.assertIn("without a recognised diagnostic", str(caught.exception))
        self.assertIn("engine-exited", str(caught.exception))
        self.assertNotIn("untrusted private data", str(caught.exception))

    @patch("core.slicer_worker_client._session")
    @patch("core.slicer_worker_client.worker_settings",
           return_value=("http://slicer-worker:8088", "x" * 40))
    def test_generic_worker_validation_error_keeps_safe_stage(self, settings, session):
        import json
        for stage in ("validating model and profile payloads",
                      "running slicer engine",
                      "validating generated G-code"):
            with self.subTest(stage=stage):
                response = Mock()
                response.status_code = 422
                payload = json.dumps({
                    "stage": stage, "reason": "validation-error",
                    "error": "PRIVATE_MACHINE_MACRO",
                }).encode()
                response.headers = {"Content-Length": str(len(payload))}
                response.iter_content.return_value = [payload]
                session.return_value.post.return_value = response
                with self.assertRaises(SlicerWorkerError) as caught:
                    run_remote_job(uuid.uuid4(), "crealityprint", "7.3.1",
                                   b"model", b"printer", b"filament", b"process")
                self.assertIn("Stage: " + stage, str(caught.exception))
                self.assertIn("[validation-error]", str(caught.exception))
                self.assertNotIn("PRIVATE_MACHINE_MACRO", str(caught.exception))

    @patch("core.slicer_worker_client._session")
    @patch("core.slicer_worker_client.worker_settings",
           return_value=("http://slicer-worker:8088", "x" * 40))
    def test_orca_exit_codes_are_translated_not_lost(self, settings, session):
        import json
        for reason, expected in (
            ("cli-validation-exit-238", "settings"),
            ("cli-validation-exit-239", "process preset"),
            ("native-project-settings-invalid", "out-of-range"),
            ("native-profile-load-failed", "native printer"),
        ):
            with self.subTest(reason=reason):
                response = Mock()
                response.status_code = 422
                payload = json.dumps({
                    "stage": "running slicer engine", "reason": reason,
                    "error": "secret/private/model/path",
                }).encode()
                response.headers = {"Content-Length": str(len(payload))}
                response.iter_content.return_value = [payload]
                session.return_value.post.return_value = response
                with self.assertRaises(SlicerWorkerError) as caught:
                    run_remote_job(uuid.uuid4(), "orcaslicer", "2.4.2",
                                   b"model", b"printer", b"filament", b"process")
                self.assertIn(expected, str(caught.exception))
                self.assertIn("[" + reason + "]", str(caught.exception))
                self.assertNotIn("secret/private", str(caught.exception))

    @patch("core.slicer_worker_client._session")
    @patch("core.slicer_worker_client.worker_settings",
           return_value=("http://slicer-worker:8088", "x" * 40))
    def test_native_validation_reports_safe_setting_identifiers(self, settings, session):
        import json
        response = Mock()
        response.status_code = 422
        payload = json.dumps({
            "stage": "running slicer engine",
            "reason": "native-project-settings-invalid",
            "setting_keys": ["retraction_distances_when_cut", "api_key",
                             "/private/file", "wall_loops"],
            "error": "private original settings and filenames",
        }).encode()
        response.headers = {"Content-Length": str(len(payload))}
        response.iter_content.return_value = [payload]
        session.return_value.post.return_value = response
        with self.assertRaises(SlicerWorkerError) as caught:
            run_remote_job(uuid.uuid4(), "orcaslicer", "2.5.0",
                           b"model", b"printer", b"filament", b"process")
        message = str(caught.exception)
        self.assertIn("retraction_distances_when_cut", message)
        self.assertIn("wall_loops", message)
        self.assertNotIn("api_key", message)
        self.assertNotIn("/private/file", message)
        self.assertNotIn("private original", message)

    @patch("core.slicer_worker_client._session")
    @patch("core.slicer_worker_client.worker_settings",
           return_value=("http://slicer-worker:8088", "x" * 40))
    def test_unknown_reason_does_not_leak_raw_diagnostics(self, settings, session):
        import json
        response = Mock()
        response.status_code = 422
        payload = json.dumps({"reason": "secret/private/path", "error": "password=secret"}).encode()
        response.headers = {"Content-Length": str(len(payload))}
        response.iter_content.return_value = [payload]
        session.return_value.post.return_value = response
        with self.assertRaises(SlicerWorkerError) as caught:
            run_remote_job(uuid.uuid4(), "orcaslicer", "2.4.2",
                           b"model", b"printer", b"filament", b"process")
        self.assertIn("rejected the job", str(caught.exception))
        self.assertNotIn("password", str(caught.exception))
        self.assertNotIn("secret/private", str(caught.exception))


    def test_bambu_engine_failure_explains_bambu_not_orca(self):
        from core.slicer_failure_messages import explain_worker_failure
        text = explain_worker_failure("bambu-cli-exited", 422)
        self.assertIn("Bambu Studio", text)
        self.assertNotIn("OrcaSlicer", text)
        abort = explain_worker_failure("bambu-cli-aborted", 422)
        self.assertIn("SIGABRT", abort)
        self.assertIn("Bambu Studio", abort)
        self.assertNotIn("OrcaSlicer", abort)
        runtime = explain_worker_failure("bambu-runtime-exit-126", 422)
        self.assertIn("exit 126", runtime)
        self.assertIn("runtime", runtime)
        self.assertNotIn("OrcaSlicer", runtime)
        self.assertIn("selected slicer", explain_worker_failure("engine-exited", 422))

    def test_creality_region_rejection_has_bounded_help_categories(self):
        from core.slicer_failure_messages import explain_worker_failure
        for reason in ("creality-region-archive-invalid",
                       "creality-region-graph-invalid",
                       "creality-region-parts-invalid",
                       "creality-region-metadata-invalid",
                       "creality-region-profiles-invalid"):
            with self.subTest(reason=reason):
                explanation = explain_worker_failure(reason, 422)
                self.assertIn("Creality", explanation)
                self.assertNotIn("OrcaSlicer", explanation)


    @patch("core.slicer_resource_budget.resource_snapshot", return_value={"available_bytes": 8*1024**3})
    @patch("core.slicer_worker_client._session")
    @patch("core.slicer_worker_client.worker_settings",
           return_value=("http://slicer-worker:8088", "x"*40))
    def test_streamed_orca_transport_accepts_selected_versions(self, _settings, session, _memory):
        import json
        output = b"; streamed plate\\nG1 X1 Y1 E1\\n"
        response = Mock()
        response.status_code = 200
        response.headers = {"Content-Length": "500"}
        response.iter_content.return_value = [json.dumps({
            "status": "completed", "gcode": base64.b64encode(output).decode(),
            "bytes": len(output), "sha256": hashlib.sha256(output).hexdigest(),
        }).encode()]
        session.return_value.post.return_value = response
        for version in ("2.5.0", "2.5.3", "2.6.0"):
            with self.subTest(version=version):
                actual = run_remote_job(uuid.uuid4(), "orcaslicer", version,
                    b"compound geometry", b"machine", b"filament", b"process",
                    model_format="3mf", orca_streamed_plate=True)
                self.assertEqual(actual, output)
                request = session.return_value.post.call_args.kwargs
                self.assertEqual(request["headers"]["X-MakerVault-Streamed-Orca"], "v1")
                payload = json.loads(request["data"])
                self.assertEqual(payload["engine_version"], version)
                self.assertEqual(payload["orca_streamed_sha256"], hashlib.sha256(b"compound geometry").hexdigest())
        for engine, version in (("bambustudio", "2.5.3"), ("crealityprint", "7.3.2")):
            with self.subTest(engine=engine, version=version), self.assertRaisesRegex(SlicerWorkerError, "Invalid streamed Orca"):
                run_remote_job(uuid.uuid4(), engine, version, b"compound geometry",
                    b"machine", b"filament", b"process", model_format="3mf",
                    orca_streamed_plate=True)
