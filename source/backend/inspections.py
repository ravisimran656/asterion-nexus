"""Inspection Evidence component.

Provides IInspectionEvidence and IInspectionService. Requires IAuthorityPolicy,
IKnowledgeGovernance (guidance in effect) and ISpecialistCoordination
(confirmed assignments). Rules IE01-IE06: immutable signatures, guidance
traceability, duplicate detection, authority revalidation, non-destructive
reconciliation and restricted access.
"""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone

from .common import (APIError, action, check, fetch, field, fingerprint, ident, insert, iso, now,
                     one, optional, options, required, response, roles, rows, section)
from .contracts import (IAuthorityPolicy, IInspectionEvidence, IInspectionService,
                        IKnowledgeGovernance, ISpecialistCoordination)

ELIGIBLE = ("accepted", "review_required", "reconciled", "pending")


class InspectionEvidence(IInspectionEvidence, IInspectionService):
    operations = {
        "create": "createRecord", "sync": "syncInspection", "reconcile": "consolidateFindings",
        "review": "reviewSubmission", "signed-copy": "viewSignedCopy",
    }

    def __init__(self, db, authority: IAuthorityPolicy, knowledge: IKnowledgeGovernance,
                 specialists: ISpecialistCoordination):
        self.db = db
        self.authority = authority
        self.knowledge = knowledge
        self.specialists = specialists

    # ---- IInspectionEvidence -----------------------------------------------
    def reconcile(self, recordId, revisionIds, findings, professionalId):
        """IE05: write a new revision with every source as parent; change no source."""
        projectId = fetch(self.db, "inspection_record", recordId)["project_id"]
        sources = [fetch(self.db, "inspection_revision", r) for r in revisionIds]
        check(len(set(revisionIds)) >= 2 and all(s["record_id"] == recordId for s in sources),
              "Select two distinct revisions of the same record", 409)
        for source in sources:
            self._require_eligible(projectId, source)
        editionIds = [s["edition_id"] for s in sources]
        moment = datetime.now(timezone.utc)
        current = [e for e in editionIds if self.knowledge.isGuidanceInEffect(projectId, e, moment)]
        # When every source used old guidance, record the adopted successor as primary.
        current = current or self.knowledge.currentSuccessors(projectId, editionIds, moment)
        check(current, "No current guidance edition is available; adopt revised guidance first", 409)
        revisionId, digest = self._new_revision(
            recordId, professionalId, current[0], revisionIds[0], findings, now(), "reconciled")
        for source in sources:
            self.db.execute("INSERT OR IGNORE INTO inspection_revision_parent VALUES (?, ?)",
                            (revisionId, source["id"]))
            self.db.execute("INSERT OR IGNORE INTO inspection_revision_edition VALUES (?, ?)",
                            (revisionId, source["edition_id"]))
        self.db.execute("UPDATE inspection_record SET status='reconciled' WHERE id=?", (recordId,))
        return revisionId, digest

    def inspectionSummaries(self, projectIds):
        return [r for r in rows(
            self.db,
            "SELECT i.id, i.project_id, p.title AS project, i.assignment_id, i.reference, i.status "
            "FROM inspection_record i JOIN project p ON p.id=i.project_id ORDER BY i.id DESC")
            if r["project_id"] in projectIds]

    def getInspectionFacts(self, projectId, start, end):
        """Records with at least one revision stored in [start, end)."""
        return [r["id"] for r in rows(
            self.db,
            "SELECT DISTINCT i.id FROM inspection_record i "
            "JOIN inspection_revision r ON r.record_id=i.id WHERE i.project_id=? "
            "AND julianday(r.recorded_at)>=julianday(?) AND julianday(r.recorded_at)<julianday(?)",
            (projectId, start.isoformat(), end.isoformat()))]

    # ---- evidence helpers --------------------------------------------------
    def _last_review(self, revisionId):
        found = one(
            self.db,
            "SELECT d.decision_type FROM project_decision d "
            "JOIN inspection_revision_decision l ON l.decision_id=d.id "
            "WHERE l.revision_id=? AND d.decision_type LIKE 'inspection_review_%' "
            "ORDER BY d.id DESC LIMIT 1", (revisionId,))
        return found["decision_type"].removeprefix("inspection_review_") if found else None

    def _authority_was_invalid(self, revisionId):
        return one(self.db, "SELECT id FROM submission WHERE revision_id=? "
                            "AND authority_outcome='invalid'", (revisionId,)) is not None

    def _require_eligible(self, projectId, revision):
        """Figure 15: unresolved inputs need a manager's review before merging."""
        check(revision["review_status"] in ELIGIBLE,
              "Both revisions must be eligible for reconciliation", 409)
        review = self._last_review(revision["id"])
        edition = revision["edition_id"]
        in_effect = self.knowledge.isGuidanceInEffect
        stale = (not in_effect(projectId, edition, iso(revision["captured_at"]))
                 or not in_effect(projectId, edition, datetime.now(timezone.utc)))
        if stale or revision["review_status"] == "pending" or self._authority_was_invalid(
                revision["id"]):
            check(review == "approved",
                  "Authority, stale guidance or pending evidence requires an approved "
                  "managerial review before reconciliation", 409)
        if review and review != "approved":
            raise APIError(409, "Managerial review keeps this source held")

    def _is_visible(self, user, revision):
        """IE06: evidence held for review is hidden from other participants."""
        if user["role"] in ("admin", "manager", "auditor"):
            return True
        if revision["professional_id"] == user["id"]:
            return True
        approved = self._last_review(revision["id"]) == "approved"
        if self._authority_was_invalid(revision["id"]) and not approved:
            return False
        if user["role"] == "client":
            signed = one(self.db, "SELECT id FROM signed_copy WHERE revision_id=?",
                         (revision["id"],))
            return bool(signed) and (revision["review_status"] == "accepted" or approved)
        return True

    def _new_revision(self, recordId, professionalId, editionId, parentId, findings, captured,
                      status):
        number = one(
            self.db,
            "SELECT COALESCE(MAX(CAST(revision AS INTEGER)), 0)+1 AS n FROM inspection_revision "
            "WHERE record_id=?", (recordId,))["n"]
        digest = fingerprint({
            "record_id": recordId, "professional_id": professionalId, "edition_id": editionId,
            "parent": parentId, "findings": findings, "captured_at": captured,
            "revision": number})
        revisionId = insert(self.db, "inspection_revision", {
            "record_id": recordId, "professional_id": professionalId, "edition_id": editionId,
            "parent_revision_id": parentId, "revision": str(number), "recorded_at": now(),
            "captured_at": captured, "findings": findings, "content_digest": digest,
            "review_status": status})
        return revisionId, digest

    # ---- IInspectionService ------------------------------------------------
    def createRecord(self, user, body):
        roles(user, "engineer", "manager")
        projectId = ident(body, "project_id")
        self.authority.requirePermission(user, projectId, "sync")
        reference = required(body, "reference", 100)
        assignmentId = ident(body, "assignment_id") if body.get("assignment_id") else None
        if assignmentId:
            confirmed = {a["id"] for a in self.specialists.confirmedAssignments({projectId})}
            check(assignmentId in confirmed, "Assignment must be confirmed for this project", 409)
        check(not one(self.db, "SELECT id FROM inspection_record WHERE reference=?", (reference,)),
              "Inspection reference already exists", 409)
        recordId = insert(self.db, "inspection_record", {
            "project_id": projectId, "assignment_id": assignmentId, "reference": reference,
            "status": "active"})
        return response("Inspection record created", id=recordId)

    def syncInspection(self, user, body):
        """Figure 7: check the key, preserve the original, recheck, then compare."""
        roles(user, "engineer", "manager")
        key = required(body, "request_id", 100)
        check(re.fullmatch(r"[A-Za-z0-9_.:-]{8,100}", key) is not None, "Invalid submission ID")
        recordId = ident(body, "record_id")
        editionId = ident(body, "edition_id")
        parentId = ident(body, "parent_revision_id") if body.get("parent_revision_id") else None
        findings = required(body, "findings", 10000)
        captured = iso(required(body, "captured_at"), "Capture time")
        signer = optional(body, "signer_name", "", 150)
        moment = datetime.now(timezone.utc)
        check(captured <= moment, "Capture time cannot be in the future")

        # 1. Same key and content: return the receipt. Same key, new content: reject.
        payload = fingerprint({
            "record_id": recordId, "edition_id": editionId, "parent_revision_id": parentId,
            "findings": findings, "captured_at": captured.isoformat(), "signer_name": signer,
            "professional_id": user["id"]})
        existing = one(
            self.db,
            "SELECT s.*, r.professional_id FROM submission s "
            "JOIN inspection_revision r ON r.id=s.revision_id WHERE s.submission_key=?", (key,))
        if existing:
            check(existing["professional_id"] == user["id"]
                  and existing["payload_digest"] == payload,
                  "Submission ID already exists with a different payload", 409)
            return response("Duplicate retry: original receipt returned",
                            receipt_ref=existing["receipt_ref"],
                            revision_id=existing["revision_id"], status=existing["status"],
                            duplicate=True)

        # 2. Authority may have expired while offline. It must have existed at capture.
        projectId = fetch(self.db, "inspection_record", recordId)["project_id"]
        authority = self.authority.evaluateAuthority(user["id"], projectId, captured, "sync")
        check(authority["historical"],
              "No historical inspection authority at the claimed capture time", 403)
        check(self.knowledge.getEdition(editionId)["status"] in ("approved", "published"),
              "Inspection requires a published guidance edition", 409)
        check(self.knowledge.wasAdopted(projectId, editionId),
              "Guidance has never been adopted on this project", 409)
        if parentId:
            check(fetch(self.db, "inspection_revision", parentId)["record_id"] == recordId,
                  "Parent revision belongs to another inspection", 409)

        # 3. Decide between acceptance and managerial review.
        latest = one(self.db, "SELECT id FROM inspection_revision WHERE record_id=? "
                              "ORDER BY id DESC LIMIT 1", (recordId,))
        in_effect = self.knowledge.isGuidanceInEffect
        reasons = []
        if not authority["current"]:
            reasons.append("authority expired or invalid")
        if not in_effect(projectId, editionId, captured) or not in_effect(
                projectId, editionId, moment):
            reasons.append("stale guidance")
        if latest and parentId != latest["id"]:
            reasons.append("concurrent revision")
        status = "review_required" if reasons else "accepted"

        # 4. Store the revision, signed copy and receipt in the same transaction.
        revisionId, digest = self._new_revision(
            recordId, user["id"], editionId, parentId, findings, captured.isoformat(), status)
        if signer:
            self._sign(projectId, revisionId, signer, captured, digest)
        receipt = "RCPT-" + uuid.uuid4().hex[:14].upper()
        insert(self.db, "submission", {
            "revision_id": revisionId, "submission_key": key, "status": status,
            "received_at": now(), "payload_digest": payload,
            "authority_outcome": "valid" if authority["current"] else "invalid",
            "receipt_ref": receipt})
        self.db.execute("UPDATE inspection_record SET status=? WHERE id=?", (status, recordId))
        message = ("Inspection held for review: " + ", ".join(reasons) if reasons
                   else "Inspection synchronised")
        return response(message, receipt_ref=receipt, revision_id=revisionId, status=status,
                        duplicate=False, reasons=reasons)

    def _sign(self, projectId, revisionId, signer, captured, digest):
        """IE01: the copy carries the revision's digest; triggers block any change."""
        client = one(
            self.db,
            "SELECT o.id FROM project_organisation po JOIN organisation o "
            "ON o.id=po.organisation_id WHERE po.project_id=? AND o.roles LIKE '%client%' "
            "ORDER BY o.id LIMIT 1", (projectId,))
        check(client, "No client organisation is assigned to this project", 409)
        insert(self.db, "signed_copy", {
            "revision_id": revisionId, "organisation_id": client["id"],
            "signed_at": captured.isoformat(), "signer_name": signer,
            "evidence_ref": str(uuid.uuid4()), "content_digest": digest})

    def consolidateFindings(self, user, body):
        """Figure 15: evaluate the manager's authority before calling reconcile()."""
        roles(user, "manager")
        record = fetch(self.db, "inspection_record", ident(body, "record_id"))
        outcome = self.authority.evaluateAuthority(
            user["id"], record["project_id"], datetime.now(timezone.utc), "reconcile")
        check(outcome["current"], "Review required; no consolidation was made", 403)
        revisionId, digest = self.reconcile(
            record["id"], [ident(body, "revision_a_id"), ident(body, "revision_b_id")],
            required(body, "findings", 10000), user["id"])
        return response("New consolidated evidence revision created; both originals preserved",
                        id=revisionId, content_digest=digest)

    def reviewSubmission(self, user, body):
        roles(user, "manager")
        revision = fetch(self.db, "inspection_revision", ident(body, "revision_id"))
        record = fetch(self.db, "inspection_record", revision["record_id"])
        self.authority.requirePermission(user, record["project_id"], "reconcile")
        check(revision["review_status"] in ("review_required", "pending", "accepted"),
              "Revision is not eligible for managerial review", 409)
        reason = required(body, "findings", 2000)
        outcome = required(body, "review_outcome", 30)
        check(outcome in ("approved", "held"), "Invalid review outcome")
        decisionId = self.knowledge.recordDecision(
            record["project_id"], user["id"], "inspection_review_" + outcome, reason,
            edition_id=revision["edition_id"])
        self.db.execute("INSERT INTO inspection_revision_decision VALUES (?, ?)",
                        (revision["id"], decisionId))
        return response("Managerial review decision appended; original evidence unchanged",
                        id=decisionId)

    def viewSignedCopy(self, user, body):
        signed = fetch(self.db, "signed_copy", ident(body, "signed_copy_id"))
        revision = fetch(self.db, "inspection_revision", signed["revision_id"])
        record = fetch(self.db, "inspection_record", revision["record_id"])
        self.authority.requirePermission(user, record["project_id"])
        check(self._is_visible(user, revision),
              "Evidence is held for authorised managerial review", 403)
        return response("Original signed evidence retrieved", copy=signed,
                        findings=revision["findings"], guidance_edition=revision["edition_id"])

    # ---- projections for the web client ------------------------------------
    def describe(self, user):
        projects = self.authority.authorisedProjects(user["id"])
        projectIds = {p["id"] for p in projects}
        records = self.inspectionSummaries(projectIds)
        recordIds = {r["id"] for r in records}
        revisions = [r for r in rows(
            self.db,
            "SELECT r.id, r.record_id, r.revision, r.edition_id, r.parent_revision_id, "
            "p.name AS recorded_by, r.professional_id, r.captured_at, r.findings, r.review_status "
            "FROM inspection_revision r JOIN professional p ON p.id=r.professional_id "
            "ORDER BY r.id DESC") if r["record_id"] in recordIds and self._is_visible(user, r)]
        revisionIds = {r["id"] for r in revisions}
        signed = [s for s in rows(
            self.db, "SELECT id, revision_id, signer_name, signed_at, evidence_ref, "
                     "content_digest FROM signed_copy ORDER BY id DESC")
            if s["revision_id"] in revisionIds]
        submissions = [s for s in rows(
            self.db, "SELECT id, revision_id, submission_key, status, received_at, "
                     "authority_outcome, receipt_ref FROM submission ORDER BY id DESC")
            if s["revision_id"] in revisionIds]
        sections = [
            section("records", "Inspection records", records),
            section("revisions", "Immutable findings and revisions", revisions),
            section("signed", "Signed client copies", signed),
            section("submissions", "Synchronisation receipts", submissions)]
        return {"title": "Inspection evidence", "sections": sections,
                "actions": self._actions(user, projects, records, revisions, signed)}

    def _actions(self, user, projects, records, revisions, signed):
        projectIds = {p["id"] for p in projects}
        references = {r["id"]: r["reference"] for r in records}
        opt_record = options((r["id"], f"{r['reference']} - {r['project']}") for r in records)
        opt_revision = options(
            (r["id"], f"{references[r['record_id']]} - revision {r['revision']} "
                      f"({r['review_status'].replace('_', ' ')})") for r in revisions)
        result = []
        if user["role"] in ("engineer", "manager", "admin"):
            assignments = options((a["id"], f"#{a['id']} - {a['required_expertise']}")
                                  for a in self.specialists.confirmedAssignments(projectIds))
            editions = options(
                (e["id"], f"{e['title']} - edition {e['edition']} "
                          f"({'in effect' if e['in_effect'] else 'superseded'})")
                for e in self.knowledge.adoptedEditions(projectIds))
            result += [
                action("sync", "Record and synchronise inspection",
                       "Capture findings, the guidance edition and a typed client signature. "
                       "Retrying with the same submission ID is safe.",
                       field("request_id", "Submission ID", "hidden", False),
                       field("record_id", "Inspection record", "select", options=opt_record),
                       field("edition_id", "Guidance edition", "select", options=editions),
                       field("parent_revision_id", "Based on revision (optional)", "select", False,
                             options=opt_revision),
                       field("findings", "Inspection findings", "textarea"),
                       field("captured_at", "Captured at", "datetime-local"),
                       field("signer_name", "Client signatory (typed, optional)", "text", False)),
                action("create", "Create inspection record",
                       "Create a persistent inspection reference for a project.",
                       field("project_id", "Project", "select",
                             options=options((p["id"], p["title"]) for p in projects)),
                       field("assignment_id", "Confirmed assignment (optional)", "select", False,
                             options=assignments),
                       field("reference", "Inspection reference"))]
        if user["role"] in ("manager", "admin"):
            result += [
                action("reconcile", "Consolidate concurrent revisions",
                       "Preserve both originals and create a new consolidated revision.",
                       field("record_id", "Inspection record", "select", options=opt_record),
                       field("revision_a_id", "First revision", "select", options=opt_revision),
                       field("revision_b_id", "Second revision", "select", options=opt_revision),
                       field("findings", "Consolidated findings", "textarea")),
                action("review", "Assess flagged submission",
                       "Record a managerial review; the evidence itself is not changed.",
                       field("revision_id", "Revision", "select", options=opt_revision),
                       field("review_outcome", "Review outcome", "select", options=options(
                           [("approved", "Accept for reconciliation"), ("held", "Keep held")])),
                       field("findings", "Review rationale", "textarea"))]
        result.append(action(
            "signed-copy", "View signed client copy",
            "Retrieve the original immutable evidence and its content digest.",
            field("signed_copy_id", "Signed copy", "select", options=options(
                (s["id"], f"Copy {s['id']} - {s['signer_name']}") for s in signed))))
        return result
