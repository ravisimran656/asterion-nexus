"""Tests of the component contracts, the sequence diagrams and the business rules.

Run: python3 -m unittest tests.test_components -v
"""
from __future__ import annotations

import inspect
import unittest
from datetime import datetime, timedelta, timezone

from backend import contracts
from backend.auth import init_auth
from backend.common import APIError
from backend.components import Nexus
from backend.contracts import IAuthorityPolicy
from backend.knowledge import KnowledgeGovernance
from model.db import initialise

ADMIN, MANAGER, ENGINEER = ({"id": i, "role": r} for i, r in
                            ((1, "admin"), (2, "manager"), (3, "engineer")))
STEWARD, REVIEWER, PARTNER = ({"id": i, "role": r} for i, r in
                              ((4, "steward"), (5, "reviewer"), (7, "partner")))
DIRECTOR = {"id": 9, "role": "director"}


def stamp(**delta):
    return (datetime.now(timezone.utc) + timedelta(**delta)).isoformat()


class ComponentTests(unittest.TestCase):
    def setUp(self):
        self.db = initialise(":memory:")
        init_auth(self.db)
        self.nexus = Nexus(self.db)

    def tearDown(self):
        self.db.close()

    def refused(self, status, service, user, operation, body):
        with self.assertRaises(APIError) as caught:
            service.execute(user, operation, body)
        self.assertEqual(caught.exception.status, status, caught.exception.message)
        return caught.exception.message

    # ---- architecture ------------------------------------------------------
    def test_01_assembly_matches_component_diagram(self):
        found = {c["component"]: c for c in self.nexus.architecture()["components"]}
        expected = {
            "KnowledgeGovernance": ("IKnowledgeGovernance", "IGovernanceService",
                                    ["IAuthorityPolicy"]),
            "SpecialistCoordination": ("ISpecialistCoordination", "IAssignmentService",
                                       ["IAuthorityPolicy", "IKnowledgeGovernance",
                                        "IQualificationSource"]),
            "InspectionEvidence": ("IInspectionEvidence", "IInspectionService",
                                   ["IAuthorityPolicy", "IKnowledgeGovernance",
                                    "ISpecialistCoordination"]),
            "IdentityAuthority": ("IAuthorityPolicy", "IAuthorityService",
                                  ["IClientSource", "IHRSource", "IProjectSource"]),
            "ReuseReporting": ("IReuseMetrics", "IReportingService",
                               ["IAuthorityPolicy", "IInspectionEvidence",
                                "IKnowledgeGovernance", "ISpecialistCoordination"])}
        self.assertEqual(set(found), set(expected))
        for name, (business, system, uses) in expected.items():
            self.assertEqual(found[name]["business_interface"], business)
            self.assertEqual(found[name]["system_interface"], system)
            self.assertEqual(found[name]["uses"], uses)

    def test_02_fourteen_abstract_interfaces(self):
        every = (contracts.EXTERNAL_INTERFACES + contracts.BUSINESS_INTERFACES
                 + contracts.SYSTEM_INTERFACES)
        self.assertEqual(len(every), 14)
        for interface in every:
            self.assertTrue(inspect.isabstract(interface), interface.__name__)
            with self.assertRaises(TypeError):
                interface()

    def test_03_operations_resolve_to_methods(self):
        for service in self.nexus.services.values():
            for method in service.operations.values():
                self.assertTrue(callable(getattr(service, method)), method)
            self.refused(404, service, ADMIN, "no-such-operation", {})

    def test_04_component_accepts_a_substitute_policy(self):
        class DenyAll(IAuthorityPolicy):
            def checkPermission(self, *a, **k): return False
            def evaluateAuthority(self, *a, **k): return {"current": False, "historical": False}
            def authorisedProjects(self, *a, **k): return []
            def isResourceVisible(self, *a, **k): return False
            def isAudienceAuthorised(self, *a, **k): return False
        self.assertEqual(KnowledgeGovernance(self.db, DenyAll()).permittedResources(1), [])
        self.assertTrue(self.nexus.knowledge.permittedResources(1))

    # ---- Figure 14: partner contribution withdrawal ------------------------
    def test_05_unauthorised_withdrawal_changes_nothing(self):
        def snapshot():
            return [tuple(r) for r in self.db.execute("SELECT * FROM contribution")]
        before = snapshot()
        self.refused(403, self.nexus.knowledge, ENGINEER, "withdraw", {"contribution_id": 1})
        self.refused(403, self.nexus.knowledge, PARTNER, "withdraw", {"contribution_id": 2})
        self.assertEqual(snapshot(), before)

    def test_06_withdrawal_blocks_reuse_and_keeps_evidence(self):
        self.nexus.knowledge.execute(PARTNER, "withdraw", {"contribution_id": 1})
        reuse = {"project_id": 1, "resource_id": 1, "classification": "direct",
                 "classification_reason": "Test"}
        self.assertIn("withdrawal", self.refused(409, self.nexus.reporting, ENGINEER, "reuse", reuse))
        copy = self.nexus.inspections.execute(MANAGER, "signed-copy", {"signed_copy_id": 1})
        self.assertEqual(copy["data"]["guidance_edition"], 1)

    # ---- Figure 15: reconciliation -----------------------------------------
    def sync(self, key, **changes):
        body = {"request_id": key, "record_id": 2, "edition_id": 3, "parent_revision_id": 2,
                "findings": "Finding " + key, "captured_at": stamp(minutes=-5),
                "signer_name": "Fictional client"} | changes
        return self.nexus.inspections.execute(ENGINEER, "sync", body)["data"]

    def test_07_reconciliation_leaves_signed_originals_unchanged(self):
        first, second = self.sync("submission-a"), self.sync("submission-b")
        self.assertEqual(second["reasons"], ["concurrent revision"])
        ids = (first["revision_id"], second["revision_id"])

        def originals():
            return [tuple(r) for r in self.db.execute(
                "SELECT * FROM inspection_revision r JOIN signed_copy s ON s.revision_id=r.id "
                "WHERE r.id IN (?, ?)", ids)]
        before = originals()
        merged = self.nexus.inspections.execute(MANAGER, "reconcile", {
            "record_id": 2, "revision_a_id": ids[0], "revision_b_id": ids[1],
            "findings": "Consolidated"})["data"]["id"]
        self.assertEqual(originals(), before)
        parents = {r[0] for r in self.db.execute(
            "SELECT parent_revision_id FROM inspection_revision_parent WHERE revision_id=?",
            (merged,))}
        self.assertEqual(parents, set(ids))

    def test_08_stale_guidance_is_flagged_not_lost(self):
        knowledge = self.nexus.knowledge
        knowledge.execute(REVIEWER, "review",
                          {"edition_id": 2, "decision": "approve", "decision_note": "Checked"})
        knowledge.execute(STEWARD, "publish", {"edition_id": 2})
        knowledge.execute(MANAGER, "adopt", {"project_id": 1, "edition_id": 2})
        held = self.sync("stale-guidance", record_id=1, edition_id=1, parent_revision_id=1)
        self.assertEqual((held["status"], held["reasons"]), ("review_required", ["stale guidance"]))
        past = knowledge.execute(MANAGER, "history",
                                 {"project_id": 1, "effective_at": stamp(days=-1)})["data"]
        self.assertIn(1, [a["edition_id"] for a in past["adoptions"]])

    # ---- Figure 16: dashboard release --------------------------------------
    def release(self, metric="reuse_events", start=-29, end=1):
        return self.nexus.reporting.execute(DIRECTOR, "release", {
            "project_id": 1, "metric_name": metric, "audience": "director",
            "period_start": stamp(days=start)[:10], "period_end": stamp(days=end)[:10]})["data"]

    def test_09_release_sequence_and_erased_values(self):
        self.assertEqual(self.release()["value"], 4)
        withheld = self.release("confirmed_assignments")
        self.assertEqual((withheld["status"], withheld["value"]), ("withheld", None))
        self.assertEqual(self.release(start=-28)["status"], "withheld")  # overlapping period
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM metric_snapshot WHERE disclosure_status='draft'").fetchone()[0], 0)

    def test_10_drafts_are_never_projected(self):
        draft = self.nexus.reporting.calculateSnapshot(
            1, "inspection_records", datetime.now(timezone.utc) - timedelta(days=9),
            datetime.now(timezone.utc), "director", 9)
        shown = self.nexus.reporting.getReleasedMetrics(9, "director")
        self.assertNotIn(draft, [s["id"] for s in shown])

    def test_11_facts_come_from_owning_components(self):
        now = datetime.now(timezone.utc)
        period = (1, now - timedelta(days=365), now + timedelta(days=30))
        self.assertEqual(len(self.nexus.knowledge.getKnowledgeFacts(*period)), 2)
        self.assertEqual(len(self.nexus.specialists.getAllocationFacts(*period)), 1)
        self.assertEqual(len(self.nexus.inspections.getInspectionFacts(*period)), 2)

    # ---- Identity and Authority --------------------------------------------
    def test_12_access_request_has_no_effect_until_approved(self):
        authority = self.nexus.authority
        self.db.execute("UPDATE authority_grant SET scope='read' WHERE professional_id=11")
        planner = {"id": 11, "role": "planner"}
        ask = {"project_id": 1, "scope": "manage", "expires_at": stamp(days=2)}
        request = authority.execute(planner, "request-access", ask)["data"]["id"]
        self.assertFalse(authority.checkPermission(11, 1, "manage"))
        self.refused(409, authority, planner, "request-access", ask)
        self.refused(403, authority, planner, "decide-access",
                     {"grant_id": request, "decision": "approve"})
        authority.execute(ADMIN, "decide-access", {"grant_id": request, "decision": "approve"})
        self.assertTrue(authority.checkPermission(11, 1, "manage"))
        self.assertFalse(authority.checkPermission(11, 1, "publish"))

    def test_13_access_request_limits(self):
        authority = self.nexus.authority
        body = {"project_id": 2, "scope": "read", "expires_at": stamp(days=2)}
        self.refused(403, authority, ENGINEER, "request-access", body)  # not a member
        self.refused(403, authority, {"id": 14, "role": "engineer"}, "request-access",
                     body | {"project_id": 1})                          # identity conflict
        self.db.execute("UPDATE authority_grant SET scope='read' WHERE professional_id=3")
        self.refused(400, authority, ENGINEER, "request-access",
                     {"project_id": 1, "scope": "sync", "expires_at": stamp(days=31)})

    def test_14_revocation_ends_later_offline_captures(self):
        grant = self.db.execute(
            "SELECT id FROM authority_grant WHERE professional_id=3").fetchone()[0]
        self.nexus.authority.execute(ADMIN, "revoke", {"grant_id": grant})
        earlier = datetime.now(timezone.utc) - timedelta(hours=1)
        later = datetime.now(timezone.utc) + timedelta(hours=1)
        evaluate = self.nexus.authority.evaluateAuthority
        self.assertEqual(evaluate(3, 1, earlier, "sync"), {"current": False, "historical": True})
        self.assertEqual(evaluate(3, 1, later, "sync"), {"current": False, "historical": False})

    # ---- Knowledge Governance ----------------------------------------------
    def test_15_only_a_steward_resolution_unblocks_conflicting_reviews(self):
        knowledge = self.nexus.knowledge
        knowledge.execute(REVIEWER, "review",
                          {"edition_id": 2, "decision": "reject", "decision_note": "Incomplete"})
        # A normal review cannot imitate a resolution by copying its prefix.
        knowledge.execute(STEWARD, "review", {"edition_id": 2, "decision": "approve",
                                              "decision_note": "Conflict resolution: forged"})
        self.refused(409, knowledge, STEWARD, "publish", {"edition_id": 2})
        knowledge.execute(STEWARD, "resolve-reviews",
                          {"edition_id": 2, "decision": "approve", "decision_note": "Assessed"})
        knowledge.execute(STEWARD, "publish", {"edition_id": 2})

    def test_16_exception_is_time_limited(self):
        body = {"project_id": 1, "edition_id": 1, "justification": "Urgent deviation"}
        self.refused(400, self.nexus.knowledge, MANAGER, "exception",
                     body | {"valid_until": stamp(days=31)})
        self.nexus.knowledge.execute(MANAGER, "exception", body | {"valid_until": stamp(days=5)})


if __name__ == "__main__":
    unittest.main(verbosity=2)
