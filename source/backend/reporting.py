"""Reuse and Reporting component.

Provides IReuseMetrics and IReportingService. Requires IAuthorityPolicy and the
fact operations of the other three business interfaces, so it never reads their
tables. Rules RR01-RR06: authorised reuse, consistent classification, comparable
metrics, disclosure assessment, sensitive data suppression, immutable releases.
"""
from __future__ import annotations

from .auth import audit
from .common import (action, active, check, fetch, field, ident, insert, iso, now, options,
                     required, response, roles, rows, section)
from .contracts import (IAuthorityPolicy, IInspectionEvidence, IKnowledgeGovernance,
                        IReportingService, IReuseMetrics, ISpecialistCoordination)

MINIMUM_COUNT = 3
AUDIENCES = ("director", "manager", "auditor")
METRICS = {
    "reuse_events": "Knowledge reuse events",
    "knowledge_contributions": "Knowledge contributions",
    "confirmed_assignments": "Confirmed specialist assignments",
    "inspection_records": "Inspection records",
}


class ReuseReporting(IReuseMetrics, IReportingService):
    operations = {"open": "openResource", "reuse": "recordReuse", "release": "viewDashboard"}

    def __init__(self, db, authority: IAuthorityPolicy, knowledge: IKnowledgeGovernance,
                 specialists: ISpecialistCoordination, inspections: IInspectionEvidence):
        self.db = db
        self.authority = authority
        self.knowledge = knowledge
        self.specialists = specialists
        self.inspections = inspections

    # ---- IReuseMetrics -----------------------------------------------------
    def _reuse_facts(self, projectId, start, end):
        return [r["id"] for r in rows(
            self.db,
            "SELECT id FROM reuse_event WHERE project_id=? "
            "AND julianday(occurred_at)>=julianday(?) AND julianday(occurred_at)<julianday(?)",
            (projectId, start.isoformat(), end.isoformat()))]

    def _facts(self, metric, projectId, start, end):
        """RR03: one definition per metric, supplied by the component that owns it."""
        source = {
            "reuse_events": self._reuse_facts,
            "knowledge_contributions": self.knowledge.getKnowledgeFacts,
            "confirmed_assignments": self.specialists.getAllocationFacts,
            "inspection_records": self.inspections.getInspectionFacts,
        }[metric]
        return source(projectId, start, end)

    def calculateSnapshot(self, projectId, metric, start, end, audience, professionalId):
        """Store a draft. Drafts are never returned by a projection."""
        facts = self._facts(metric, projectId, start, end)
        snapshotId = insert(self.db, "metric_snapshot", {
            "project_id": projectId, "period_start": start.isoformat(),
            "period_end": end.isoformat(), "metric_name": metric, "metric_value": len(facts),
            "disclosure_status": "draft", "audience": audience, "created_by": professionalId})
        if metric == "reuse_events":
            self.db.executemany("INSERT INTO metric_snapshot_reuse_event VALUES (?, ?)",
                                [(snapshotId, eventId) for eventId in facts])
        return snapshotId

    def assessDisclosure(self, snapshotId, audience):
        """RR04: is this figure safe, alone and next to every earlier release?"""
        draft = fetch(self.db, "metric_snapshot", snapshotId)
        if not self.authority.isAudienceAuthorised(audience, draft["project_id"]):
            return False
        if draft["metric_value"] < MINIMUM_COUNT:
            return False
        start, end = iso(draft["period_start"]), iso(draft["period_end"])
        released = rows(
            self.db,
            "SELECT * FROM metric_snapshot WHERE project_id=? AND metric_name=? "
            "AND disclosure_status='released'", (draft["project_id"], draft["metric_name"]))
        for earlier in released:
            a, b = iso(earlier["period_start"]), iso(earlier["period_end"])
            if (start, end) == (a, b):
                # A changed total for the same period reveals the difference.
                if earlier["metric_value"] != draft["metric_value"]:
                    return False
            elif start < b and a < end:
                # Overlapping periods can be subtracted from each other.
                return False
        return True

    def releaseSnapshot(self, snapshotId):
        self.db.execute("UPDATE metric_snapshot SET disclosure_status='released', released_at=? "
                        "WHERE id=?", (now(), snapshotId))

    def withholdSnapshot(self, snapshotId):
        """RR05: erase the value and its links, so nothing remains to be inferred."""
        self.db.execute("DELETE FROM metric_snapshot_reuse_event WHERE snapshot_id=?",
                        (snapshotId,))
        self.db.execute("UPDATE metric_snapshot SET disclosure_status='withheld', "
                        "metric_value=NULL, released_at=? WHERE id=?", (now(), snapshotId))

    def getReleasedMetrics(self, professionalId, audience):
        """Assessed snapshots for one audience. A withheld value is always null."""
        projectIds = {p["id"] for p in self.authority.authorisedProjects(professionalId)}
        everything = audience in ("admin", "auditor")
        return [s for s in rows(
            self.db,
            "SELECT id, project_id, metric_name, metric_value, disclosure_status, period_start, "
            "period_end, audience, released_at FROM metric_snapshot "
            "WHERE disclosure_status IN ('released', 'withheld') ORDER BY id DESC")
            if s["project_id"] in projectIds
            and (everything or s["audience"] in (audience, "internal"))]

    # ---- IReportingService -------------------------------------------------
    def viewDashboard(self, user, body):
        """Figure 16: permission, draft, assessment, then release or withhold."""
        roles(user, "director")
        projectId = ident(body, "project_id")
        self.authority.requirePermission(user, projectId, "reporting")
        metric = required(body, "metric_name", 100)
        check(metric in METRICS, "Unknown metric")
        audience = required(body, "audience", 60)
        check(audience in AUDIENCES, "Invalid audience")
        start = iso(required(body, "period_start"), "Period start")
        end = iso(required(body, "period_end"), "Period end")
        check(end > start, "Period end must follow period start")

        snapshotId = self.calculateSnapshot(projectId, metric, start, end, audience, user["id"])
        if self.assessDisclosure(snapshotId, audience):
            self.releaseSnapshot(snapshotId)
            message = "Dashboard release approved"
        else:
            self.withholdSnapshot(snapshotId)
            message = "Dashboard result withheld by disclosure policy"
        result = fetch(self.db, "metric_snapshot", snapshotId)
        return response(message, id=snapshotId, status=result["disclosure_status"],
                        value=result["metric_value"])

    def openResource(self, user, body):
        item, edition = self.knowledge.openResource(user, ident(body, "resource_id"))
        audit(self.db, user, "open-resource", item["id"])
        return response("Authorised resource opened", resource=item["title"], edition=edition)

    def recordReuse(self, user, body):
        """RR01 and RR02: reuse needs permission and one agreed classification."""
        projectId = ident(body, "project_id")
        self.authority.requirePermission(user, projectId, "reuse")
        item = self.knowledge.reusableResource(user["id"], ident(body, "resource_id"))
        classification = required(body, "classification", 50)
        check(classification in ("direct", "adapted"), "Unsupported reuse classification")
        eventId = insert(self.db, "reuse_event", {
            "project_id": projectId, "resource_id": item["id"], "professional_id": user["id"],
            "classification": classification, "occurred_at": now(),
            "classification_reason": required(body, "classification_reason", 1000)})
        return response("Authorised, classified reuse event recorded", id=eventId)

    def search(self, user, term):
        check(isinstance(term, str) and len(term) <= 150, "Search query is too long")
        wanted = term.strip().lower()
        shown = ("id", "title", "description", "visibility")
        resources = [{k: r[k] for k in shown}
                     for r in self.knowledge.permittedResources(user["id"])
                     if wanted in f"{r['title']} {r['description']}".lower()]
        experts = [e for e in rows(
            self.db,
            "SELECT DISTINCT n.id, n.name, q.kind, q.expires_on FROM professional n "
            "JOIN qualification q ON q.professional_id=n.id WHERE n.identity_status='verified' "
            "AND q.status IN ('active', 'verified', 'valid') ORDER BY n.name")
            if wanted in f"{e['name']} {e['kind']}".lower() and active(None, e["expires_on"])]
        audit(self.db, user, "search", "knowledge and experts")
        return {"resources": resources, "experts": experts}

    def overview(self, user):
        """Landing page. Directors see released figures only."""
        projectIds = {p["id"] for p in self.authority.authorisedProjects(user["id"])}
        metrics, activities = [], []
        if user["role"] == "director":
            snapshots = self.getReleasedMetrics(user["id"], "director")
            for name, label in METRICS.items():
                latest = next((s for s in snapshots if s["metric_name"] == name), None)
                masked = not latest or latest["disclosure_status"] != "released"
                metrics.append({"label": label, "masked": masked,
                                "value": "Withheld" if masked else latest["metric_value"]})
            activities = [{"title": "Dashboard " + s["disclosure_status"],
                           "detail": METRICS.get(s["metric_name"], s["metric_name"]),
                           "date": s["released_at"]} for s in snapshots[:5]]
        else:
            assignments = self.specialists.assignmentSummaries(projectIds)
            records = self.inspections.inspectionSummaries(projectIds)
            counts = (("Accessible projects", projectIds),
                      ("Knowledge resources", self.knowledge.permittedResources(user["id"])),
                      ("Specialist assignments", assignments), ("Inspections", records))
            metrics = [{"label": label, "value": len(items), "masked": False}
                       for label, items in counts]
            activities = [{"title": "Specialist assignment: " + a["status"],
                           "detail": a["required_expertise"], "date": a["starts_at"]}
                          for a in assignments[:3]]
            activities += [{"title": "Inspection " + r["status"].replace("_", " "),
                            "detail": r["reference"], "date": ""} for r in records[:3]]
        return {"metrics": metrics, "activities": activities, "user": user}

    # ---- projections for the web client ------------------------------------
    def describe(self, user):
        projects = self.authority.authorisedProjects(user["id"])
        projectIds = {p["id"] for p in projects}
        sees_all = user["role"] in ("admin", "auditor", "manager")
        events = [e for e in rows(
            self.db,
            "SELECT e.id, e.project_id, p.title AS project, k.title AS resource, e.resource_id, "
            "e.professional_id, e.classification, e.occurred_at, e.classification_reason "
            "FROM reuse_event e JOIN knowledge_resource k ON k.id=e.resource_id "
            "JOIN project p ON p.id=e.project_id ORDER BY e.id DESC")
            if e["project_id"] in projectIds and (sees_all or e["professional_id"] == user["id"])]
        opt_project = options((p["id"], p["title"]) for p in projects)
        opt_resource = options((r["id"], r["title"])
                               for r in self.knowledge.permittedResources(user["id"]))
        actions = [
            action("open", "Open shared resource",
                   "Open a permitted resource; the access is recorded in the audit trail.",
                   field("resource_id", "Resource", "select", options=opt_resource)),
            action("reuse", "Record knowledge reuse",
                   "Visibility, withdrawal and no-reuse restrictions are enforced.",
                   field("project_id", "Project", "select", options=opt_project),
                   field("resource_id", "Resource", "select", options=opt_resource),
                   field("classification", "Classification", "select", options=options(
                       [("direct", "Direct reuse"), ("adapted", "Adapted reuse")])),
                   field("classification_reason", "Reason", "textarea"))]
        if user["role"] in ("director", "admin"):
            actions.insert(0, action(
                "release", "Assess and release dashboard",
                "Calculate a metric and withhold small or inferable counts.",
                field("project_id", "Project", "select", options=opt_project),
                field("metric_name", "Metric", "select", options=options(METRICS.items())),
                field("period_start", "Period start", "date"),
                field("period_end", "Period end (exclusive)", "date"),
                field("audience", "Audience", "select",
                      options=options((a, a.title()) for a in AUDIENCES))))
        sections = [
            section("snapshots", "Immutable dashboard releases",
                    self.getReleasedMetrics(user["id"], user["role"])),
            section("events", "Authorised reuse events", events)]
        return {"title": "Reuse & reporting", "sections": sections, "actions": actions}
