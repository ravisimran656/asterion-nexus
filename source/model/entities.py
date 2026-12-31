"""Typed projections of the 27 coursework domain entities.

SQLite stores temporal values as ISO 8601 TEXT, Boolean values as constrained
INTEGER and Real values as REAL. These projections map them back to Python
datetime, bool and float values, while preserving the public String uid.
Relationships are represented by integer FK references or junction tables.
"""
from __future__ import annotations

from dataclasses import dataclass, fields
from datetime import datetime, timezone
from sqlite3 import Connection, Row
from typing import ClassVar, get_args, get_type_hints, TypeVar


@dataclass(frozen=True, slots=True)
class Entity:
    id: int
    uid: str
    table: ClassVar[str]

    @classmethod
    def from_row(cls, row: Row) -> Entity:
        """Deserialize exact field names from a SQL projection into an immutable record."""
        types = get_type_hints(cls)
        values = {}
        for field in fields(cls):
            value = row[field.name]
            hint = types[field.name]
            if value is not None:
                if hint is datetime or datetime in get_args(hint):
                    d = datetime.fromisoformat(value.replace("Z", "+00:00"))
                    value = d if d.tzinfo else d.replace(tzinfo=timezone.utc)
                elif hint is bool:
                    value = bool(value)
                elif hint is float or float in get_args(hint):
                    value = float(value)
            values[field.name] = value
        return cls(**values)


# Identity & Authority — CW1 Figure 8
@dataclass(frozen=True, slots=True)
class Organisation(Entity):
    table: ClassVar[str] = "organisation"
    name: str
    roles: str


@dataclass(frozen=True, slots=True)
class Office(Entity):
    table: ClassVar[str] = "office"
    organisation_id: int
    location: str
    region: str


@dataclass(frozen=True, slots=True)
class Professional(Entity):
    table: ClassVar[str] = "professional"
    name: str
    identity_status: str
    organisation_id: int | None
    office_id: int | None


@dataclass(frozen=True, slots=True)
class Affiliation(Entity):
    table: ClassVar[str] = "affiliation"
    professional_id: int
    organisation_id: int
    role: str
    status: str
    valid_from: datetime
    valid_until: datetime | None


@dataclass(frozen=True, slots=True)
class Project(Entity):
    table: ClassVar[str] = "project"
    title: str
    status: str
    organisation_id: int | None


@dataclass(frozen=True, slots=True)
class ProjectMembership(Entity):
    table: ClassVar[str] = "project_membership"
    professional_id: int
    project_id: int
    role: str
    status: str
    valid_from: datetime
    valid_until: datetime | None


@dataclass(frozen=True, slots=True)
class SourceRecord(Entity):
    table: ClassVar[str] = "source_record"
    professional_id: int
    project_membership_id: int | None
    source: str
    source_identifier: str
    reported_at: datetime
    received_at: datetime
    source_status: str
    resolution_status: str


@dataclass(frozen=True, slots=True)
class AuthorityGrant(Entity):
    table: ClassVar[str] = "authority_grant"
    professional_id: int
    project_id: int
    project_membership_id: int | None
    scope: str
    issued_at: datetime
    expires_at: datetime | None
    status: str
    temporary: bool


@dataclass(frozen=True, slots=True)
class AccessRestriction(Entity):
    table: ClassVar[str] = "access_restriction"
    project_id: int | None
    organisation_id: int | None
    authority_grant_id: int | None
    resource_id: int | None
    visibility: str
    reuse_allowed: bool
    valid_from: datetime
    valid_until: datetime | None
    reason: str


# Knowledge Governance — CW1 Figure 9
@dataclass(frozen=True, slots=True)
class KnowledgeResource(Entity):
    table: ClassVar[str] = "knowledge_resource"
    title: str
    lifecycle_status: str
    visibility: str
    project_id: int | None
    owner_id: int | None
    description: str


@dataclass(frozen=True, slots=True)
class ProcedureEdition(Entity):
    table: ClassVar[str] = "procedure_edition"
    resource_id: int
    variant_id: int | None
    edition: str
    status: str
    published_at: datetime | None
    content_digest: str
    content: str
    author_id: int | None


@dataclass(frozen=True, slots=True)
class ContentSection(Entity):
    table: ClassVar[str] = "content_section"
    edition_id: int
    heading: str
    content_digest: str
    content: str


@dataclass(frozen=True, slots=True)
class Contribution(Entity):
    table: ClassVar[str] = "contribution"
    section_id: int | None
    organisation_id: int | None
    professional_id: int
    kind: str
    submitted_at: datetime
    withdrawn_at: datetime | None
    status: str
    ownership_status: str
    content: str


@dataclass(frozen=True, slots=True)
class RegionalVariant(Entity):
    table: ClassVar[str] = "regional_variant"
    resource_id: int
    region: str
    equipment: str
    applicability: str
    status: str
    approved_by: int | None


