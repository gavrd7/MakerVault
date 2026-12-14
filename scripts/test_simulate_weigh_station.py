import contextlib
import io
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

import simulate_weigh_station as sim


class WeighStationSimulatorTest(unittest.TestCase):
    def test_origin_must_be_https_except_explicit_loopback(self):
        self.assertEqual(sim.origin("https://maker.example.org:8443/"), "https://maker.example.org:8443")
        self.assertEqual(sim.origin("http://[::1]:8000", True), "http://[::1]:8000")
        self.assertEqual(sim.origin("http://localhost:8000", True), "http://localhost:8000")
        for url, allow in (("http://localhost:8000", False), ("http://example.org", True),
                           ("https://user:pass@example.org", False), ("https://example.org/a", False),
                           ("https://example.org:bad", False), ("https://example.org?token=test", False)):
            with self.subTest(url=url), self.assertRaises(sim.SimulatorError):
                sim.origin(url, allow)

    def test_redirect_handler_refuses_to_forward_credentials(self):
        self.assertIsNone(sim.NoRedirects().redirect_request(
            None, None, 307, "redirect", {}, "https://other.example.org"
        ))

    def test_pairing_displays_code_but_never_key_and_heartbeat_uses_key(self):
        client = Mock()
        pairing, device_id = str(uuid4()), str(uuid4())
        client.request.side_effect = [(201, {"confirmation_code": "12345678", "pairing_id": pairing}),
                                      (202, {"status": "pending"}),
                                      (200, {"status": "paired", "device_id": device_id, "api_key": "private-test-token"}),
                                      (200, {"status": "ok"})]
        output = io.StringIO()
        with contextlib.redirect_stdout(output), patch.object(sim.time, "sleep"):
            sim.pair(client, "simulated-test-device")
            sim.heartbeat(client, "calibrated", listen=True)
        self.assertIn("12345678", output.getvalue())
        self.assertNotIn("private-test-token", output.getvalue())
        self.assertEqual(client.token, "private-test-token")
        args, kwargs = client.request.call_args_list[0]
        self.assertEqual(args[2]["device_type"], "filament_scale")
        self.assertEqual(len(args[2]["claim_secret"]), 43)
        self.assertFalse(kwargs["authenticate"])
        self.assertEqual(client.request.call_args.args[2]["capabilities"], ["weigh_requests"])

    def test_lost_confirmation_is_checked_before_retry(self):
        client = Mock()
        reading = {"request_id": str(uuid4()), "preview_receipt": "original", "gross_weight_g": "784"}
        client.request.side_effect = [sim.TransportError(), (200, {"confirmed": True})]
        self.assertEqual(sim.confirm(client, reading), {"confirmed": True})
        self.assertEqual([call.args[0] for call in client.request.call_args_list], ["POST", "GET"])

        client.reset_mock()
        client.request.side_effect = [sim.TransportError(), sim.ReplyError(404, {}), (201, {"created": True})]
        self.assertEqual(sim.confirm(client, reading), {"created": True})
        self.assertEqual([call.args[0] for call in client.request.call_args_list], ["POST", "GET", "POST"])
        self.assertIs(client.request.call_args_list[0].args[2], client.request.call_args_list[2].args[2])

    def test_confirmation_conflict_is_not_retried(self):
        client = Mock()
        client.request.side_effect = sim.ReplyError(409, {"error": "spool changed"})
        with self.assertRaisesRegex(sim.ReplyError, "spool changed"):
            sim.confirm(client, {"request_id": str(uuid4())})
        client.request.assert_called_once()

    def test_standalone_cancellation_never_calls_confirm(self):
        client = Mock()
        spool_id = str(uuid4())
        client.request.side_effect = [
            (200, {"found": True, "spool": {"id": spool_id, "known_tare": {"weight_g": "224"}}}),
            (200, {"preview": {"net_weight_g": "560"}, "preview_receipt": "test-receipt"}),
        ]
        args = SimpleNamespace(kind="rfid", tag="AB123456", weight="784", tare=None, session_tared=False)
        with contextlib.redirect_stdout(io.StringIO()), patch.object(sim, "confirm_prompt", return_value=False):
            sim.standalone(client, args)
        self.assertEqual(client.request.call_args_list[-1].args[1], sim.BASE + "/measurements/preview/")
        self.assertEqual(client.request.call_count, 2)

    def test_missing_tare_does_not_invent_one(self):
        args = SimpleNamespace(weight="784", tare=None, session_tared=False)
        with self.assertRaisesRegex(sim.SimulatorError, "No empty spool weight"):
            sim.weights(args)
        args.session_tared = True
        self.assertEqual(sim.weights(args, "224"), {
            "gross_weight_g": "784", "tare_weight_g": "0", "weighing_mode": "session_tared",
        })

    def test_app_job_accepts_submits_then_waits_for_browser(self):
        client = Mock()
        request = {"id": str(uuid4()), "status": "pending", "spool": {"known_tare": {"weight_g": "224"}}}
        client.request.side_effect = [
            (200, {"weigh_request": request}),
            (200, {"request": {**request, "status": "accepted"}}),
            (200, {"request": {**request, "status": "ready"}}),
            (200, {"request": {**request, "status": "confirmed"}}),
        ]
        args = SimpleNamespace(timeout=60, weight="784", tare=None, session_tared=False, cancel=False)
        with contextlib.redirect_stdout(io.StringIO()):
            sim.listen(client, args)
        calls = client.request.call_args_list
        self.assertEqual(calls[0].args, ("GET", sim.BASE + "/pending-work/"))
        self.assertEqual(calls[1].args[2], {"action": "accept"})
        self.assertEqual(calls[2].args[2], {"action": "submit", "measurement": {"gross_weight_g": "784", "tare_weight_g": "224"}})
        self.assertEqual(calls[3].args, ("GET", f"{sim.REQUESTS}{request['id']}/"))
