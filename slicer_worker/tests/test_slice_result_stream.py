import base64
import hashlib
import io
import json
from unittest import TestCase
from unittest.mock import Mock

from slicer_worker.service import Handler


class SliceResultStreamTests(TestCase):
    def handler(self):
        handler = Handler.__new__(Handler)
        handler.send_response = Mock()
        handler.send_header = Mock()
        handler.end_headers = Mock()
        handler.wfile = io.BytesIO()
        return handler

    def test_wire_envelope_is_unchanged_across_block_boundaries(self):
        block = 192 * 1024
        for size in (1, 2, 3, block - 1, block, block + 1, block + 2, 3 * block):
            with self.subTest(size=size):
                data = (b"G1 X3 E2\n" * size)[:size]
                handler = self.handler()
                handler._slice_result(data, size)
                actual = handler.wfile.getvalue()
                previous = json.dumps({
                    "status": "completed", "bytes": size,
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "gcode": base64.b64encode(data).decode("ascii"),
                }, separators=(",", ":")).encode("utf-8")
                self.assertEqual(actual, previous)
                handler.send_response.assert_called_once_with(200)
                handler.send_header.assert_any_call("Content-Length", str(len(actual)))
                handler.send_header.assert_any_call("Cache-Control", "no-store")

    def test_disconnection_stops_at_first_failed_write(self):
        handler = self.handler()
        handler.wfile = Mock()
        handler.wfile.write.side_effect = [None, BrokenPipeError()]
        handler._slice_result(b"x" * (1024 * 1024), 1024 * 1024)
        self.assertEqual(handler.wfile.write.call_count, 2)
