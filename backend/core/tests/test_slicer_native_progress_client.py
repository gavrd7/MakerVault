import json
from unittest.mock import MagicMock, patch
from uuid import UUID

from django.test import SimpleTestCase
from urllib3.exceptions import ReadTimeoutError

from core.slicer_worker_client import read_native_progress


class SlicerNativeProgressClientTests(SimpleTestCase):
    identifier = UUID("3d762860-94b4-46e4-8ab8-9d2a49491182")
    payload = {"plate_index": 1, "plate_count": 1, "plate_percent": 42, "total_percent": 41}

    def call(self, raw=None, *, status=200, failure=None):
        session = MagicMock()
        response = session.get.return_value.__enter__.return_value
        response.status_code = status
        response.raw.read.return_value = raw if raw is not None else json.dumps(self.payload).encode()
        response.raw.read.side_effect = failure
        with patch("core.slicer_worker_client.worker_settings", return_value=("http://worker", "fake-token")), \
                patch("core.slicer_worker_client._session", return_value=session):
            result = read_native_progress(self.identifier)
        session.get.assert_called_once_with(
            f"http://worker/v1/jobs/{self.identifier}/progress",
            headers={"Authorization": "Bearer fake-token"},
            timeout=(0.4, 0.7), allow_redirects=False, stream=True,
        )
        session.close.assert_called_once()
        if status == 200:
            response.raw.read.assert_called_once_with(1025, decode_content=True)
        return result

    def test_valid_counter_does_not_return_private_payload(self):
        self.assertEqual(self.call(json.dumps({**self.payload, "message": "private.stl"}).encode()), self.payload)

    def test_older_worker_bad_data_and_transport_timeouts_safely_fall_back(self):
        self.assertIsNone(self.call(status=404))
        self.assertIsNone(self.call(status=302))
        self.assertIsNone(self.call(b"x" * 1025))
        self.assertIsNone(self.call(b"{bad json"))
        self.assertIsNone(self.call(failure=ReadTimeoutError(None, "/progress", "timeout")))
        for field, value in (("plate_index", 2), ("plate_count", 0), ("plate_percent", True),
                             ("total_percent", 101), ("total_percent", -1)):
            with self.subTest(field=field, value=value):
                self.assertIsNone(self.call(json.dumps({**self.payload, field: value}).encode()))
