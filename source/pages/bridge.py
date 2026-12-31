"""Runs the unmodified REST adapter without a network socket.

GitHub Pages serves static files only, so the Pages demonstration executes the
Python backend inside the visitor's browser. Each request is passed to the same
server.Handler class that the container uses, as raw HTTP bytes.
"""
import hashlib
import hmac
import io
import types


def _pbkdf2(name, password, salt, iterations):
    """The browser build of Python has no OpenSSL, so provide PBKDF2-HMAC-SHA256."""
    key = hmac.new(password, digestmod=name)

    def sign(data):
        copy = key.copy()
        copy.update(data)
        return copy.digest()
    block = sign(salt + b"\x00\x00\x00\x01")
    total = int.from_bytes(block, "big")
    for _ in range(iterations - 1):
        block = sign(block)
        total ^= int.from_bytes(block, "big")
    return total.to_bytes(32, "big")


if not hasattr(hashlib, "pbkdf2_hmac"):
    hashlib.pbkdf2_hmac = _pbkdf2

from backend import auth, server  # noqa: E402  (needs the function above)
from model.db import initialise  # noqa: E402

DATABASE = "/data/nexus.sqlite3"
auth.ITERATIONS = 1000  # demonstration accounts are public; the container uses 210,000

_db = initialise(DATABASE)
auth.init_auth(_db)
_db.close()
_server = types.SimpleNamespace(database=DATABASE, limiter=server.RateLimiter())


def handle(method, path, token, body):
    """Return (status, JSON text) for one request."""
    payload = body.encode()
    head = [f"{method} {path} HTTP/1.0", "Content-Type: application/json",
            f"Content-Length: {len(payload)}"]
    if token:
        head.append("Authorization: " + token)
    handler = server.Handler.__new__(server.Handler)
    handler.server = _server
    handler.client_address = ("browser", 0)
    handler.rfile = io.BytesIO("\r\n".join(head).encode() + b"\r\n\r\n" + payload)
    handler.wfile = io.BytesIO()
    handler.handle_one_request()
    header, _, content = handler.wfile.getvalue().partition(b"\r\n\r\n")
    return int(header.split()[1]), content.decode()
