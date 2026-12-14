import json
import os
from pathlib import Path
import tempfile
from time import monotonic, sleep
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

from slicer_worker.native_progress import Frames, _FIFO_NAME, get_progress, run_orca_with_progress
from slicer_worker.service import Handler


def record(total=40):
    return {"plate_index": 1, "plate_count": 1, "plate_percent": 38, "total_percent": total}


def wire(data):
    return json.dumps(data).encode() + b"\n"


class NativeProgressTests(TestCase):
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
                run_orca_with_progress(job_id, runner, "/orca", workdir)
            self.assertIsNone(get_progress(job_id))
            self.assertFalse((Path(workdir) / _FIFO_NAME).exists())

    def test_fifo_setup_failure_still_runs_unmodified(self):
        runner = Mock(return_value="slice")
        with tempfile.TemporaryDirectory() as workdir, patch("os.mkfifo", side_effect=OSError):
            self.assertEqual(run_orca_with_progress(str(uuid4()), runner, "/orca", workdir), "slice")
        runner.assert_called_once_with("/orca", workdir)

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
