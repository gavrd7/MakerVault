#!/usr/bin/env python3
"""Exercise the real MakerVault device API without a physical Weigh Station."""
import argparse
import http.client
import json
import os
import re
import secrets
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import UUID, uuid4

BASE = "/api/device/v1"
REQUESTS = BASE + "/weigh-requests/"
MAX_REPLY = 16 * 1024
FINAL = {"confirmed", "cancelled", "expired", "unavailable"}


class SimulatorError(Exception):
    pass


class ReplyError(SimulatorError):
    def __init__(self, status, body, retry_after=None):
        self.status = status
        self.retry_after = retry_after
        message = body.get("error") if isinstance(body, dict) else None
        super().__init__(f"MakerVault returned HTTP {status}" + (f": {message}" if message else "."))


class TransportError(SimulatorError):
    pass


class NoRedirects(HTTPRedirectHandler):
    """Do not follow a redirect, even to the same host."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def origin(url, allow_local_http=False):
    try:
        parts = urlsplit(url)
        parts.port  # Validate a supplied port.
        host = parts.hostname
    except ValueError as exc:
        raise SimulatorError("Enter a valid MakerVault origin.") from exc
    if (not host or parts.username is not None or parts.password is not None or
            parts.path not in ("", "/") or parts.query or parts.fragment or
            any(c.isspace() for c in url)):
        raise SimulatorError("Supply just the MakerVault origin, e.g. https://maker.example.org.")
    if parts.scheme != "https" and not (
        allow_local_http and parts.scheme == "http" and host in {"127.0.0.1", "::1", "localhost"}
    ):
        raise SimulatorError("Use HTTPS, or explicitly allow HTTP for local DEBUG only.")
    return f"{parts.scheme}://{parts.netloc}"


class Client:
    def __init__(self, base_url, token=None, allow_local_http=False):
        self.origin = origin(base_url, allow_local_http)
        self.token = token
        self.opener = build_opener(NoRedirects(), ProxyHandler({}))

    def request(self, method, path, data=None, *, authenticate=True):
        headers = {"Accept": "application/json"}
        if authenticate:
            if not self.token:
                raise SimulatorError("Pair this simulator first.")
            if not re.fullmatch(r"[A-Za-z0-9._~-]{1,256}", self.token):
                raise SimulatorError("Invalid credential format.")
            headers["Authorization"] = f"Bearer {self.token}"
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = Request(self.origin + path, method=method, headers=headers,
                          data=json.dumps(data).encode("ascii") if data is not None else None)
        try:
            with self.opener.open(request, timeout=8) as response:
                try:
                    return response.status, self.read_json(response)
                except SimulatorError as exc:
                    raise TransportError("Response could not be read as a device reply.") from exc
        except HTTPError as exc:
            with exc:
                try:
                    body = self.read_json(exc)
                except SimulatorError:
                    body = {}
            retry = exc.headers.get("Retry-After")
            raise ReplyError(exc.code, body, int(retry) if retry and retry.isascii() and retry.isdecimal() and len(retry) <= 5 else None) from None
        except (URLError, TimeoutError, ConnectionError, http.client.HTTPException) as exc:
            raise TransportError("Could not read a response. Check the connection and TLS trust.") from exc

    @staticmethod
    def read_json(response):
        raw = response.read(MAX_REPLY + 1)
        if len(raw) > MAX_REPLY:
            raise SimulatorError("Unexpectedly large device response.")
        try:
            body = json.loads(raw)
        except (ValueError, UnicodeDecodeError) as exc:
            raise SimulatorError("MakerVault did not return JSON.") from exc
        if not isinstance(body, dict):
            raise SimulatorError("MakerVault returned an unexpected response.")
        return body


def poll_until(check, timeout, interval, *, retry_transport=False):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        delay = interval
        try:
            value = check()
        except ReplyError as exc:
            if exc.status != 429:
                raise
            delay = max(delay, exc.retry_after or 0)
        except TransportError:
            if not retry_transport:
                raise
        else:
            if value is not None:
                return value
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(delay, remaining))
    raise SimulatorError("Timed out waiting for MakerVault.")


def pair(client, uid):
    secret = secrets.token_urlsafe(32)
    _, started = client.request("POST", BASE + "/pairing/start/", {
        "device_uid": uid, "device_type": "filament_scale", "claim_secret": secret,
    }, authenticate=False)
    pairing_id = UUID(started["pairing_id"])
    print(f"Pairing code: {started['confirmation_code']} (expires in five minutes).")
    print("On MakerVault, open Settings → Connected Devices. Choose Weigh Station, then approve")
    print("the code with the Weight measurements and Device status permissions enabled.", flush=True)

    def check():
        status, body = client.request("POST", f"{BASE}/pairing/{pairing_id}/complete/",
                                      {"claim_secret": secret}, authenticate=False)
        if status == 202:
            return None
        if status == 200 and body.get("status") == "paired" and body.get("api_key"):
            return body
        raise SimulatorError("Unexpected pairing response.")

    try:
        paired = poll_until(check, 295, 4)
    except (TransportError, ReplyError) as exc:
        # The server delivers a credential only once. Never print or silently
        # re-issue a secret if the response may have been lost.
        if isinstance(exc, TransportError) or exc.status == 410:
            raise SimulatorError("Pairing may have completed without a response. Check Connected Devices and revoke or remove the simulator before pairing again.") from exc
        raise
    client.token = paired["api_key"]
    print(f"Paired device {paired['device_id']}. Its key stays in this process; remove or revoke the simulator when finished.")


def heartbeat(client, calibration, *, listen=False):
    client.request("POST", BASE + "/heartbeat/", {
        "firmware_version": "dev-simulator",
        "capabilities": ["weigh_requests"] if listen else [],
        "status": {"wifi": "connected", "api": "ok", "hardware": "ok", "calibration": calibration},
    })


def confirm(client, reading):
    """Replay only the exact confirmed preview, after checking the outcome."""
    confirm_path = BASE + "/measurements/confirm/"
    status_path = f"{BASE}/measurements/requests/{UUID(reading['request_id'])}/"
    try:
        return client.request("POST", confirm_path, reading)[1]
    except (TransportError, ReplyError) as exc:
        if isinstance(exc, ReplyError) and exc.status < 500:
            raise
    try:
        _, status = client.request("GET", status_path)
    except ReplyError as exc:
        if exc.status != 404:
            raise
        try:
            return client.request("POST", confirm_path, reading)[1]
        except (TransportError, ReplyError) as retry_error:
            if isinstance(retry_error, ReplyError) and retry_error.status < 500:
                raise
            _, status = client.request("GET", status_path)
    if status.get("confirmed") is not True:
        raise SimulatorError("Confirmation outcome unknown. Check weight history before trying a new reading.")
    return status


def confirm_prompt(question):
    try:
        return input(question).strip().casefold() == "yes"
    except EOFError:
        return False


def weights(args, known_tare=None):
    result = {"gross_weight_g": args.weight}
    if args.session_tared:
        return {**result, "tare_weight_g": "0", "weighing_mode": "session_tared"}
    tare = args.tare if args.tare is not None else known_tare
    if tare is None:
        raise SimulatorError("No empty spool weight is known. Use --tare with a verified empty-spool weight.")
    return {**result, "tare_weight_g": tare}


def standalone(client, args):
    _, found = client.request("POST", BASE + "/spools/identify/", {"kind": args.kind, "uid": args.tag})
    if not found.get("found"):
        print(json.dumps(found, indent=2))
        return
    spool = found["spool"]
    print(json.dumps(spool, indent=2))
    reading = {
        "request_id": str(uuid4()), "target_type": "spool", "target_id": str(UUID(spool["id"])),
        "update_inventory": True, **weights(args, (spool.get("known_tare") or {}).get("weight_g")),
    }
    _, preview = client.request("POST", BASE + "/measurements/preview/", reading)
    print(json.dumps(preview["preview"], indent=2))
    if not confirm_prompt("Update inventory? Type yes to confirm: "):
        print("Cancelled. Inventory was not changed.")
        return
    try:
        result = confirm(client, {**reading, "preview_receipt": preview["preview_receipt"]})
    except SimulatorError:
        print(f"To recover the outcome, check weight history or query request {reading['request_id']}.", file=sys.stderr)
        raise
    print(json.dumps(result, indent=2))


def listen(client, args):
    next_heartbeat = time.monotonic() + 60

    def keep_online():
        nonlocal next_heartbeat
        if time.monotonic() >= next_heartbeat:
            heartbeat(client, args.calibration, listen=True)
            next_heartbeat = time.monotonic() + 60

    def fetch_pending():
        keep_online()
        return client.request("GET", BASE + "/pending-work/")[1].get("weigh_request")

    print("Waiting for a Weigh spool request. Select this station from MakerVault.", flush=True)
    request = poll_until(fetch_pending, args.timeout, 5, retry_transport=True)
    path = f"{REQUESTS}{UUID(request['id'])}/"
    print(json.dumps(request, indent=2))

    def action(name, **fields):
        try:
            return client.request("POST", path, {"action": name, **fields})[1]["request"]
        except (TransportError, ReplyError) as exc:
            if isinstance(exc, ReplyError) and exc.status < 500:
                raise
            recovered = client.request("GET", path)[1]["request"]
            completed = {"accept": {"accepted", "ready"}, "submit": {"ready"}, "cancel": set()}[name]
            if recovered["status"] in completed | FINAL:
                return recovered
            return client.request("POST", path, {"action": name, **fields})[1]["request"]

    if request["status"] == "pending":
        request = action("accept")
    if request["status"] in FINAL:
        print(json.dumps(request, indent=2))
        return
    if args.cancel:
        print(json.dumps(action("cancel"), indent=2))
        return
    if request["status"] == "accepted":
        spool = request.get("spool") or {}
        request = action("submit", measurement=weights(args, (spool.get("known_tare") or {}).get("weight_g")))
    if request["status"] != "ready":
        print(json.dumps(request, indent=2))
        return
    print("Measurement sent. Review and confirm or cancel in MakerVault.", flush=True)

    def fetch_final():
        keep_online()
        current = client.request("GET", path)[1]["request"]
        return current if current["status"] in FINAL else None

    print(json.dumps(poll_until(fetch_final, args.timeout, 3, retry_transport=True), indent=2))


def timeout_seconds(value):
    value = int(value)
    if not 1 <= value <= 600:
        raise argparse.ArgumentTypeError("timeout must be between 1 and 600 seconds")
    return value


def parser():
    p = argparse.ArgumentParser(description=__doc__, epilog="Use a test spool and account. A real confirmation updates real inventory.")
    p.add_argument("origin", help="MakerVault HTTPS origin")
    p.add_argument("--device-uid", default=f"weigh-simulator-{uuid4().hex}",
                   help="stable test identifier, if intentionally re-pairing")
    p.add_argument("--allow-local-http", action="store_true", help="only for localhost with DEBUG enabled")
    p.add_argument("--calibration", choices=("calibrated", "uncalibrated", "unknown"), default="unknown")
    modes = p.add_subparsers(dest="mode", required=True)
    scan = modes.add_parser("standalone", help="identify an RFID tag and review or confirm a simulated reading")
    scan.add_argument("--kind", choices=("rfid", "nfc"), default="rfid")
    scan.add_argument("--tag", required=True, help="test tag UID")
    pending = modes.add_parser("listen", help="take one app-initiated weighing request")
    pending.add_argument("--timeout", type=timeout_seconds, default=180, metavar="SECONDS")
    pending.add_argument("--cancel", action="store_true", help="cancel after accepting instead of sending a reading")
    status = modes.add_parser("status", help="recover the outcome with the same credential")
    status.add_argument("request_id", type=UUID)
    for mode in (scan, pending):
        mode.add_argument("--weight", required=(mode is scan), help="stable reading in grams (decimal string)")
        tare = mode.add_mutually_exclusive_group()
        tare.add_argument("--tare", help="verified empty-spool weight in grams")
        tare.add_argument("--session-tared", action="store_true", help="reading is filament-only after a verified empty-spool session tare")
    return p


def main(argv=None):
    p = parser()
    args = p.parse_args(argv)
    if args.mode == "listen" and not args.cancel and args.weight is None:
        p.error("listen needs --weight unless --cancel is used")
    try:
        client = Client(args.origin, os.environ.get("MAKERVAULT_WEIGH_TOKEN"), args.allow_local_http)
        if args.mode == "status":
            if not client.token:
                raise SimulatorError("Set MAKERVAULT_WEIGH_TOKEN to the same credential used to confirm.")
            _, result = client.request("GET", f"{BASE}/measurements/requests/{args.request_id}/")
            print(json.dumps(result, indent=2))
            return 0
        if not client.token:
            pair(client, args.device_uid)
        heartbeat(client, args.calibration, listen=args.mode == "listen")
        (standalone if args.mode == "standalone" else listen)(client, args)
    except (SimulatorError, KeyError, ValueError, TypeError) as exc:
        print(f"Simulation stopped: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Simulation interrupted. Check MakerVault for any outstanding request.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