@dataclass(frozen=True, slots=True)
class ReviewDecision(Entity):
    table: ClassVar[str] = "review_decision"
    edition_id: int
    professional_id: int
    decision: str
    decided_at: datetime
    decision_note: str


@dataclass(frozen=True, slots=True)
class GuidanceAdoption(Entity):
    table: ClassVar[str] = "guidance_adoption"
    edition_id: int
    project_id: int
    professional_id: int | None
    effective_from: datetime
    effective_until: datetime | None
    status: str


@dataclass(frozen=True, slots=True)
class ProjectDecision(Entity):
    table: ClassVar[str] = "project_decision"
    project_id: int
    professional_id: int | None
    edition_id: int | None
    assignment_id: int | None
    decision_type: str
    justification: str
    recorded_at: datetime
    valid_until: datetime | None
    status: str


# Reuse & Reporting — CW1 Figure 10
@dataclass(frozen=True, slots=True)
class ReuseEvent(Entity):
    table: ClassVar[str] = "reuse_event"
    project_id: int
    resource_id: int
    professional_id: int | None
    classification: str
    occurred_at: datetime
    classification_reason: str


@dataclass(frozen=True, slots=True)
class MetricSnapshot(Entity):
    table: ClassVar[str] = "metric_snapshot"
    project_id: int | None
    period_start: datetime
    period_end: datetime
    metric_name: str
    metric_value: float | None
    disclosure_status: str
    released_at: datetime | None
    audience: str
    created_by: int | None


# Specialist Coordination — CW1 Figure 11
@dataclass(frozen=True, slots=True)
class SpecialistAssignment(Entity):
    table: ClassVar[str] = "specialist_assignment"
    project_id: int
    professional_id: int | None
    replaces_id: int | None
    status: str
    starts_at: datetime
    ends_at: datetime
    required_expertise: str


@dataclass(frozen=True, slots=True)
class Qualification(Entity):
    table: ClassVar[str] = "qualification"
    professional_id: int
    kind: str
    valid_from: datetime
    expires_on: datetime
    status: str


@dataclass(frozen=True, slots=True)
class Reservation(Entity):
    table: ClassVar[str] = "reservation"
    assignment_id: int
    professional_id: int
    starts_at: datetime
    ends_at: datetime
    status: str
    hold_until: datetime | None


@dataclass(frozen=True, slots=True)
class ClientAcceptance(Entity):
    table: ClassVar[str] = "client_acceptance"
    assignment_id: int
    organisation_id: int | None
    decision: str
    decided_at: datetime
    accepted_by: str
    professional_id: int | None


# Inspection Evidence — CW1 Figure 12
@dataclass(frozen=True, slots=True)
class InspectionRecord(Entity):
    table: ClassVar[str] = "inspection_record"
    project_id: int
    assignment_id: int | None
    reference: str
    status: str


@dataclass(frozen=True, slots=True)
class InspectionRevision(Entity):
    table: ClassVar[str] = "inspection_revision"
    record_id: int
    professional_id: int
    edition_id: int | None
    project_decision_id: int | None
    parent_revision_id: int | None
    revision: str
    recorded_at: datetime
    captured_at: datetime
    findings: str
    content_digest: str
    review_status: str


@dataclass(frozen=True, slots=True)
class SignedCopy(Entity):
    table: ClassVar[str] = "signed_copy"
    revision_id: int
    organisation_id: int | None
    signed_at: datetime
    signer_name: str
    evidence_ref: str
    content_digest: str


@dataclass(frozen=True, slots=True)
class Submission(Entity):
    table: ClassVar[str] = "submission"
    revision_id: int | None
    submission_key: str
    status: str
    received_at: datetime
    payload_digest: str
    authority_outcome: str
    receipt_ref: str | None


ENTITY_TYPES = (
    Organisation, Office, Professional, Affiliation, Project, ProjectMembership,
    SourceRecord, AuthorityGrant, AccessRestriction,
    KnowledgeResource, ProcedureEdition, ContentSection, Contribution, RegionalVariant,
    ReviewDecision, GuidanceAdoption, ProjectDecision,
    ReuseEvent, MetricSnapshot,
    SpecialistAssignment, Qualification, Reservation, ClientAcceptance,
    InspectionRecord, InspectionRevision, SignedCopy, Submission,
)
CORE_TYPES = (
    Professional, Project, KnowledgeResource, MetricSnapshot,
    SpecialistAssignment, Reservation, InspectionRecord,
)
T = TypeVar("T", bound=Entity)


def get_entity(db: Connection, entity_type: type[T], entity_id: int) -> T | None:
    """Retrieve a typed record using a whitelisted table and parameterized key."""
    if entity_type not in ENTITY_TYPES:
        raise TypeError("Unregistered Type Model entity")
    row = db.execute(f"SELECT * FROM {entity_type.table} WHERE id = ?", (entity_id,)).fetchone()
    return entity_type.from_row(row) if row else None
