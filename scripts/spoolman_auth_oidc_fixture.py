"""Disposable test-only resource gateway for the real Keycloak/Spoolman NG CI matrix.

Validates signed access tokens from the pinned Keycloak container, then forwards
inventory API requests to the loopback-only, unauthenticated NG container. It is
NOT a supported production reverse proxy and must never bind on a public NIC.
"""
import json
import os
import ssl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import jwt
import requests

ISSUER = "https://localhost:18443/realms/mv-spool-test"
UPSTREAM = "http://127.0.0.1:17802"
PREFIX = "/protected/api/v1/"
CERT_DIR = Path(os.environ["MV_SPOOLMAN_CERT_DIR"])
context = ssl.create_default_context(cafile=str(CERT_DIR / "local.crt"))
jwks = jwt.PyJWKClient(ISSUER + "/protocol/openid-connect/certs", ssl_context=context, timeout=5)


class Gateway(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        # No request contents or Authorization values even in fixture logs.
        pass

    def _reject(self, status):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"error":"request denied"}')

    def do_GET(self):
        self._forward()

    def do_PATCH(self):
        self._forward()

    def _forward(self):
        if not self.path.startswith(PREFIX):
            self._reject(404)
            return
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            self._reject(401)
            return
        try:
            token = auth.removeprefix("Bearer ")
            claims = jwt.decode(
                token,
                jwks.get_signing_key_from_jwt(token).key,
                algorithms=["RS256"],
                audience="spoolman-test",
                issuer=ISSUER,
                options={"require": ["exp", "iss", "aud", "sub"]},
            )
            if claims.get("azp") != "makervault-test":
                self._reject(403)
                return
        except jwt.PyJWTError:
            self._reject(401)
            return
        try:
            content_length = int(self.headers.get("Content-Length", 0))
            if not 0 <= content_length <= 8192:
                self._reject(400)
                return
            # Prefix is replaced locally; never forward a user-supplied host or auth header.
            path = "/api/v1/" + self.path.removeprefix(PREFIX)
            body = json.loads(self.rfile.read(content_length)) if content_length else None
            response = requests.request(self.command, UPSTREAM + path, json=body,
                                        timeout=5, allow_redirects=False)
        except (ValueError, requests.RequestException):
            self._reject(502)
            return
        self.send_response(response.status_code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(response.content)


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", 18444), Gateway)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(CERT_DIR / "local.crt", CERT_DIR / "local.key")
    server.socket = tls.wrap_socket(server.socket, server_side=True)
    server.serve_forever()
