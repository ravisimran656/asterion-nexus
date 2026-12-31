"""Asterion Nexus HTTP/REST adapter; no third-party runtime dependencies.

GET operations return JSON resources and role-specific workflow descriptors.
POST operations delegate to component interfaces inside SQLite transactions.
"""

from __future__ import annotations
import argparse
import json
import logging
import mimetypes
import sqlite3
import threading
import time
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, unquote
from model.db import initialise, connect
from . import auth
from .common import APIError, check
from .components import Nexus

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
LOG = logging.getLogger("nexus")
mimetypes.add_type("application/manifest+json", ".webmanifest")
mimetypes.add_type("text/javascript", ".js")
MAX_BODY = 131072


class RateLimiter:
    """Small in-process per-client failure throttle (demo)."""

    def __init__(self):
        self.failures = defaultdict(deque)
        self.lock = threading.Lock()

    def allowed(self, ip):
        t = time.monotonic()
        with self.lock:
            events = self.failures.get(ip, deque())
            while events and t - events[0] > 60:
                events.popleft()
            return len(events) < 12

    def failed(self, ip):
        with self.lock:
            self.failures[ip].append(time.monotonic())
            if len(self.failures) > 1000:
                self.failures.pop(next(iter(self.failures)), None)

    def reset(self, ip):
        with self.lock:
            self.failures.pop(ip, None)


class NexusServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, database=None):
        super().__init__(address, Handler)
        self.database = database
        self.limiter = RateLimiter()
        db = initialise(database)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            auth.init_auth(db)
        finally:
            db.close()


class Handler(BaseHTTPRequestHandler):
    server_version = "AsterionNexus/1.0"
    sys_version = ""

    def log_message(self, format, *args):
        LOG.info("%s %s", self.client_address[0], format % args)

    def _headers(self, status, media, length):
        self.send_response(status)
        self.send_header("Content-Type", media)
        self.send_header("Content-Length", str(length))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'",
        )
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def _json(self, status, body):
        payload = json.dumps(
            body, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
        self._headers(status, "application/json; charset=utf-8", len(payload))
        if self.command != "HEAD":
            self.wfile.write(payload)

    def _error(self, err):
        body = {"error": err.message}
        if err.details is not None:
            body["details"] = err.details
        self._json(err.status, body)

    def _body(self):
        check(
            self.headers.get("Content-Type", "").split(";")[0].strip() == "application/json",
            "JSON request body required",
            415,
        )
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise APIError(400, "Invalid request length")
        check(0 < length <= MAX_BODY, "Missing or oversized request body", 413)
        try:
            d = json.loads(self.rfile.read(length))
        except (ValueError, UnicodeError):
            raise APIError(400, "Malformed JSON")
        check(isinstance(d, dict), "JSON object required")
        return d

    def do_GET(self):
        self._route(False)

    def do_HEAD(self):
        self._route(False)

    def do_POST(self):
        self._route(True)

    def _route(self, post):
        try:
            u = urlsplit(self.path)
            path = unquote(u.path)
            if not path.startswith("/api/"):
                check(not post, "Method not allowed", 405)
                return self._static(path)
            self._api(path, u.query, post)
        except APIError as exc:
            self._error(exc)
        except sqlite3.IntegrityError:
            # Hide database/table details while reporting constraint conflict.
            self._error(APIError(409, "Operation violates a data integrity or workflow constraint"))
        except sqlite3.OperationalError:
            LOG.exception("Database operation failed")
            self._error(APIError(503, "Service temporarily unavailable"))
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            LOG.exception("Unexpected request failure")
            self._error(APIError(500, "Unexpected server error"))

    def _api(self, path, query, post):
        if path == "/api/health" and not post:
            db = connect(self.server.database)
            try:
                db.execute("SELECT 1").fetchone()
            finally:
                db.close()
            return self._json(200, {"status": "ok", "service": "asterion-nexus"})
        db = connect(self.server.database)
        user = None
        try:
            if path == "/api/demo-users" and not post:
                return self._json(
                    200, {"users": auth.public_users(db), "password": auth.DEMO_PASSWORD}
                )
            if path == "/api/login" and post:
                check(
                    self.server.limiter.allowed(self.client_address[0]),
                    "Too many login attempts; try again shortly",
                    429,
                )
                try:
                    result = auth.login(db, self._body())
                except APIError:
                    self.server.limiter.failed(self.client_address[0])
                    raise
                self.server.limiter.reset(self.client_address[0])
                db.commit()
                return self._json(200, result)
            user = auth.authenticate(db, self.headers.get("Authorization", ""))
            if path == "/api/me" and not post:
                return self._json(200, user)
            if path == "/api/logout" and post:
                auth.logout(db, self.headers.get("Authorization", ""), user)
                db.commit()
                return self._json(200, {"message": "Session ended"})
            nexus = Nexus(db)
            if path == "/api/components" and not post:
                return self._json(200, nexus.architecture())
            if path == "/api/dashboard" and not post:
                return self._json(200, nexus.reporting.overview(user))
            if path == "/api/search" and not post:
                term = parse_qs(query).get("q", [""])[0]
                result = nexus.reporting.search(user, term)
                db.commit()
                return self._json(200, result)
            parts = path.strip("/").split("/")
            if len(parts) in (2, 3) and parts[1] in nexus.services:
                service = nexus.services[parts[1]]
                if user["role"] == "director" and parts[1] in (
                    "knowledge",
                    "assignments",
                    "inspections",
                ):
                    if post:
                        raise APIError(
                            403,
                            "Director access is limited to disclosure-controlled reporting and permitted discovery",
                        )
                    return self._json(
                        200,
                        {"title": "Restricted operational detail", "sections": [], "actions": []},
                    )
                if not post and len(parts) == 2:
                    return self._json(200, service.describe(user))
                if post and len(parts) == 3:
                    body = self._body()
                    # One transaction per operation: checks, writes and audit commit together.
                    db.execute("BEGIN IMMEDIATE")
                    try:
                        result = service.execute(user, parts[2], body)
                        auth.audit(
                            db,
                            user,
                            parts[1] + "/" + parts[2],
                            result.get("data", {}).get("id", "workflow"),
                        )
                        db.commit()
                    except BaseException:
                        db.rollback()
                        raise
                    return self._json(200, result)
                raise APIError(405, "Method not allowed")
            raise APIError(404, "API route not found")
        except APIError as err:
            db.rollback()
            if user is not None:
                try:
                    auth.audit(
                        db, user, path, "request", "denied" if err.status == 403 else "rejected"
                    )
                    db.commit()
                except sqlite3.Error:
                    db.rollback()
            raise
        finally:
            db.close()

    def _static(self, path):
        if path == "/":
            path = "/index.html"
        # No path traversal, no directory listings, no source/database exposure.
        file = (FRONTEND / path.lstrip("/")).resolve()
        check(file.is_relative_to(FRONTEND.resolve()) and file.is_file(), "Page not found", 404)
        media = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        payload = file.read_bytes()
        self._headers(
            200,
            media
            + (
                "; charset=utf-8"
                if media.startswith("text/") or media == "application/javascript"
                else ""
            ),
            len(payload),
        )
        if self.command != "HEAD":
            self.wfile.write(payload)


def main():
    parser = argparse.ArgumentParser(description="Run Asterion Nexus demonstration server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--db", default=None, help="SQLite file path (defaults to NEXUS_DB or data/nexus.sqlite3)"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    server = NexusServer((args.host, args.port), args.db)
    LOG.info("Asterion Nexus serving http://%s:%s", args.host, server.server_port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
