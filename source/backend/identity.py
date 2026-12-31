"""Identity and Authority component.

Provides IAuthorityPolicy (used by every other component) and IAuthorityService
(used by the web client). Requires the HR, project and client sources.
Rules IA01-IA06: persistent identity, valid membership, client restrictions,
source precedence, bounded temporary access and privilege revocation.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .auth import audit
from .common import (action, active, check, choices, fetch, field, ident, insert, iso, now, one,
                     optional, options, required, response, roles, rows, section)
from .contracts import (IAuthorityPolicy, IAuthorityService, IClientSource, IHRSource,
                        IProjectSource)

MAX_TEMPORARY = timedelta(days=30)
SCOPES = ("read", "reuse", "contribute", "correct", "variant", "sync", "review", "publish",
          "ownership", "adopt", "manage", "accept", "reconcile", "restrict", "reporting")


class IdentityAuthority(IAuthorityPolicy, IAuthorityService):
    operations = {
        "check": "checkAccess", "request-access": "requestAccess", "decide-access": "decideAccess",
        "grant": "grantAccess", "revoke": "revokeAccess", "resolve-source": "resolveSource",
        "restrict": "recordRestriction",
    }

    def __init__(self, db, hr: IHRSource, projects: IProjectSource, clients: IClientSource):
        self.db = db
        self.hr = hr
        self.projects = projects
        self.clients = clients

    # ---- IAuthorityPolicy ------------------------------------------------
    def _identity_verified(self, professionalId):
        """IA01: a verified identity with an active affiliation."""
        person, affiliations = self.hr.getEmployment(professionalId)
        return bool(person) and person.identity_status.lower() == "verified" and any(
            a["status"] == "active" and active(a["valid_from"], a["valid_until"])
            for a in affiliations)

    def _active_memberships(self, professionalId, projectId):
        return [m for m in self.projects.getMembership(professionalId, projectId)
                if m["status"] == "active" and active(m["valid_from"], m["valid_until"])]

    def _sources_agree(self, professionalId, projectId):
        """IA04: unresolved or client-withdrawn evidence always wins over a grant."""
        for source in self.clients.getAuthorisation(professionalId, projectId):
            if source["resolution_status"] != "resolved":
                return False
            if (source["source"] == "Client Authorisation List"
                    and source["source_status"] != "active"):
                return False
        return True

    def checkPermission(self, professionalId, projectId, scope="read"):
        """Fail closed: every condition must hold before access is allowed."""
        if not self._identity_verified(professionalId):
            return False
        if not self._sources_agree(professionalId, projectId):
            return False
        memberships = {m["id"] for m in self._active_memberships(professionalId, projectId)}
        if not memberships:
            return False
        grants = rows(
            self.db,
            "SELECT * FROM authority_grant WHERE professional_id=? AND project_id=? "
            "AND status='active'", (professionalId, projectId))
        return any(g["project_membership_id"] in memberships
                   and active(g["issued_at"], g["expires_at"])
                   and g["scope"] in ("*", scope) for g in grants)

    def evaluateAuthority(self, professionalId, projectId, at, scope):
        """Compare authority now with authority when offline work was captured."""
        past = rows(
            self.db,
            "SELECT g.issued_at, g.expires_at, m.valid_from, m.valid_until "
            "FROM authority_grant g JOIN project_membership m ON m.id=g.project_membership_id "
            "WHERE g.professional_id=? AND g.project_id=? AND g.scope IN ('*', ?) "
            "AND g.status IN ('active', 'revoked')", (professionalId, projectId, scope))
        historical = any(active(g["issued_at"], g["expires_at"], at)
                         and active(g["valid_from"], g["valid_until"], at) for g in past)
        return {"current": self.checkPermission(professionalId, projectId, scope),
                "historical": historical}

    def authorisedProjects(self, professionalId, scope="read"):
        return [p for p in rows(self.db, "SELECT id, title, status FROM project ORDER BY id")
                if self.checkPermission(professionalId, p["id"], scope)]

    def isResourceVisible(self, professionalId, resource, forReuse=False):
        """IA03: active client restrictions narrow access and may forbid reuse."""
        projectId = resource.get("project_id")
        if projectId and not self.checkPermission(professionalId, projectId):
            return False
        person = fetch(self.db, "professional", professionalId)
        restrictions = rows(
            self.db,
            "SELECT * FROM access_restriction WHERE resource_id=? "
            "OR (project_id IS NOT NULL AND project_id=? AND resource_id IS NULL)",
            (resource["id"], projectId))
        for r in restrictions:
            if not active(r["valid_from"], r["valid_until"]):
                continue
            if forReuse and not r["reuse_allowed"]:
                return False
            if r["visibility"].lower() in ("public", "shared"):
                continue
            if r["organisation_id"] and r["organisation_id"] != person["organisation_id"]:
                return False
            if r["project_id"] and not self.checkPermission(professionalId, r["project_id"]):
                return False
            if not r["organisation_id"] and not r["project_id"]:
                return False
        return True

    def isAudienceAuthorised(self, role, projectId):
        people = rows(
            self.db, "SELECT professional_id FROM auth_account WHERE role=? AND enabled=1", (role,))
        return bool(people) and all(
            self.checkPermission(p["professional_id"], projectId) for p in people)

    def _project_options(self, user, scope="read"):
        return options((p["id"], p["title"]) for p in self.authorisedProjects(user["id"], scope))

    # ---- IAuthorityService -----------------------------------------------
    def checkAccess(self, user, body):
        projectId = ident(body, "project_id")
        scope = required(body, "scope", 60)
        allowed = self.checkPermission(user["id"], projectId, scope)
        audit(self.db, user, "permission-check", f"project:{projectId}:{scope}",
              "allowed" if allowed else "denied")
        return response("Access allowed" if allowed else "Access denied", allowed=allowed)

    def _expiry(self, body, membership):
        """IA05: temporary access is limited to 30 days and to the membership."""
        end = iso(required(body, "expires_at"), "Expiry")
        current = datetime.now(timezone.utc)
        check(current < end <= current + MAX_TEMPORARY,
              "Temporary access must expire within 30 days")
        check(not membership["valid_until"] or end <= iso(membership["valid_until"]),
              "Grant cannot outlast membership")
        return end.isoformat()

    def requestAccess(self, user, body):
        """Ask for temporary authority. A request has no effect until approved."""
        projectId = ident(body, "project_id")
        scope = required(body, "scope", 60)
        check(scope in SCOPES, "Unknown scope")
        check(self._identity_verified(user["id"]), "Identity is not verified", 403)
        memberships = self._active_memberships(user["id"], projectId)
        check(memberships, "Only current project members may request access", 403)
        check(not self.checkPermission(user["id"], projectId, scope),
              "You already hold this authority", 409)
        waiting = one(
            self.db,
            "SELECT id FROM authority_grant WHERE professional_id=? AND project_id=? AND scope=? "
            "AND status='requested'", (user["id"], projectId, scope))
        check(not waiting, "This request is already awaiting a decision", 409)
        requestId = insert(self.db, "authority_grant", {
            "professional_id": user["id"], "project_id": projectId,
            "project_membership_id": memberships[0]["id"], "scope": scope, "issued_at": now(),
            "expires_at": self._expiry(body, memberships[0]), "status": "requested",
            "temporary": 1})
        return response("Access requested; an administrator must approve it", id=requestId)

    def decideAccess(self, user, body):
        roles(user, "admin")
        grant = fetch(self.db, "authority_grant", ident(body, "grant_id"))
        self.requirePermission(user, grant["project_id"], "authority")
        check(grant["status"] == "requested", "This request has already been decided", 409)
        check(grant["professional_id"] != user["id"],
              "A request needs an independent decision", 409)
        decision = required(body, "decision", 30)
        check(decision in ("approve", "deny"), "Invalid decision")
        if decision == "approve":
            check(iso(grant["expires_at"]) > datetime.now(timezone.utc),
                  "The requested period has already ended", 409)
            self.db.execute("UPDATE authority_grant SET status='active', issued_at=? WHERE id=?",
                            (now(), grant["id"]))
            return response("Temporary access approved", id=grant["id"])
        self.db.execute("UPDATE authority_grant SET status='denied' WHERE id=?", (grant["id"],))
        return response("Access request denied", id=grant["id"])

    def grantAccess(self, user, body):
        roles(user, "admin")
        membership = fetch(self.db, "project_membership", ident(body, "membership_id"))
        self.requirePermission(user, membership["project_id"], "authority")
        check(membership["status"] == "active"
              and active(membership["valid_from"], membership["valid_until"]),
              "Membership is not active", 409)
        scope = required(body, "scope", 60)
        check(scope in SCOPES, "Unknown scope")
        grantId = insert(self.db, "authority_grant", {
            "professional_id": membership["professional_id"],
            "project_id": membership["project_id"], "project_membership_id": membership["id"],
            "scope": scope, "issued_at": now(), "expires_at": self._expiry(body, membership),
            "status": "active", "temporary": 1})
        return response("Temporary access granted", id=grantId)

    def revokeAccess(self, user, body):
        """IA06: end the grant now, so later captures cannot rely on it."""
        roles(user, "admin")
        grant = fetch(self.db, "authority_grant", ident(body, "grant_id"))
        self.requirePermission(user, grant["project_id"], "authority")
        check(grant["status"] == "active", "Only an active grant can be revoked", 409)
        end = max(datetime.now(timezone.utc).replace(microsecond=0),
                  iso(grant["issued_at"]) + timedelta(seconds=1))
        if grant["expires_at"]:
            end = min(end, iso(grant["expires_at"]))
        self.db.execute("UPDATE authority_grant SET status='revoked', expires_at=? WHERE id=?",
                        (end.isoformat(), grant["id"]))
        return response("Authority revoked", id=grant["id"])

    def resolveSource(self, user, body):
        roles(user, "admin")
        record = fetch(self.db, "source_record", ident(body, "source_id"))
        resolution = required(body, "resolution", 30)
        check(resolution in ("verified", "conflict"), "Unsupported resolution")
        self.db.execute("UPDATE source_record SET resolution_status=? WHERE id=?",
                        ("resolved" if resolution == "verified" else "unresolved", record["id"]))
        open_conflicts = one(
            self.db,
            "SELECT COUNT(*) AS n FROM source_record WHERE professional_id=? "
            "AND resolution_status='unresolved'", (record["professional_id"],))["n"]
        self.db.execute("UPDATE professional SET identity_status=? WHERE id=?",
                        ("conflict" if open_conflicts else "verified", record["professional_id"]))
        return response("Source reconciliation recorded")

    def recordRestriction(self, user, body):
        roles(user, "client")
        projectId = ident(body, "project_id")
        self.requirePermission(user, projectId, "restrict")
        resourceId = ident(body, "resource_id") if body.get("resource_id") else None
        if resourceId:
            resource = fetch(self.db, "knowledge_resource", resourceId)
            check(resource["project_id"] == projectId,
                  "Resource does not belong to this project", 409)
        visibility = required(body, "visibility", 30)
        check(visibility in ("shared", "restricted"), "Invalid visibility")
        reuse = str(body.get("reuse_allowed", "0"))
        check(reuse in ("0", "1"), "Invalid reuse choice")
        end = optional(body, "valid_until")
        check(not end or iso(end) > datetime.now(timezone.utc), "Expiry must be in the future")
        restrictionId = insert(self.db, "access_restriction", {
            "project_id": projectId, "resource_id": resourceId, "visibility": visibility,
            "reuse_allowed": int(reuse), "valid_from": now(), "valid_until": end or None,
            "reason": required(body, "reason", 500)})
        return response("Client restriction recorded", id=restrictionId)

    def describe(self, user):
        db = self.db
        privileged = user["role"] in ("admin", "auditor")
        projectIds = {p["id"] for p in self.authorisedProjects(user["id"])}
        people = rows(db, "SELECT id, name, identity_status FROM professional ORDER BY id")
        memberships = rows(
            db,
            "SELECT m.id, p.title AS project, n.name AS professional, m.role, m.status, "
            "m.valid_from, m.valid_until, m.project_id, m.professional_id "
            "FROM project_membership m JOIN project p ON p.id=m.project_id "
            "JOIN professional n ON n.id=m.professional_id ORDER BY m.id")
        grants = rows(
            db,
            "SELECT g.id, p.title AS project, n.name AS professional, g.scope, g.status, "
            "g.issued_at, g.expires_at, g.project_id, g.professional_id "
            "FROM authority_grant g JOIN project p ON p.id=g.project_id "
            "JOIN professional n ON n.id=g.professional_id ORDER BY g.id DESC")
        restrictions = rows(
            db,
            "SELECT id, project_id, resource_id, visibility, reuse_allowed, reason "
            "FROM access_restriction ORDER BY id")
        if not privileged:
            people = [p for p in people if p["id"] == user["id"]]
            memberships = [m for m in memberships if m["professional_id"] == user["id"]]
            grants = [g for g in grants if g["professional_id"] == user["id"]]
            restrictions = [r for r in restrictions if r["project_id"] in projectIds]
        sections = [
            section("identity", "Verified identities", people),
            section("memberships", "Project memberships", memberships),
            section("grants", "Authority grants and requests", grants),
            section("restrictions", "Access restrictions", restrictions)]
        if privileged:
            sections.append(section("audit", "Access audit trail", rows(
                db,
                "SELECT a.id, p.name AS professional, a.action, a.target, a.at, a.outcome "
                "FROM security_audit a LEFT JOIN professional p ON p.id=a.professional_id "
                "ORDER BY a.id DESC LIMIT 100")))
            sections.append(section("sources", "Source reconciliation", rows(
                db,
                "SELECT id, professional_id, source, source_status, resolution_status, "
                "reported_at FROM source_record ORDER BY id DESC")))
        return {"title": "Identity & authority", "sections": sections,
                "actions": self._actions(user, grants)}

    def _actions(self, user, grants):
        db = self.db
        scopes = options((s, s.title()) for s in SCOPES)
        projects = self._project_options(user)
        member_of = choices(
            db,
            "SELECT DISTINCT p.id, p.title FROM project_membership m "
            "JOIN project p ON p.id=m.project_id "
            "WHERE m.professional_id=? AND m.status='active' ORDER BY p.id", (user["id"],))
        result = [
            action("check", "Check permission",
                   "Evaluate current membership and active authority.",
                   field("project_id", "Project", "select", options=member_of),
                   field("scope", "Scope", "select", options=scopes, value="read")),
            action("request-access", "Request temporary access",
                   "Ask an administrator for time-limited authority on a project you belong to.",
                   field("project_id", "Project", "select", options=member_of),
                   field("scope", "Scope", "select", options=scopes),
                   field("expires_at", "Needed until", "datetime-local"))]
        if user["role"] == "admin":
            def label(g):
                return f"{g['professional']} - {g['project']} ({g['scope']})"
            result += [
                action("decide-access", "Decide access request",
                       "Approve or deny a pending request.",
                       field("grant_id", "Pending request", "select", options=options(
                           (g["id"], label(g)) for g in grants if g["status"] == "requested")),
                       field("decision", "Decision", "select",
                             options=options([("approve", "Approve"), ("deny", "Deny")]))),
                action("grant", "Grant temporary access",
                       "Grant bounded authority to an existing member.",
                       field("membership_id", "Membership", "select", options=choices(
                           db,
                           "SELECT m.id, n.name||' - '||p.title FROM project_membership m "
                           "JOIN professional n ON n.id=m.professional_id "
                           "JOIN project p ON p.id=m.project_id WHERE m.status='active'")),
                       field("scope", "Scope", "select", options=scopes, value="read"),
                       field("expires_at", "Expiry", "datetime-local")),
                action("revoke", "Revoke authority", "Immediately end a grant.",
                       field("grant_id", "Authority grant", "select", options=options(
                           (g["id"], label(g)) for g in grants if g["status"] == "active"))),
                action("resolve-source", "Resolve identity conflict",
                       "Reconcile a source record before restoring access.",
                       field("source_id", "Source record", "select", options=choices(
                           db, "SELECT id, source||' - '||source_identifier FROM source_record "
                               "ORDER BY resolution_status DESC, id")),
                       field("resolution", "Resolution", "select", options=options(
                           [("verified", "Verified"), ("conflict", "Conflict remains")])))]
        if user["role"] in ("admin", "client"):
            ids = {p["value"] for p in projects}
            resources = options(
                (r["id"], r["title"]) for r in rows(
                    db, "SELECT id, title, project_id FROM knowledge_resource ORDER BY id")
                if r["project_id"] in ids)
            result.append(action(
                "restrict", "Record client restriction",
                "Apply a visibility or no-reuse condition.",
                field("project_id", "Project", "select", options=projects),
                field("resource_id", "Resource (blank for whole project)", "select", False,
                      options=resources),
                field("visibility", "Visibility", "select", options=options(
                    [("restricted", "Restricted project"), ("shared", "Shared project")])),
                field("reuse_allowed", "Allow reuse", "select",
                      options=options([("0", "No"), ("1", "Yes")])),
                field("reason", "Reason", "textarea"),
                field("valid_until", "Expiry (optional)", "datetime-local", False)))
        return result
