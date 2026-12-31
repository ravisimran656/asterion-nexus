"""Specialist Coordination component.

Provides ISpecialistCoordination and IAssignmentService. Requires IAuthorityPolicy,
IQualificationSource and IKnowledgeGovernance (to append replacement decisions).
Rules SC01-SC06: non-overlapping reservations, valid intervals, continuous
certification, renewed acceptance, atomic bookings and access reassessment.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .common import (action, check, fetch, field, ident, insert, iso, now, one, options, required,
                     response, roles, rows, section)
from .contracts import (IAssignmentService, IAuthorityPolicy, IKnowledgeGovernance,
                        IQualificationSource, ISpecialistCoordination)

HOLD_PERIOD = timedelta(minutes=30)


class SpecialistCoordination(ISpecialistCoordination, IAssignmentService):
    operations = {
        "request": "requestAssignment", "hold": "reserveSlot", "accept": "recordAcceptance",
        "confirm": "confirmAssignment", "replace": "replaceProfessional",
    }

    def __init__(self, db, authority: IAuthorityPolicy, registry: IQualificationSource,
                 knowledge: IKnowledgeGovernance):
        self.db = db
        self.authority = authority
        self.registry = registry
        self.knowledge = knowledge

    # ---- ISpecialistCoordination -------------------------------------------
    def _valid_qualifications(self, professionalId, expertise, start, end):
        """SC03: certification must cover the whole interval, not just its start."""
        found = []
        wanted = expertise.lower()
        for q in self.registry.getQualifications(professionalId):
            kind = q["kind"].lower()
            if q["status"] not in ("valid", "active", "verified"):
                continue
            if wanted not in kind and kind not in wanted:
                continue
            whole_day = timedelta(days=1) if len(q["expires_on"]) == 10 else timedelta(0)
            if iso(q["valid_from"]) <= start and iso(q["expires_on"]) + whole_day >= end:
                found.append(q)
        return found

    def _require_eligible(self, assignment):
        """Repeat the access and certification checks before every state change."""
        check(assignment["professional_id"] and self.authority.checkPermission(
            assignment["professional_id"], assignment["project_id"]),
            "Specialist project access must be reassessed", 409)
        check(self._valid_qualifications(
            assignment["professional_id"], assignment["required_expertise"],
            iso(assignment["starts_at"]), iso(assignment["ends_at"])),
            "Certification no longer covers the assignment", 409)

    @staticmethod
    def _expired(reservation):
        return (reservation["status"] == "held" and reservation["hold_until"]
                and iso(reservation["hold_until"]) <= datetime.now(timezone.utc))

    def holdSlot(self, assignmentId):
        """SC01 and SC05: runs inside BEGIN IMMEDIATE, so check and insert are atomic."""
        assignment = fetch(self.db, "specialist_assignment", assignmentId)
        self._require_eligible(assignment)
        start, end = iso(assignment["starts_at"]), iso(assignment["ends_at"])
        live = rows(
            self.db,
            "SELECT * FROM reservation WHERE professional_id=? AND status IN ('held', 'confirmed')",
            (assignment["professional_id"],))
        for reservation in live:
            if self._expired(reservation):
                self.db.execute("UPDATE reservation SET status='expired' WHERE id=?",
                                (reservation["id"],))
                continue
            check(reservation["assignment_id"] != assignmentId,
                  "A live hold or booking already exists", 409)
            overlaps = start < iso(reservation["ends_at"]) and iso(reservation["starts_at"]) < end
            check(not overlaps,
                  "Booking conflict: choose another specialist or time slot", 409)
        reservationId = insert(self.db, "reservation", {
            "assignment_id": assignmentId, "professional_id": assignment["professional_id"],
            "starts_at": assignment["starts_at"], "ends_at": assignment["ends_at"],
            "status": "held",
            "hold_until": (datetime.now(timezone.utc) + HOLD_PERIOD).isoformat()})
        self.db.execute("UPDATE specialist_assignment SET status='held' WHERE id=?",
                        (assignmentId,))
        return reservationId

    def confirmedAssignments(self, projectIds):
        return [a for a in self.assignmentSummaries(projectIds) if a["status"] == "confirmed"]

    def assignmentSummaries(self, projectIds):
        return [a for a in rows(
            self.db,
            "SELECT a.id, a.project_id, p.title AS project, n.name AS specialist, "
            "a.professional_id, a.required_expertise, a.starts_at, a.ends_at, a.status, "
            "a.replaces_id FROM specialist_assignment a "
            "LEFT JOIN professional n ON n.id=a.professional_id "
            "JOIN project p ON p.id=a.project_id ORDER BY a.id DESC")
            if a["project_id"] in projectIds]

    def getAllocationFacts(self, projectId, start, end):
        """Confirmed assignments that start in [start, end)."""
        return [r["id"] for r in rows(
            self.db,
            "SELECT id FROM specialist_assignment WHERE project_id=? AND status='confirmed' "
            "AND julianday(starts_at)>=julianday(?) AND julianday(starts_at)<julianday(?)",
            (projectId, start.isoformat(), end.isoformat()))]

    # ---- IAssignmentService ------------------------------------------------
    def _assignment(self, user, body, scope):
        assignment = fetch(self.db, "specialist_assignment", ident(body, "assignment_id"))
        self.authority.requirePermission(user, assignment["project_id"], scope)
        return assignment

    def _create(self, user, body, projectId, replaced=None):
        self.authority.requirePermission(user, projectId, "manage")
        check(fetch(self.db, "project", projectId)["status"] == "active",
              "Project is not active", 409)
        start = iso(required(body, "starts_at"), "Start")
        end = iso(required(body, "ends_at"), "End")
        check(end > start, "End must follow start")
        expertise = required(body, "required_expertise", 200)
        professionalId = ident(body, "professional_id")
        person = fetch(self.db, "professional", professionalId)
        check(person["identity_status"] == "verified", "Specialist identity is not verified", 409)
        check(self.authority.checkPermission(professionalId, projectId),
              "Specialist lacks current project access", 409)
        qualifications = self._valid_qualifications(professionalId, expertise, start, end)
        check(qualifications,
              "Expertise or qualification is not valid throughout this assignment", 409)
        if replaced:
            check(professionalId != replaced["professional_id"],
                  "Replacement must be a different specialist", 409)
        assignmentId = insert(self.db, "specialist_assignment", {
            "project_id": projectId, "professional_id": professionalId,
            "replaces_id": replaced["id"] if replaced else None, "status": "pending",
            "starts_at": start.isoformat(), "ends_at": end.isoformat(),
            "required_expertise": expertise})
        for q in qualifications:
            self.db.execute("INSERT INTO assignment_qualification VALUES (?, ?)",
                            (assignmentId, q["id"]))
        return assignmentId

    def requestAssignment(self, user, body):
        roles(user, "manager", "planner")
        assignmentId = self._create(user, body, ident(body, "project_id"))
        return response("Eligible specialist assignment requested", id=assignmentId)

    def replaceProfessional(self, user, body):
        """SC04 and SC06: a replacement starts again without inherited approval."""
        roles(user, "manager", "planner")
        old = self._assignment(user, body, "manage")
        check(old["status"] == "confirmed", "Only confirmed assignments may be replaced", 409)
        reason = required(body, "reassessment", 2000)
        assignmentId = self._create(user, body, old["project_id"], replaced=old)
        self.knowledge.recordDecision(old["project_id"], user["id"], "replacement_reassessment",
                                      reason, assignment_id=assignmentId)
        return response("Replacement pending fresh client approval", id=assignmentId)

    def reserveSlot(self, user, body):
        roles(user, "manager", "planner")
        assignment = self._assignment(user, body, "manage")
        check(assignment["status"] in ("pending", "held", "accepted"),
              "Assignment cannot be held in its current state", 409)
        reservationId = self.holdSlot(assignment["id"])
        return response("Atomic specialist hold created for 30 minutes", id=reservationId)

    def recordAcceptance(self, user, body):
        roles(user, "client")
        assignment = self._assignment(user, body, "accept")
        check(assignment["status"] in ("pending", "held", "accepted"),
              "Only a pending or held assignment may be accepted", 409)
        decision = required(body, "decision", 30)
        check(decision in ("approved", "rejected"), "Invalid acceptance")
        person = fetch(self.db, "professional", user["id"])
        acceptanceId = insert(self.db, "client_acceptance", {
            "assignment_id": assignment["id"], "organisation_id": person["organisation_id"],
            "decision": decision, "decided_at": now(), "accepted_by": user["id"],
            "professional_id": assignment["professional_id"]})
        self.db.execute("UPDATE specialist_assignment SET status=? WHERE id=?",
                        ("accepted" if decision == "approved" else "rejected", assignment["id"]))
        if decision == "rejected":
            self.db.execute("UPDATE reservation SET status='released' "
                            "WHERE assignment_id=? AND status='held'", (assignment["id"],))
        return response("Client decision recorded", id=acceptanceId)

    def confirmAssignment(self, user, body):
        """Needs a live hold, a client approval for this person and eligibility."""
        roles(user, "manager", "planner")
        assignment = self._assignment(user, body, "manage")
        check(assignment["status"] in ("accepted", "held"),
              "Assignment is not ready for confirmation", 409)
        acceptance = one(
            self.db,
            "SELECT decision FROM client_acceptance WHERE assignment_id=? AND professional_id=? "
            "ORDER BY id DESC LIMIT 1", (assignment["id"], assignment["professional_id"]))
        check(acceptance and acceptance["decision"] == "approved",
              "Fresh client acceptance is required for this assignment", 409)
        hold = one(self.db, "SELECT * FROM reservation WHERE assignment_id=? AND status='held' "
                            "ORDER BY id DESC LIMIT 1", (assignment["id"],))
        check(hold and not self._expired(hold), "An active reservation hold is required", 409)
        self._require_eligible(assignment)
        if assignment["replaces_id"]:
            self.db.execute("UPDATE specialist_assignment SET status='replaced' WHERE id=?",
                            (assignment["replaces_id"],))
            self.db.execute("UPDATE reservation SET status='released' WHERE assignment_id=? "
                            "AND status IN ('held', 'confirmed')", (assignment["replaces_id"],))
        self.db.execute("UPDATE reservation SET status='confirmed' WHERE id=?", (hold["id"],))
        self.db.execute("UPDATE specialist_assignment SET status='confirmed' WHERE id=?",
                        (assignment["id"],))
        return response("Assignment confirmed atomically with current acceptance and certification",
                        id=assignment["id"])

    # ---- projections for the web client ------------------------------------
    def describe(self, user):
        projects = self.authority.authorisedProjects(user["id"])
        assignments = self.assignmentSummaries({p["id"] for p in projects})
        ids = {a["id"] for a in assignments}
        columns = ("id", "specialist", "professional_id", "kind", "valid_from", "expires_on",
                   "status")
        qualifications = [{k: q[k] for k in columns} for q in self.registry.getQualifications()]
        reservations = [r for r in rows(
            self.db, "SELECT id, assignment_id, professional_id, starts_at, ends_at, status, "
                     "hold_until FROM reservation ORDER BY id DESC") if r["assignment_id"] in ids]
        acceptances = [r for r in rows(
            self.db, "SELECT id, assignment_id, professional_id, organisation_id, decision, "
                     "decided_at, accepted_by FROM client_acceptance ORDER BY id DESC")
            if r["assignment_id"] in ids]
        sections = [
            section("assignments", "Specialist assignments", assignments),
            section("reservations", "Reservation schedule", reservations),
            section("qualifications", "Certification registry", qualifications),
            section("acceptances", "Client acceptance history", acceptances)]
        return {"title": "Specialist coordination", "sections": sections,
                "actions": self._actions(user, projects, assignments, qualifications)}

    def _actions(self, user, projects, assignments, qualifications):
        def assignment_field(label, *statuses):
            return field("assignment_id", label, "select", options=options(
                (a["id"], f"#{a['id']} - {a['specialist'] or 'Unallocated'} - {a['status']}")
                for a in assignments if a["status"] in statuses))

        people = {q["professional_id"]: q["specialist"] for q in qualifications}
        kinds = sorted({q["kind"] for q in qualifications})
        planned = [
            field("professional_id", "Specialist", "select", options=options(people.items())),
            field("required_expertise", "Required expertise", "select",
                  options=options((k, k) for k in kinds)),
            field("starts_at", "Start", "datetime-local"),
            field("ends_at", "End", "datetime-local")]
        result = []
        if user["role"] in ("manager", "planner", "admin"):
            result += [
                action("request", "Request assignment",
                       "Validate expertise and certification for the full planned interval.",
                       field("project_id", "Project", "select",
                             options=options((p["id"], p["title"]) for p in projects)), *planned),
                action("hold", "Reserve specialist slot",
                       "Create a time-limited reservation; overlaps are rejected.",
                       assignment_field("Assignment", "pending", "held", "accepted")),
                action("confirm", "Confirm assignment",
                       "Requires an active hold, continuous certification and client approval.",
                       assignment_field("Assignment", "accepted", "held")),
                action("replace", "Arrange specialist replacement",
                       "Reassess eligibility and access; the client must approve again.",
                       assignment_field("Assignment to replace", "confirmed"), *planned,
                       field("reassessment", "Travel and access reassessment", "textarea"))]
        if user["role"] in ("client", "admin"):
            result.append(action(
                "accept", "Client acceptance",
                "Record a decision for this exact assignment and specialist.",
                assignment_field("Assignment", "pending", "held", "accepted"),
                field("decision", "Decision", "select",
                      options=options([("approved", "Approve"), ("rejected", "Reject")]))))
        return result
