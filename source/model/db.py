"""SQLite persistence boundary and deterministic, fictional demonstration fixtures.

The service opens a separate connection for each request. Every connection enforces
foreign keys. State-changing workflows may acquire BEGIN IMMEDIATE to serialise
eligibility checks and booking writes, and rollback on errors.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator

BASE = Path(__file__).resolve().parent.parent
SCHEMA_PATH = Path(__file__).resolve().with_name("schema.sql")
DEFAULT_PATH = BASE / "data" / "nexus.sqlite3"
DOMAIN_TABLES = (
    "organisation",
    "office",
    "professional",
    "affiliation",
    "project",
    "project_membership",
    "source_record",
    "authority_grant",
    "access_restriction",
    "knowledge_resource",
    "procedure_edition",
    "content_section",
    "contribution",
    "regional_variant",
    "review_decision",
    "guidance_adoption",
    "project_decision",
    "reuse_event",
    "metric_snapshot",
    "specialist_assignment",
    "qualification",
    "reservation",
    "client_acceptance",
    "inspection_record",
    "inspection_revision",
    "signed_copy",
    "submission",
)


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    """Open database and configure consistent connection-level pragmas."""
    database = str(path if path is not None else os.getenv("NEXUS_DB", str(DEFAULT_PATH)))
    if database != ":memory:":
        Path(database).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(database, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("PRAGMA busy_timeout = 10000")
    return db


@contextmanager
def transaction(db: sqlite3.Connection, *, immediate: bool = False) -> Iterator[sqlite3.Connection]:
    """Rollback the whole operation on failure; do not silently swallow exceptions."""
    db.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
    try:
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise


def initialise(path: str | Path | None = None, seed: bool = True) -> sqlite3.Connection:
    """Create schema and optional demo fixtures, returning an open configured connection.

    Idempotently seeds only an empty model. No user data is reset by normal startup.
    Use a temporary database or ':memory:' for tests.
    """
    db = connect(path)
    try:
        db.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        if seed:
            with transaction(db, immediate=True):
                if db.execute("SELECT 1 FROM organisation LIMIT 1").fetchone() is None:
                    seed_demo(db)
        return db
    except BaseException:
        db.close()
        raise


def digest(value: object) -> str:
    """Canonical JSON fingerprint; same normalisation is used by component services."""
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def seed_demo(db: sqlite3.Connection) -> None:
    """Create a coherent demonstration dataset; all names and evidence are fictional."""
    today = datetime.now(timezone.utc).replace(microsecond=0)

    def stamp(days: int = 0, hours: int = 0) -> str:
        return (today + timedelta(days=days, hours=hours)).isoformat().replace("+00:00", "Z")

    valid_from, valid_until = stamp(-730), stamp(3650)

    def add(table: str, **values: object) -> int:
        # Identifiers and table/column names originate exclusively in this fixture module.
        assert table in DOMAIN_TABLES
        if "id" in values:
            values.setdefault("uid", f"{table.upper()}-{values['id']:03d}")
        cols = ", ".join(values)
        marks = ", ".join("?" for _ in values)
        return int(
            db.execute(
                f"INSERT INTO {table} ({cols}) VALUES ({marks})", tuple(values.values())
            ).lastrowid
        )

    add("organisation", id=1, name="Asterion Engineering", roles="internal")
    add("organisation", id=2, name="Meridian Technical Partners", roles="partner")
    add("organisation", id=3, name="Harbour Infrastructure Group", roles="client")
    add("office", id=1, organisation_id=1, location="London", region="United Kingdom")
    add("office", id=2, organisation_id=1, location="Singapore", region="Asia Pacific")
    add("office", id=3, organisation_id=2, location="Rotterdam", region="Europe")
    add("office", id=4, organisation_id=3, location="Bristol", region="United Kingdom")

    people = (
        (1, "Alex Morgan", "admin", 1, 1),
        (2, "Sofia Patel", "manager", 1, 1),
        (3, "Hannah Reed", "engineer", 1, 1),
        (4, "Daniel Brooks", "steward", 1, 1),
        (5, "Maya Wilson", "reviewer", 1, 2),
        (6, "Amir Farouk", "lead", 1, 2),
        (7, "Eva de Vries", "partner", 2, 3),
        (8, "Liam Clarke", "client", 3, 4),
        (9, "Isabelle Chen", "director", 1, 1),
        (10, "Noah Taylor", "auditor", 1, 1),
        (11, "Priya Shah", "planner", 1, 1),
        (12, "Oliver Bennett", "specialist", 1, 1),
        (13, "Grace Okafor", "specialist", 1, 2),
        (14, "Jordan Ellis", "engineer", 2, 3),
    )
    for pid, name, role, org, office in people:
        add(
            "professional",
            id=pid,
            name=name,
            organisation_id=org,
            office_id=office,
            identity_status="conflict" if pid == 14 else "verified",
        )
        add(
            "affiliation",
            id=pid,
            professional_id=pid,
            organisation_id=org,
            role=role,
            valid_from=valid_from,
            valid_until=valid_until,
            status="active",
        )

    add("project", id=1, title="Harbour Bridge Renewal", status="active", organisation_id=1)
    add("project", id=2, title="North Quay Confidential Works", status="active", organisation_id=1)
    db.executemany(
        "INSERT OR IGNORE INTO project_organisation VALUES (?,?)", [(1, 2), (1, 3), (2, 3)]
    )

    membership_id = 0
    for pid, _, role, org, _ in people:
        projects = (1, 2) if pid in (1, 2, 10) else (1,)
        for project_id in projects:
            membership_id += 1
            add(
                "project_membership",
                id=membership_id,
                professional_id=pid,
                project_id=project_id,
                role=role,
                status="active",
                valid_from=valid_from,
                valid_until=valid_until,
            )
            add(
                "authority_grant",
                id=membership_id,
                professional_id=pid,
                project_id=project_id,
                project_membership_id=membership_id,
                scope="*",
                issued_at=valid_from,
                expires_at=valid_until,
                status="active",
                temporary=0,
            )
            add(
                "source_record",
                professional_id=pid,
                project_membership_id=membership_id,
                source=(
                    "HR System"
                    if org == 1
                    else ("Client Authorisation List" if org == 3 else "Project System")
                ),
                source_identifier=f"DEMO-{pid:03d}-P{project_id}",
                reported_at=stamp(-21),
                received_at=stamp(-20),
                source_status="active",
                resolution_status="unresolved" if pid == 14 else "resolved",
            )

    add(
        "source_record",
        professional_id=14,
        source="HR System",
        source_identifier="EXT-CONFLICT-14",
        reported_at=stamp(-1),
        received_at=stamp(-1),
        source_status="conflict",
        resolution_status="unresolved",
    )

    add(
        "knowledge_resource",
        id=1,
        title="Structural Integrity — Field Inspection",
        description="Standard evidence and inspection checks for load-bearing assets.",
        lifecycle_status="active",
        visibility="shared",
        project_id=1,
        owner_id=4,
    )
    add(
        "knowledge_resource",
        id=2,
        title="Electrical Isolation & Verification",
        description="Controlled safe isolation guidance for engineering teams.",
        lifecycle_status="active",
        visibility="shared",
        project_id=1,
        owner_id=4,
    )
    add(
        "knowledge_resource",
        id=3,
        title="North Quay Confidential Design Notes",
        description="Client-specific technical procedure; reuse prohibited.",
        lifecycle_status="active",
        visibility="restricted",
        project_id=2,
        owner_id=4,
    )
    add(
        "regional_variant",
        id=1,
        resource_id=1,
        region="Asia Pacific",
        equipment="Portable ultrasonic equipment",
        applicability="Tropical marine environment",
        status="approved",
        approved_by=6,
    )
    add(
        "regional_variant",
        id=2,
        resource_id=2,
        region="Europe",
        equipment="Isolation equipment",
        applicability="Regional equipment compatibility review",
        status="pending",
    )

    editions = (
        (
            1,
            1,
            "1",
            "Record visual findings, verify traceable measurements and review the asset condition.",
            "published",
            3,
        ),
        (
            2,
            1,
            "2",
            "Record visual findings and environmental conditions; attach calibration evidence.",
            "draft",
            3,
        ),
        (
            3,
            2,
            "1",
            "Verify authorised isolation and record equipment details in the approved checklist.",
            "published",
            6,
        ),
        (
            4,
            3,
            "1",
            "Record project-specific design review and preserve evidence in restricted storage.",
            "published",
            4,
        ),
    )
    for eid, resource_id, version, content, status, author in editions:
        add(
            "procedure_edition",
            id=eid,
            resource_id=resource_id,
            edition=version,
            status="draft",
            author_id=author,
            content=content,
            content_digest=digest(content),
            published_at=None,
        )
        add(
            "content_section",
            id=eid,
            edition_id=eid,
            heading=f"Edition {version} — Field evidence",
            content=content,
            content_digest=digest(content),
        )
        if status == "published":
            db.execute(
                "UPDATE procedure_edition SET status=?,published_at=? WHERE id=?",
                (status, stamp(-120), eid),
            )

    add(
        "contribution",
        id=1,
        section_id=1,
        organisation_id=2,
        professional_id=7,
        kind="adapted",
        submitted_at=stamp(-100),
        status="active",
        ownership_status="verified",
        content="Partner-provided terminology for ultrasonic measurement evidence.",
    )
    add(
        "contribution",
        id=2,
        section_id=2,
        organisation_id=1,
        professional_id=3,
        kind="original",
        submitted_at=stamp(-2),
        status="active",
        ownership_status="verified",
        content="Proposed requirement to attach the calibration record.",
    )
    add(
        "review_decision",
        id=1,
        edition_id=1,
        professional_id=5,
        decision="approve",
        decided_at=stamp(-121),
        decision_note="Independently verified against the field evidence requirements.",
    )
    add(
        "review_decision",
        id=2,
        edition_id=3,
        professional_id=5,
        decision="approve",
        decided_at=stamp(-121),
        decision_note="Procedure reviewed before release.",
    )
    add(
        "review_decision",
        id=3,
        edition_id=4,
        professional_id=5,
        decision="approve",
        decided_at=stamp(-121),
        decision_note="Client-controlled procedure reviewed.",
    )
    for aid, pid, eid in ((1, 1, 1), (2, 1, 3), (3, 2, 4)):
        add(
            "guidance_adoption",
            id=aid,
            edition_id=eid,
            project_id=pid,
            professional_id=2,
            effective_from=stamp(-110),
            status="active",
        )
    add(
        "project_decision",
        id=1,
        project_id=1,
        professional_id=2,
        edition_id=1,
        decision_type="impact",
        justification="Continue field inspection with the explicitly adopted edition until the revision is released.",
        recorded_at=stamp(-3),
        status="reviewed",
    )
    add(
        "access_restriction",
        id=1,
        project_id=2,
        resource_id=3,
        visibility="restricted",
        reuse_allowed=0,
        valid_from=stamp(-110),
        reason="Client prohibits future reuse or external disclosure of North Quay design content.",
    )

    # Certification evidence and an already approved assignment give a known scenario;
    # the alternate remains available for replacement/booking demonstrations.
    add(
        "qualification",
        id=1,
        professional_id=12,
        kind="Structural inspection",
        valid_from=valid_from,
        expires_on=stamp(730),
        status="active",
    )
    add(
        "qualification",
        id=2,
        professional_id=13,
        kind="Structural inspection",
        valid_from=valid_from,
        expires_on=stamp(730),
        status="active",
    )
    add(
        "qualification",
        id=3,
        professional_id=12,
        kind="Electrical inspection",
        valid_from=valid_from,
        expires_on=stamp(730),
        status="active",
    )
    add(
        "qualification",
        id=4,
        professional_id=13,
        kind="Electrical inspection",
        valid_from=valid_from,
        expires_on=stamp(-30),
        status="expired",
    )
    add(
        "specialist_assignment",
        id=1,
        project_id=1,
        professional_id=12,
        status="confirmed",
        starts_at=stamp(6),
        ends_at=stamp(8),
        required_expertise="Structural inspection",
    )
    db.execute("INSERT INTO assignment_qualification VALUES(1,1)")
    add(
        "reservation",
        id=1,
        assignment_id=1,
        professional_id=12,
        starts_at=stamp(6),
        ends_at=stamp(8),
        status="confirmed",
        hold_until=None,
    )
    add(
        "client_acceptance",
        id=1,
        assignment_id=1,
        organisation_id=3,
        decision="approved",
        decided_at=stamp(-1),
        accepted_by="8",
        professional_id=12,
    )
    add(
        "specialist_assignment",
        id=2,
        project_id=1,
        professional_id=13,
        status="pending",
        starts_at=stamp(20),
        ends_at=stamp(22),
        required_expertise="Structural inspection",
    )

    # Preserve original evidence and historical receipt. A second record can accept
    # fresh offline synchronisation; it is seeded with an unsigned initial finding.
    add("inspection_record", id=1, project_id=1, reference="HB-INS-024", status="open")
    add("inspection_record", id=2, project_id=1, reference="HB-INS-025", status="open")
    add("inspection_record", id=3, project_id=2, reference="NQ-INS-006", status="open")
    findings = "Visual checks completed; no immediate structural anomalies recorded."
    captured = stamp(-5).replace("Z", "+00:00")
    revision_digest = digest(
        {
            "record_id": 1,
            "professional_id": 3,
            "edition_id": 1,
            "parent": None,
            "findings": findings,
            "captured_at": captured,
            "revision": 1,
        }
    )
    add(
        "inspection_revision",
        id=1,
        record_id=1,
        professional_id=3,
        edition_id=1,
        revision="1",
        recorded_at=stamp(-5),
        captured_at=captured,
        findings=findings,
        content_digest=revision_digest,
        review_status="accepted",
    )
    add(
        "signed_copy",
        id=1,
        revision_id=1,
        organisation_id=3,
        signed_at=stamp(-5),
        signer_name="Liam Clarke",
        evidence_ref="DEMO-SIGNATURE-HB024-1",
        content_digest=revision_digest,
    )
    add(
        "submission",
        id=1,
        revision_id=1,
        submission_key="demo-hb024-001",
        status="accepted",
        received_at=stamp(-4),
        payload_digest=digest(
            {
                "record_id": 1,
                "edition_id": 1,
                "parent_revision_id": None,
                "findings": findings,
                "captured_at": captured,
                "signer_name": "Liam Clarke",
                "professional_id": 3,
            }
        ),
        authority_outcome="valid",
        receipt_ref="DEMO-RECEIPT-HB024-1",
    )
    for rid, record_id, edition_id, text in (
        (2, 2, 3, "Electrical checklist started; awaiting verification record."),
        (3, 3, 4, "Restricted design review evidence retained."),
    ):
        add(
            "inspection_revision",
            id=rid,
            record_id=record_id,
            professional_id=2 if record_id == 3 else 3,
            edition_id=edition_id,
            revision="1",
            recorded_at=stamp(-2),
            captured_at=stamp(-2),
            findings=text,
            content_digest=digest(text),
            review_status="pending",
        )

    for eid, resource_id, classification, day in (
        (1, 1, "direct", -21),
        (2, 1, "adapted", -18),
        (3, 2, "direct", -10),
        (4, 1, "direct", -3),
    ):
        add(
            "reuse_event",
            id=eid,
            project_id=1,
            resource_id=resource_id,
            professional_id=3,
            classification=classification,
            occurred_at=stamp(day),
            classification_reason="Authorised project reuse with classification.",
        )
    # Historical release is disjoint from the current period, allowing a fresh
    # release demonstration without accidental differencing against that prior total.
    for eid, day in enumerate((-55, -49, -42, -35), start=5):
        add(
            "reuse_event",
            id=eid,
            project_id=1,
            resource_id=1,
            professional_id=3,
            classification="direct",
            occurred_at=stamp(day),
            classification_reason="Historic authorised project reuse.",
        )
    add(
        "metric_snapshot",
        id=1,
        project_id=1,
        period_start=stamp(-60),
        period_end=stamp(-31),
        metric_name="reuse_events",
        metric_value=4,
        disclosure_status="released",
        released_at=stamp(-30),
        audience="internal",
        created_by=9,
    )
    db.executemany(
        "INSERT INTO metric_snapshot_reuse_event VALUES(?,?)", [(1, i) for i in range(5, 9)]
    )
    add(
        "metric_snapshot",
        id=2,
        project_id=2,
        period_start=stamp(-31),
        period_end=stamp(-1),
        metric_name="inspection_records",
        metric_value=None,
        disclosure_status="withheld",
        audience="internal",
        created_by=9,
    )
