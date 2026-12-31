"""Independent HTTP integration tests against fresh SQLite fixtures.

Run: python3 -m unittest backend.test_api -v
"""

from __future__ import annotations
import json
import tempfile
import threading
import unittest
import urllib.request
import urllib.error
from pathlib import Path
from datetime import datetime, timezone, timedelta
from .server import NexusServer
from .auth import DEMO_PASSWORD
from model.db import connect


class APIIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        cls.database = str(Path(cls.tmp.name) / "test.sqlite3")
        cls.server = NexusServer(("127.0.0.1", 0), cls.database)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"
        cls.tokens = {}

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=3)
        cls.tmp.cleanup()

    def call(self, path, body=None, role=None, want=200):
        if role and role not in self.tokens:
            self.tokens[role] = self.call(
                "/api/login", {"username": role, "password": DEMO_PASSWORD}
            )["token"]
        headers = {"Accept": "application/json"}
        if role:
            headers["Authorization"] = "Bearer " + self.tokens[role]
        binary = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            binary = json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, binary, headers)
        try:
            with urllib.request.urlopen(req, timeout=8) as r:
                status = r.status
                data = json.load(r)
        except urllib.error.HTTPError as e:
            status = e.code
            data = json.load(e)
        self.assertEqual(status, want, (path, data))
        return data

    def test_01_health_and_authentication(self):
        self.assertEqual(self.call("/api/health")["status"], "ok")
        self.assertGreaterEqual(len(self.call("/api/demo-users")["users"]), 12)
        self.call("/api/me", want=401)
        self.call("/api/login", {"username": "bad", "password": "bad"}, want=401)
        self.assertEqual(self.call("/api/me", role="engineer")["role"], "engineer")
        self.call("/api/authority/revoke", {"grant_id": 1}, role="engineer", want=403)

    def test_02_all_role_views(self):
        for role in [r["username"] for r in self.call("/api/demo-users")["users"]]:
            with self.subTest(role=role):
                self.assertIn("metrics", self.call("/api/dashboard", role=role))
                for domain in ("knowledge", "assignments", "inspections", "authority", "reporting"):
                    self.assertIn("sections", self.call("/api/" + domain, role=role))
                data = self.call("/api/search?q=Structural", role=role)
                self.assertIn("resources", data)

    def test_03_visibility(self):
        self.assertFalse(self.call("/api/search?q=Confidential", role="engineer")["resources"])
        self.assertTrue(self.call("/api/search?q=Confidential", role="manager")["resources"])
        self.call("/api/reporting/open", {"resource_id": 3}, role="engineer", want=403)
        self.call(
            "/api/reporting/reuse",
            {
                "resource_id": 3,
                "project_id": 2,
                "classification": "direct",
                "classification_reason": "Denied",
            },
            role="manager",
            want=403,
        )

    def test_04_governance_and_historical(self):
        self.call("/api/knowledge/publish", {"edition_id": 2}, role="steward", want=409)
        self.call(
            "/api/knowledge/review",
            {"edition_id": 2, "decision": "approve", "decision_note": "Independent check"},
            role="reviewer",
        )
        self.call("/api/knowledge/publish", {"edition_id": 2}, role="steward")
        self.call("/api/knowledge/adopt", {"project_id": 1, "edition_id": 2}, role="manager")
        self.call("/api/knowledge/publish", {"edition_id": 2}, role="steward", want=409)
        self.call("/api/knowledge/withdraw", {"contribution_id": 1}, role="partner")
        self.call(
            "/api/reporting/reuse",
            {
                "project_id": 1,
                "resource_id": 1,
                "classification": "adapted",
                "classification_reason": "Should reject",
            },
            role="engineer",
            want=409,
        )
        db = connect(self.database)
        try:
            self.assertEqual(
                db.execute(
                    'SELECT count(*) FROM procedure_edition WHERE id=1 AND status="published"'
                ).fetchone()[0],
                1,
            )
            self.assertEqual(
                db.execute("SELECT count(*) FROM signed_copy WHERE id=1").fetchone()[0], 1
            )
            with self.assertRaises(Exception):
                db.execute("UPDATE procedure_edition SET content='changed' WHERE id=1")
        finally:
            db.close()

    def test_05_reservations_and_replacement(self):
        start = (datetime.now(timezone.utc) + timedelta(days=6, hours=1)).isoformat()
        end = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
        new = {
            "project_id": 1,
            "professional_id": 12,
            "required_expertise": "Structural inspection",
            "starts_at": start,
            "ends_at": end,
        }
        aid = self.call("/api/assignments/request", new, role="manager")["data"]["id"]
        self.call("/api/assignments/hold", {"assignment_id": aid}, role="planner", want=409)
        self.call(
            "/api/assignments/request",
            {**new, "professional_id": 13, "required_expertise": "Electrical inspection"},
            role="manager",
            want=409,
        )
        replacement = self.call(
            "/api/assignments/replace",
            {
                **new,
                "assignment_id": 1,
                "professional_id": 13,
                "reassessment": "Travel and access re-evaluated by manager",
            },
            role="planner",
        )["data"]["id"]
        self.call("/api/assignments/hold", {"assignment_id": replacement}, role="planner")
        self.call(
            "/api/assignments/confirm", {"assignment_id": replacement}, role="planner", want=409
        )
        self.call(
            "/api/assignments/accept",
            {"assignment_id": replacement, "decision": "approved"},
            role="client",
        )
        self.call("/api/assignments/confirm", {"assignment_id": replacement}, role="planner")
        db = connect(self.database)
        try:
            self.assertEqual(
                db.execute("SELECT status FROM specialist_assignment WHERE id=1").fetchone()[0],
                "replaced",
            )
        finally:
            db.close()

    def test_06_inspection_idempotency_reconciliation(self):
        captured = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
        payload = {
            "request_id": "test-submit-one",
            "record_id": 2,
            "edition_id": 3,
            "parent_revision_id": 2,
            "findings": "Inspected connections; typed fictional client attestation",
            "captured_at": captured,
            "signer_name": "Fictional client",
        }
        first = self.call("/api/inspections/sync", payload, role="engineer")["data"]
        self.assertEqual(first["status"], "accepted")
        dup = self.call("/api/inspections/sync", payload, role="engineer")["data"]
        self.assertTrue(dup["duplicate"])
        self.assertEqual(dup["receipt_ref"], first["receipt_ref"])
        self.call(
            "/api/inspections/sync", {**payload, "findings": "different"}, role="engineer", want=409
        )
        second = self.call(
            "/api/inspections/sync",
            {**payload, "request_id": "test-submit-two", "findings": "Concurrent offline finding"},
            role="engineer",
        )["data"]
        self.assertEqual(second["status"], "review_required")
        self.call(
            "/api/inspections/reconcile",
            {
                "record_id": 2,
                "revision_a_id": first["revision_id"],
                "revision_b_id": second["revision_id"],
                "findings": "Merged original findings",
            },
            role="manager",
        )
        db = connect(self.database)
        try:
            self.assertEqual(
                db.execute(
                    "SELECT findings FROM inspection_revision WHERE id=?", (first["revision_id"],)
                ).fetchone()[0],
                payload["findings"],
            )
            with self.assertRaises(Exception):
                db.execute('UPDATE signed_copy SET signer_name="changed" WHERE id=1')
        finally:
            db.close()

    def test_07_reporting_disclosure(self):
        start = (datetime.now(timezone.utc) - timedelta(days=29)).date().isoformat()
        end = (datetime.now(timezone.utc) + timedelta(days=1)).date().isoformat()
        base = {
            "project_id": 1,
            "metric_name": "reuse_events",
            "period_start": start,
            "period_end": end,
            "audience": "director",
        }
        released = self.call("/api/reporting/release", base, role="director")["data"]
        self.assertEqual(released["status"], "released")
        withheld = self.call(
            "/api/reporting/release",
            {**base, "metric_name": "confirmed_assignments"},
            role="director",
        )["data"]
        self.assertEqual(withheld["status"], "withheld")
        self.assertIsNone(withheld["value"])
        overlapping = self.call(
            "/api/reporting/release",
            {
                **base,
                "period_start": (datetime.now(timezone.utc) - timedelta(days=30))
                .date()
                .isoformat(),
            },
            role="director",
        )["data"]
        self.assertEqual(overlapping["status"], "withheld")
        self.assertIsNone(overlapping["value"])

    def test_08_authority_expiry_and_offline_review(self):
        db = connect(self.database)
        try:
            grant = db.execute(
                "SELECT id FROM authority_grant WHERE professional_id=3 AND project_id=1"
            ).fetchone()[0]
        finally:
            db.close()
        self.call("/api/authority/revoke", {"grant_id": grant}, role="admin")
        self.assertFalse(self.call("/api/search?q=Structural", role="engineer")["resources"])
        payload = {
            "request_id": "after-revoke-1",
            "record_id": 1,
            "edition_id": 1,
            "parent_revision_id": 1,
            "findings": "Previously authorised offline capture",
            "captured_at": (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat(),
            "signer_name": "",
        }
        result = self.call("/api/inspections/sync", payload, role="engineer")["data"]
        self.assertEqual(result["status"], "review_required")
        self.assertIn("authority expired or invalid", result["reasons"])
        rid = result["revision_id"]
        self.call(
            "/api/inspections/reconcile",
            {
                "record_id": 1,
                "revision_a_id": 1,
                "revision_b_id": rid,
                "findings": "Held evidence attempt",
            },
            role="manager",
            want=409,
        )
        for revision_id in (1, rid):
            self.call(
                "/api/inspections/review",
                {
                    "revision_id": revision_id,
                    "review_outcome": "approved",
                    "findings": "Reviewed sources, expiry and guidance impact explicitly",
                },
                role="manager",
            )
        self.call(
            "/api/inspections/reconcile",
            {
                "record_id": 1,
                "revision_a_id": 1,
                "revision_b_id": rid,
                "findings": "Manager-reviewed consolidated evidence",
            },
            role="manager",
        )

    def test_09_scoped_authority_and_director_boundary(self):
        db = connect(self.database)
        try:
            db.execute(
                "UPDATE authority_grant SET scope='read' WHERE professional_id=11 AND project_id=1"
            )
            db.commit()
        finally:
            db.close()
        self.assertTrue(self.call("/api/assignments", role="planner")["sections"])
        self.call("/api/assignments/hold", {"assignment_id": 2}, role="planner", want=403)
        self.call(
            "/api/authority/restrict",
            {
                "project_id": 1,
                "resource_id": 3,
                "visibility": "restricted",
                "reuse_allowed": "0",
                "reason": "Invalid cross-project restriction",
            },
            role="client",
            want=409,
        )
        for domain in ("knowledge", "assignments", "inspections"):
            data = self.call("/api/" + domain, role="director")
            self.assertEqual(data["sections"], [])
        self.call("/api/inspections/signed-copy", {"signed_copy_id": 1}, role="director", want=403)


if __name__ == "__main__":
    unittest.main()
