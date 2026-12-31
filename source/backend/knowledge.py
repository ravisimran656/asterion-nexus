"""Knowledge Governance component.

Provides IKnowledgeGovernance and IGovernanceService; requires IAuthorityPolicy.
Rules KG01-KG06: immutable editions, verified ownership, independent approval,
explicit adoption, historical retention and time-limited exceptions.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .common import (action, active, check, fetch, field, fingerprint, ident, insert, iso, now,
                     one, options, required, response, roles, rows, section)
from .contracts import IAuthorityPolicy, IGovernanceService, IKnowledgeGovernance

PUBLISHED = ("approved", "published")
RESOLUTION = "Conflict resolution: "
MAX_EXCEPTION = timedelta(days=30)


class KnowledgeGovernance(IKnowledgeGovernance, IGovernanceService):
    operations = {
        "contribute": "submitContribution", "ownership": "verifyOwnership",
        "withdraw": "requestWithdrawal", "correct": "submitCorrection",
        "review": "reviewEdition", "resolve-reviews": "resolveReviews",
        "publish": "approveAndPublish", "variant": "proposeVariant",
        "approve-variant": "approveVariant", "adopt": "adoptGuidance",
        "impact": "assessImpact", "exception": "recordException", "history": "reconstructGuidance",
    }

    def __init__(self, db, authority: IAuthorityPolicy):
        self.db = db
        self.authority = authority

    # ---- IKnowledgeGovernance --------------------------------------------
    def publishEdition(self, editionId, stewardId):
        """KG02 and KG03: publish only independently approved, verified content."""
        edition = self.getEdition(editionId)
        check(edition["status"] == "draft", "Only a draft may be published", 409)
        check(edition["author_id"] != stewardId, "An author cannot publish their own edition", 409)
        reviews = rows(self.db, "SELECT * FROM review_decision WHERE edition_id=? ORDER BY id DESC",
                       (editionId,))
        check(any(r["decision"] == "approve" and r["professional_id"] != edition["author_id"]
                  for r in reviews), "An independent approving review is required", 409)
        latest = {}
        for review in reviews:
            latest.setdefault(review["professional_id"], review["decision"])
        if "reject" in latest.values():
            check(reviews[0]["decision"] == "approve"
                  and reviews[0]["decision_note"].startswith(RESOLUTION),
                  "Conflicting or rejected reviews require resolution", 409)
        unverified = one(
            self.db,
            "SELECT COUNT(*) AS n FROM contribution c JOIN content_section s ON s.id=c.section_id "
            "WHERE s.edition_id=? AND c.status!='withdrawn' AND c.ownership_status!='verified'",
            (editionId,))["n"]
        check(not unverified, "Contributions must have verified ownership before publication", 409)
        self.db.execute(
            "UPDATE procedure_edition SET status='published', published_at=? WHERE id=?",
            (now(), editionId))

    def withdrawContribution(self, contributionId):
        """KG05: restrict future use; the row and all dependent evidence remain."""
        self.db.execute("UPDATE contribution SET status='withdrawn', withdrawn_at=? WHERE id=?",
                        (now(), contributionId))

    def permittedResources(self, professionalId, forReuse=False):
        result = []
        for item in rows(self.db, "SELECT * FROM knowledge_resource ORDER BY id"):
            private = item["visibility"].lower() in ("private", "restricted", "confidential")
            if private and not item["project_id"] and item["owner_id"] != professionalId:
                continue
            if self.authority.isResourceVisible(professionalId, item, forReuse):
                result.append(item)
        return result

    def reusableResource(self, professionalId, resourceId):
        """RR01: visible, active, not restricted and not affected by a withdrawal."""
        item = self._resource(professionalId, resourceId, forReuse=True)
        withdrawn = one(
            self.db,
            "SELECT c.id FROM contribution c JOIN content_section s ON s.id=c.section_id "
            "JOIN procedure_edition e ON e.id=s.edition_id "
            "WHERE e.resource_id=? AND c.status='withdrawn' LIMIT 1", (resourceId,))
        check(not withdrawn,
              "A withdrawal limits future reuse of this resource until remediated", 409)
        check(item["lifecycle_status"] == "active", "Resource is inactive", 409)
        return item

    def getEdition(self, editionId):
        return fetch(self.db, "procedure_edition", editionId)

    def latestPublishedEdition(self, resourceId):
        return one(
            self.db,
            "SELECT id, edition, content, content_digest FROM procedure_edition "
            "WHERE resource_id=? AND status IN ('approved', 'published') "
            "ORDER BY id DESC LIMIT 1", (resourceId,))

    def wasAdopted(self, projectId, editionId):
        return one(self.db, "SELECT id FROM guidance_adoption WHERE project_id=? AND edition_id=?",
                   (projectId, editionId)) is not None

    def isGuidanceInEffect(self, projectId, editionId, at):
        if self.getEdition(editionId)["status"] not in PUBLISHED:
            return False
        adoptions = rows(
            self.db, "SELECT * FROM guidance_adoption WHERE project_id=? AND edition_id=?",
            (projectId, editionId))
        return any(active(a["effective_from"], a["effective_until"], at) for a in adoptions)

    def currentSuccessors(self, projectId, editionIds, at):
        """Editions now in effect for the same resources as the given editions."""
        resources = {self.getEdition(e)["resource_id"] for e in editionIds}
        adoptions = rows(
            self.db,
            "SELECT a.*, e.resource_id FROM guidance_adoption a "
            "JOIN procedure_edition e ON e.id=a.edition_id WHERE a.project_id=? ORDER BY a.id DESC",
            (projectId,))
        return [a["edition_id"] for a in adoptions if a["resource_id"] in resources
                and active(a["effective_from"], a["effective_until"], at)]

    def adoptedEditions(self, projectIds):
        found = rows(
            self.db,
            "SELECT e.id, e.edition, r.title, a.project_id, "
            "MAX(a.status='active') AS in_effect FROM procedure_edition e "
            "JOIN knowledge_resource r ON r.id=e.resource_id "
            "JOIN guidance_adoption a ON a.edition_id=e.id "
            "WHERE e.status IN ('approved', 'published') GROUP BY e.id, a.project_id")
        return [e for e in found if e["project_id"] in projectIds]

    def recordDecision(self, projectId, professionalId, kind, reason, **links):
        """Append a ProjectDecision for this or another component."""
        return insert(self.db, "project_decision", {
            "project_id": projectId, "professional_id": professionalId, "decision_type": kind,
            "justification": reason, "recorded_at": now(), "status": "active", **links})

    def getKnowledgeFacts(self, projectId, start, end):
        """Contributions submitted to the project's resources in [start, end)."""
        return [r["id"] for r in rows(
            self.db,
            "SELECT c.id FROM contribution c JOIN content_section s ON s.id=c.section_id "
            "JOIN procedure_edition e ON e.id=s.edition_id "
            "JOIN knowledge_resource k ON k.id=e.resource_id WHERE k.project_id=? "
            "AND julianday(c.submitted_at)>=julianday(?) AND julianday(c.submitted_at)<julianday(?)",
            (projectId, start.isoformat(), end.isoformat()))]

    # ---- access helpers ----------------------------------------------------
    def _resource(self, professionalId, resourceId, forReuse=False):
        item = fetch(self.db, "knowledge_resource", resourceId)
        permitted = {r["id"] for r in self.permittedResources(professionalId, forReuse)}
        check(resourceId in permitted, "Resource is not available to this identity", 403)
        return item

    def _scoped_resource(self, user, resourceId, scope, forReuse=False):
        item = self._resource(user["id"], resourceId, forReuse)
        if item["project_id"]:
            self.authority.requirePermission(user, item["project_id"], scope)
        return item

    def _scoped_edition(self, user, editionId, scope, forReuse=False):
        edition = self.getEdition(editionId)
        self._scoped_resource(user, edition["resource_id"], scope, forReuse)
        return edition

    def _scoped_section(self, user, sectionId, scope):
        found = fetch(self.db, "content_section", sectionId)
        self._scoped_edition(user, found["edition_id"], scope)
        return found

    # ---- IGovernanceService ------------------------------------------------
    def openResource(self, user, resourceId):
        """Return the latest published edition of a resource the user may see."""
        item = self._resource(user["id"], resourceId)
        edition = self.latestPublishedEdition(resourceId)
        check(edition, "No published edition available", 404)
        return item, edition

    def submitContribution(self, user, body):
        roles(user, "manager", "engineer", "steward", "partner", "lead")
        target = self._scoped_section(user, ident(body, "section_id"), "contribute")
        kind = required(body, "kind", 30)
        check(kind in ("original", "adapted"), "Invalid classification")
        person = fetch(self.db, "professional", user["id"])
        newId = insert(self.db, "contribution", {
            "section_id": target["id"], "organisation_id": person["organisation_id"],
            "professional_id": user["id"], "kind": kind, "submitted_at": now(),
            "status": "submitted", "ownership_status": "pending",
            "content": required(body, "content")})
        return response("Contribution submitted for ownership verification", id=newId)

    def verifyOwnership(self, user, body):
        roles(user, "steward")
        item = fetch(self.db, "contribution", ident(body, "contribution_id"))
        self._scoped_section(user, item["section_id"], "ownership")
        check(item["status"] != "withdrawn", "Withdrawn historical evidence cannot be modified", 409)
        outcome = required(body, "ownership_status", 30)
        kind = required(body, "kind", 30)
        check(outcome in ("verified", "disputed") and kind in ("original", "adapted"),
              "Invalid classification")
        check(item["professional_id"] != user["id"],
              "A contribution requires independent ownership verification", 409)
        self.db.execute(
            "UPDATE contribution SET ownership_status=?, kind=?, status=? WHERE id=?",
            (outcome, kind, "active" if outcome == "verified" else "contested", item["id"]))
        return response("Ownership and classification recorded", id=item["id"])

    def requestWithdrawal(self, user, body):
        """Figure 14: check authority first; a refused request changes nothing."""
        roles(user, "partner")
        item = fetch(self.db, "contribution", ident(body, "contribution_id"))
        self._scoped_section(user, item["section_id"], "withdraw")
        check(item["professional_id"] == user["id"] or user["role"] == "admin",
              "Only the submitting partner may withdraw this contribution", 403)
        check(item["status"] != "withdrawn", "Contribution already withdrawn", 409)
        self.withdrawContribution(item["id"])
        return response("Contribution withdrawn; historical evidence preserved", id=item["id"])

    def submitCorrection(self, user, body):
        """KG01: a correction is a new draft edition, never an edit."""
        roles(user, "partner", "engineer", "steward", "lead", "manager")
        resourceId = ident(body, "resource_id")
        self._scoped_resource(user, resourceId, "correct")
        content = required(body, "content", 12000)
        number = one(self.db,
                     "SELECT COUNT(*)+1 AS n FROM procedure_edition WHERE resource_id=?",
                     (resourceId,))["n"]
        digest = fingerprint(content)
        editionId = insert(self.db, "procedure_edition", {
            "resource_id": resourceId, "edition": str(number), "status": "draft",
            "content": content, "content_digest": digest, "author_id": user["id"]})
        insert(self.db, "content_section", {
            "edition_id": editionId, "heading": "Revised instructions", "content": content,
            "content_digest": digest})
        return response("New draft created; published procedures unchanged", id=editionId)

    def _review(self, user, body, scope, prefix=""):
        edition = self._scoped_edition(user, ident(body, "edition_id"), scope)
        check(edition["status"] == "draft", "Only a draft may be reviewed", 409)
        check(edition["author_id"] != user["id"], "An author cannot approve their own edition", 409)
        decision = required(body, "decision", 30)
        check(decision in ("approve", "reject"), "Invalid review decision")
        note = required(body, "decision_note", 2000)
        if prefix:
            recorded = rows(self.db, "SELECT decision FROM review_decision WHERE edition_id=?",
                            (edition["id"],))
            check({r["decision"] for r in recorded} == {"approve", "reject"},
                  "No conflicting reviews to resolve", 409)
        elif note.startswith(RESOLUTION):
            note = note[len(RESOLUTION):]  # only resolveReviews may record a resolution
        reviewId = insert(self.db, "review_decision", {
            "edition_id": edition["id"], "professional_id": user["id"], "decision": decision,
            "decided_at": now(), "decision_note": prefix + note})
        return response("Review decision recorded", id=reviewId)

    def reviewEdition(self, user, body):
        roles(user, "reviewer", "steward")
        return self._review(user, body, "review")

    def resolveReviews(self, user, body):
        roles(user, "steward")
        return self._review(user, body, "review", RESOLUTION)

    def approveAndPublish(self, user, body):
        roles(user, "steward")
        edition = self._scoped_edition(user, ident(body, "edition_id"), "publish")
        self.publishEdition(edition["id"], user["id"])
        return response("Edition independently approved and published", id=edition["id"])

    def proposeVariant(self, user, body):
        roles(user, "lead", "partner", "engineer", "steward", "manager")
        resourceId = ident(body, "resource_id")
        self._scoped_resource(user, resourceId, "variant")
        variantId = insert(self.db, "regional_variant", {
            "resource_id": resourceId, "region": required(body, "region", 100),
            "equipment": required(body, "equipment", 200),
            "applicability": required(body, "applicability", 2000), "status": "pending"})
        return response("Regional variant proposed", id=variantId)

    def approveVariant(self, user, body):
        roles(user, "lead")
        variant = fetch(self.db, "regional_variant", ident(body, "variant_id"))
        self._scoped_resource(user, variant["resource_id"], "variant")
        check(variant["status"] == "pending", "Only pending variants may be approved", 409)
        self.db.execute("UPDATE regional_variant SET status='approved', approved_by=? WHERE id=?",
                        (user["id"], variant["id"]))
        return response("Regional variant approved", id=variant["id"])

    def _project_edition(self, user, body, forReuse=False):
        roles(user, "manager")
        projectId = ident(body, "project_id")
        self.authority.requirePermission(user, projectId, "adopt")
        edition = self.getEdition(ident(body, "edition_id"))
        self._resource(user["id"], edition["resource_id"], forReuse)
        check(fetch(self.db, "project", projectId)["status"] == "active",
              "Project must be active", 409)
        return projectId, edition

    def adoptGuidance(self, user, body):
        """KG04: adoption is explicit and closes the interval of the old edition."""
        projectId, edition = self._project_edition(user, body, forReuse=True)
        check(edition["status"] in PUBLISHED, "Only approved guidance may be adopted", 409)
        already = one(
            self.db,
            "SELECT id FROM guidance_adoption WHERE project_id=? AND edition_id=? "
            "AND status='active'", (projectId, edition["id"]))
        check(not already, "Guidance is already adopted", 409)
        moment = now()
        self.db.execute(
            "UPDATE guidance_adoption SET effective_until=?, status='superseded' "
            "WHERE project_id=? AND status='active' AND edition_id IN "
            "(SELECT id FROM procedure_edition WHERE resource_id=?)",
            (moment, projectId, edition["resource_id"]))
        adoptionId = insert(self.db, "guidance_adoption", {
            "edition_id": edition["id"], "project_id": projectId, "professional_id": user["id"],
            "effective_from": moment, "status": "active"})
        return response("Guidance adopted explicitly; historical interval retained", id=adoptionId)

    def assessImpact(self, user, body):
        projectId, edition = self._project_edition(user, body)
        decisionId = self.recordDecision(projectId, user["id"], "impact_assessment",
                                         required(body, "justification", 2000),
                                         edition_id=edition["id"])
        return response("Project decision recorded with guidance traceability", id=decisionId)

    def recordException(self, user, body):
        """KG06: a deviation always carries an end date of at most 30 days."""
        projectId, edition = self._project_edition(user, body)
        check(edition["status"] in PUBLISHED, "Exception must reference approved guidance", 409)
        end = iso(required(body, "valid_until"), "Expiry")
        current = datetime.now(timezone.utc)
        check(current < end <= current + MAX_EXCEPTION,
              "Temporary exception must end within 30 days")
        decisionId = self.recordDecision(projectId, user["id"], "exception",
                                         required(body, "justification", 2000),
                                         edition_id=edition["id"], valid_until=end.isoformat())
        return response("Project decision recorded with guidance traceability", id=decisionId)

    def reconstructGuidance(self, user, body):
        """Auditor query: which guidance was in effect at a past moment?"""
        roles(user, "auditor", "manager")
        projectId = ident(body, "project_id")
        self.authority.requirePermission(user, projectId)
        at = iso(required(body, "effective_at"))
        adoptions = [a for a in rows(
            self.db,
            "SELECT a.*, e.edition, r.title FROM guidance_adoption a "
            "JOIN procedure_edition e ON e.id=a.edition_id "
            "JOIN knowledge_resource r ON r.id=e.resource_id WHERE a.project_id=?", (projectId,))
            if active(a["effective_from"], a["effective_until"], at)]
        decisions = [d for d in rows(
            self.db, "SELECT * FROM project_decision WHERE project_id=?", (projectId,))
            if iso(d["recorded_at"]) <= at]
        return response("Historical point-in-time record reconstructed",
                        adoptions=adoptions, decisions=decisions)

    # ---- projections for the web client ------------------------------------
    def describe(self, user):
        db = self.db
        resources = self.permittedResources(user["id"])
        resourceIds = {r["id"] for r in resources}
        projects = self.authority.authorisedProjects(user["id"])
        projectIds = {p["id"] for p in projects}
        editions = [e for e in rows(
            db, "SELECT id, resource_id, edition, status, published_at, content "
                "FROM procedure_edition ORDER BY id") if e["resource_id"] in resourceIds]
        editionIds = {e["id"] for e in editions}
        sees_withdrawn = user["role"] in ("auditor", "manager", "steward", "admin")
        contributions = [c for c in rows(
            db,
            "SELECT c.id, c.section_id, c.professional_id, p.name AS contributor, c.kind, "
            "c.status, c.ownership_status, c.content, c.withdrawn_at, e.id AS edition_id "
            "FROM contribution c JOIN content_section s ON s.id=c.section_id "
            "JOIN procedure_edition e ON e.id=s.edition_id "
            "JOIN professional p ON p.id=c.professional_id ORDER BY c.id DESC")
            if c["edition_id"] in editionIds and (
                c["status"] != "withdrawn" or sees_withdrawn or c["professional_id"] == user["id"])]
        variants = [v for v in rows(
            db, "SELECT id, resource_id, region, equipment, applicability, status "
                "FROM regional_variant ORDER BY id") if v["resource_id"] in resourceIds]
        reviews = [r for r in rows(
            db, "SELECT r.id, r.edition_id, p.name AS reviewer, r.decision, r.decided_at, "
                "r.decision_note FROM review_decision r "
                "JOIN professional p ON p.id=r.professional_id ORDER BY r.id DESC")
            if r["edition_id"] in editionIds]
        adoptions = [a for a in rows(
            db, "SELECT a.id, a.project_id, p.title AS project, a.edition_id, a.effective_from, "
                "a.effective_until, a.status FROM guidance_adoption a "
                "JOIN project p ON p.id=a.project_id ORDER BY a.id DESC")
            if a["project_id"] in projectIds]
        decisions = [d for d in rows(
            db, "SELECT id, project_id, edition_id, decision_type, justification, recorded_at, "
                "valid_until, status FROM project_decision ORDER BY id DESC")
            if d["project_id"] in projectIds]
        shown = ("id", "title", "lifecycle_status", "visibility", "description")
        sections = [
            section("resources", "Knowledge resources", [{k: r[k] for k in shown} for r in resources]),
            section("editions", "Procedure editions", editions),
            section("contributions", "Knowledge contributions", contributions),
            section("variants", "Regional variants", variants),
            section("reviews", "Review decisions", reviews),
            section("adoptions", "Project guidance adoptions", adoptions),
            section("decisions", "Decisions and temporary exceptions", decisions)]
        return {"title": "Knowledge governance", "sections": sections,
                "actions": self._actions(user, resources, projects, editions, contributions, variants)}

    def _actions(self, user, resources, projects, editions, contributions, variants):
        role = user["role"]
        titles = {r["id"]: r["title"] for r in resources}

        def edition_options(*statuses):
            return options((e["id"], f"{titles[e['resource_id']]} - edition {e['edition']}")
                           for e in editions if not statuses or e["status"] in statuses)

        opt_resource = options(titles.items())
        opt_project = options((p["id"], p["title"]) for p in projects)
        opt_kind = options([("original", "Original"), ("adapted", "Adapted")])
        opt_review = options([("approve", "Approve"), ("reject", "Reject")])
        live = [c for c in contributions if c["status"] != "withdrawn"]
        sections = [s for s in rows(
            self.db, "SELECT s.id, s.heading, e.resource_id, e.status FROM content_section s "
                     "JOIN procedure_edition e ON e.id=s.edition_id ORDER BY s.id")
                    if s["resource_id"] in titles]
        result = []
        if role in ("partner", "engineer", "steward", "lead", "manager", "admin"):
            result += [
                action("contribute", "Submit contribution",
                       "Submit engineering guidance for ownership verification.",
                       field("section_id", "Section", "select", options=options(
                           (s["id"], f"{titles[s['resource_id']]} - {s['heading']} ({s['status']})")
                           for s in sections)),
                       field("kind", "Contribution classification", "select", options=opt_kind),
                       field("content", "Contribution", "textarea")),
                action("correct", "Submit procedure correction",
                       "Create a new draft edition without altering the published one.",
                       field("resource_id", "Knowledge resource", "select", options=opt_resource),
                       field("content", "Corrected procedure", "textarea")),
                action("variant", "Propose regional adaptation",
                       "Create a regional variant pending lead approval.",
                       field("resource_id", "Knowledge resource", "select", options=opt_resource),
                       field("region"), field("equipment"),
                       field("applicability", "Applicability", "textarea"))]
        if role in ("partner", "admin"):
            own = [c for c in live if role == "admin" or c["professional_id"] == user["id"]]
            result.append(action(
                "withdraw", "Withdraw partner contribution",
                "Stop future reuse while retaining historical evidence.",
                field("contribution_id", "Contribution", "select",
                      options=options((c["id"], c["content"][:70]) for c in own))))
        if role in ("reviewer", "steward", "admin"):
            result.append(action(
                "review", "Review document revision",
                "Record an independent approval or rejection.",
                field("edition_id", "Draft edition", "select", options=edition_options("draft")),
                field("decision", "Decision", "select", options=opt_review),
                field("decision_note", "Review note", "textarea")))
        if role in ("steward", "admin"):
            result += [
                action("ownership", "Verify ownership or record dispute",
                       "Record the ownership outcome and classification.",
                       field("contribution_id", "Contribution", "select", options=options(
                           (c["id"], f"{c['contributor']}: {c['content'][:50]}") for c in live)),
                       field("ownership_status", "Ownership outcome", "select", options=options(
                           [("verified", "Verified"), ("disputed", "Disputed")])),
                       field("kind", "Classification", "select", options=opt_kind)),
                action("resolve-reviews", "Resolve conflicting reviews",
                       "Append a steward resolution to a documented conflict.",
                       field("edition_id", "Draft edition", "select",
                             options=edition_options("draft")),
                       field("decision", "Resolution", "select", options=opt_review),
                       field("decision_note", "Resolution rationale", "textarea")),
                action("publish", "Approve and publish", "Release an independently approved draft.",
                       field("edition_id", "Edition", "select", options=edition_options("draft")))]
        if role in ("lead", "admin"):
            result.append(action(
                "approve-variant", "Approve regional variant", "Record applicability approval.",
                field("variant_id", "Pending variant", "select", options=options(
                    (v["id"], f"{v['region']} - {v['equipment']}")
                    for v in variants if v["status"] == "pending"))))
        if role in ("manager", "admin"):
            project = field("project_id", "Project", "select", options=opt_project)
            result += [
                action("adopt", "Adopt project guidance",
                       "Select an approved edition; earlier guidance is superseded, not deleted.",
                       project, field("edition_id", "Published edition", "select",
                                      options=edition_options(*PUBLISHED))),
                action("impact", "Assess revised guidance",
                       "Record the project-specific impact assessment.",
                       project, field("edition_id", "Edition", "select", options=edition_options()),
                       field("justification", "Assessment", "textarea")),
                action("exception", "Record temporary exception",
                       "Record a time-limited deviation with justification.",
                       project, field("edition_id", "Guidance edition", "select",
                                      options=edition_options(*PUBLISHED)),
                       field("justification", "Exception reason", "textarea"),
                       field("valid_until", "Valid until", "datetime-local"))]
        if role in ("auditor", "manager", "admin"):
            result.append(action(
                "history", "Reconstruct historical guidance",
                "Retrieve the edition in effect and the decisions recorded at a point in time.",
                field("project_id", "Project", "select", options=opt_project),
                field("effective_at", "As at", "datetime-local")))
        return result
