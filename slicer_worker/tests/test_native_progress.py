import json
import os
from pathlib import Path
import tempfile
from time import monotonic, sleep
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

from slicer_worker.bambu_runner import run_bambu
from slicer_worker.runner import WorkerError
from slicer_worker.native_progress import Frames, _FIFO_NAME, get_progress, run_with_native_progress, supports_progress
from slicer_worker.service import Handler


def record(total=40):
    return {"plate_index": 1, "plate_count": 1, "plate_percent": 38, "total_percent": total}


def wire(data):
    return json.dumps(data).encode() + b"\n"


class NativeProgressTests(TestCase):
    def test_exact_engine_version_gate(self):
        for engine, version in (
            ("orcaslicer", "2.4.2"), ("orcaslicer", "2.5.0"), ("orcaslicer", "2.5.3"),
            ("bambustudio", "02.08.02.61"), ("bambustudio", "02.09.01.70"), ("bambustudio", "02.09.02.62"),
            ("snapmakerorca", "2.4.0"), ("snapmakerorca", "2.4.1"),
            ("elegooslicer", "1.5.3.4"), ("elegooslicer", "1.5.3.5"),
        ):
            self.assertTrue(supports_progress(engine, version))
        for engine, version in (("bambustudio", "02.09.01.71"), ("snapmakerorca", "2.5.3"),
                                ("prusaslicer", "2.9.7"), ("cura", "5.12.0"), ("elegooslicer", "1.5.3.6"),
                                ("crealityprint", "7.3.1"), ("anycubicslicernext", "2.0.0.7")):
            self.assertFalse(supports_progress(engine, version))

    def test_parser_fragmentation_filtering_and_resynchronization(self):
        parser = Frames()
        frame = wire({**record(), "message": "private-model-name"})
        self.assertEqual(list(parser.feed(frame[:17])), [])
        self.assertEqual(list(parser.feed(frame[17:])), [record()])
        self.assertEqual(list(parser.feed(wire(record(39)) + wire(record(True)) + wire(record(101)))), [])
        self.assertEqual(list(parser.feed(b"a" * 4096)), [])
        self.assertEqual(list(parser.feed(b"bad\n" + wire(record(50)))), [record(50)])

    def test_live_reader_and_cleanup_on_failure(self):
        job_id = str(uuid4())
        with tempfile.TemporaryDirectory() as workdir:
            def runner(binary, directory, **kwargs):
                self.assertTrue(kwargs["native_progress"])
                with open(Path(directory) / _FIFO_NAME, "wb", buffering=0) as stream:
                    stream.write(wire(record()))
                deadline = monotonic() + 3
                while get_progress(job_id) is None and monotonic() < deadline:
                    sleep(0.01)
                self.assertEqual(get_progress(job_id), record())
                raise ValueError("engine failed")
            with self.assertRaisesRegex(ValueError, "engine failed"):
                run_with_native_progress(job_id, runner, "/orca", workdir)
            self.assertIsNone(get_progress(job_id))
            self.assertFalse((Path(workdir) / _FIFO_NAME).exists())

    def test_fifo_setup_failure_still_runs_unmodified(self):
        runner = Mock(return_value="slice")
        with tempfile.TemporaryDirectory() as workdir, patch("os.mkfifo", side_effect=OSError):
            self.assertEqual(run_with_native_progress(str(uuid4()), runner, "/orca", workdir), "slice")
        runner.assert_called_once_with("/orca", workdir)

    def test_bambu_only_adds_fixed_pipe_when_enabled(self):
        with tempfile.TemporaryDirectory() as workdir:
            for enabled in (False, True):
                with self.subTest(enabled=enabled), patch(
                    "slicer_worker.bambu_runner.bambu_command", return_value=["/fake/bambu", "input.3mf"],
                ), patch("slicer_worker.bambu_runner.subprocess.Popen") as popen:
                    popen.return_value.returncode = 126
                    with self.assertRaisesRegex(WorkerError, "status 126"):
                        run_bambu("/fake/bambu", workdir, native_progress=enabled)
                    flags = ["--pipe", str(Path(workdir) / _FIFO_NAME)] if enabled else []
                    self.assertEqual(popen.call_args.args[0], ["/fake/bambu", *flags, "input.3mf"])

    def test_worker_http_progress_scope(self):
        handler = Handler.__new__(Handler)
        handler._json = Mock()
        handler.path = "/v1/jobs/" + str(uuid4()) + "/progress"
        handler.headers = {}
        token = "temporary-worker-token" * 2
        with patch.dict(os.environ, {"SLICER_WORKER_TOKEN": token}), patch("slicer_worker.service.get_progress") as read:
            handler.do_GET()
            self.assertEqual(handler._json.call_args.args[0], 403)
            read.assert_not_called()
            handler.headers["Authorization"] = "Bearer " + token
            read.return_value = record()
            handler.do_GET()
            self.assertEqual(handler._json.call_args.args, (200, record()))
            read.return_value = None
            handler.do_GET()
            self.assertEqual(handler._json.call_args.args[0], 404)
            handler.path = "/v1/jobs/" + str(uuid4()).upper() + "/progress"
            handler.do_GET()
            self.assertEqual(handler._json.call_args.args[0], 404)
            self.assertEqual(read.call_count, 2)
