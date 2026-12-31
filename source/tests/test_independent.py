"""Additional independent HTTP and storage checks. Run from repository root."""

import json
import pathlib
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import concurrent.futures
from datetime import datetime, timedelta, timezone
from backend.server import NexusServer
from backend.auth import DEMO_PASSWORD
from model.db import connect, DOMAIN_TABLES


class IndependentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(dir=pathlib.Path(__file__).parent)
        cls.db = pathlib.Path(cls.tmp.name) / "qa.sqlite3"
        cls.server = NexusServer(("127.0.0.1", 0), cls.db)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.tmp.cleanup()

    def call(self, path, payload=None, token=None):
        h = {"Accept": "application/json"}
        if token:
            h["Authorization"] = "Bearer " + token
        if payload is not None:
            h["Content-Type"] = "application/json"
        req = urllib.request.Request(
            self.url + path,
            data=None if payload is None else json.dumps(payload).encode(),
            headers=h,
        )
        try:
            response = urllib.request.urlopen(req, timeout=10)
        except urllib.error.HTTPError as exc:
            response = exc
        with response:
            data = response.read()
            return response.code, response.headers, data

    def login(self, role):
        status, h, data = self.call("/api/login", {"username": role, "password": DEMO_PASSWORD})
        self.assertEqual(status, 200)
        return json.loads(data)["token"]

    def post(self, route, payload, token, status=200):
        code, headers, data = self.call(route, payload, token)
        self.assertEqual(code, status, data.decode())
        return json.loads(data)

    def test_01_client_resources_and_security_headers(self):
        for path in ("/", "/styles.css", "/app.js"):
            code, h, data = self.call(path)
            self.assertEqual(code, 200)
            self.assertGreater(len(data), 100)
            self.assertEqual(h["X-Content-Type-Options"], "nosniff")
            self.assertEqual(h["X-Frame-Options"], "DENY")
            self.assertIn("default-src 'self'", h["Content-Security-Policy"])
        for path in (
            "/../model/schema.sql",
            "/%2e%2e/model/schema.sql",
            "/backend/server.py",
            "/data/nexus.sqlite3",
        ):
            code, h, data = self.call(path)
            self.assertEqual(code, 404, path)

    def test_02_all_type_entities_seeded_and_referential_integrity(self):
        db = connect(self.db)
        try:
            self.assertEqual(len(DOMAIN_TABLES), 27)
            for table in DOMAIN_TABLES:
                self.assertGreater(
                    db.execute("SELECT COUNT(*) FROM " + table).fetchone()[0], 0, table
                )
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
        finally:
            db.close()

    def test_03_session_logout_revokes_token(self):
        t = self.login("auditor")
        self.assertEqual(self.call("/api/me", token=t)[0], 200)
        self.post("/api/logout", {}, t)
        self.assertEqual(self.call("/api/me", token=t)[0], 401)

    def test_04_injection_and_unknown_route(self):
        t = self.login("engineer")
        self.assertEqual(self.call("/api/search?q=%27%20OR%201%3D1%3B--", token=t)[0], 200)
        self.assertEqual(
            json.loads(self.call("/api/search?q=%27%20OR%201%3D1%3B--", token=t)[2])["resources"],
            [],
        )
        self.assertEqual(self.call("/api/no-such-route", token=t)[0], 404)
        self.post("/api/authority/revoke", {"grant_id": 1}, t, 403)

    def test_05_concurrent_booking_atomicity(self):
        t = self.login("manager")
        start = (datetime.now(timezone.utc) + timedelta(days=60)).isoformat()
        end = (datetime.now(timezone.utc) + timedelta(days=61)).isoformat()
        payload = {
            "project_id": 1,
            "professional_id": 12,
            "required_expertise": "Structural inspection",
            "starts_at": start,
            "ends_at": end,
        }
        a = self.post("/api/assignments/request", payload, t)["data"]["id"]
        b = self.post("/api/assignments/request", payload, t)["data"]["id"]
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results = list(
                pool.map(
                    lambda i: self.call("/api/assignments/hold", {"assignment_id": i}, t)[0], (a, b)
                )
            )
        self.assertEqual(sorted(results), [200, 409])
        db = connect(self.db)
        try:
            self.assertEqual(
                db.execute(
                    "SELECT COUNT(*) FROM reservation WHERE assignment_id IN (?,?) AND status='held'",
                    (a, b),
                ).fetchone()[0],
                1,
            )
        finally:
            db.close()

    def test_06_restricted_report_data(self):
        t = self.login("engineer")
        code, h, data = self.call("/api/search?q=Confidential", token=t)
        self.assertEqual(code, 200)
        self.assertFalse(json.loads(data)["resources"])
        self.post("/api/reporting/open", {"resource_id": 3}, t, 403)


if __name__ == "__main__":
    unittest.main(verbosity=2)
