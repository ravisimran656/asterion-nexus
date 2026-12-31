-- Asterion Nexus: conceptual Type Model relational implementation.
-- INTEGER id is the persistence key; uid is the immutable public String identifier.
PRAGMA foreign_keys = ON;

-- Identity and Authority (CW1 Fig. 8)
CREATE TABLE IF NOT EXISTS organisation (
 id INTEGER PRIMARY KEY, uid TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))) UNIQUE,
 name TEXT NOT NULL, roles TEXT NOT NULL DEFAULT 'internal'
);
CREATE TABLE IF NOT EXISTS office (
 id INTEGER PRIMARY KEY, uid TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))) UNIQUE,
 organisation_id INTEGER NOT NULL REFERENCES organisation(id),
 location TEXT NOT NULL, region TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS professional (
 id INTEGER PRIMARY KEY, uid TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))) UNIQUE,
 name TEXT NOT NULL, identity_status TEXT NOT NULL DEFAULT 'verified',
 organisation_id INTEGER REFERENCES organisation(id), office_id INTEGER REFERENCES office(id)
);
CREATE TABLE IF NOT EXISTS affiliation (
 id INTEGER PRIMARY KEY, uid TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))) UNIQUE,
 professional_id INTEGER NOT NULL REFERENCES professional(id),
 organisation_id INTEGER NOT NULL REFERENCES organisation(id),
 role TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active',
 valid_from TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
 valid_until TEXT,
 CHECK (julianday(valid_from) IS NOT NULL AND (valid_until IS NULL OR (julianday(valid_until) IS NOT NULL AND julianday(valid_until) > julianday(valid_from))))
);
CREATE TABLE IF NOT EXISTS project (
 id INTEGER PRIMARY KEY, uid TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))) UNIQUE,
 title TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active',
 organisation_id INTEGER REFERENCES organisation(id)
);
CREATE TABLE IF NOT EXISTS project_membership (
 id INTEGER PRIMARY KEY, uid TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))) UNIQUE,
 professional_id INTEGER NOT NULL REFERENCES professional(id),
 project_id INTEGER NOT NULL REFERENCES project(id),
 role TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active',
 valid_from TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
 valid_until TEXT,
 CHECK (julianday(valid_from) IS NOT NULL AND (valid_until IS NULL OR (julianday(valid_until) IS NOT NULL AND julianday(valid_until) > julianday(valid_from))))
);
CREATE TABLE IF NOT EXISTS source_record (
 id INTEGER PRIMARY KEY, uid TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))) UNIQUE,
 professional_id INTEGER NOT NULL REFERENCES professional(id),
 project_membership_id INTEGER REFERENCES project_membership(id),
 source TEXT NOT NULL, source_identifier TEXT NOT NULL,
 reported_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
 received_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
 source_status TEXT NOT NULL DEFAULT 'active', resolution_status TEXT NOT NULL DEFAULT 'resolved'
);
CREATE TABLE IF NOT EXISTS authority_grant (
 id INTEGER PRIMARY KEY, uid TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))) UNIQUE,
 professional_id INTEGER NOT NULL REFERENCES professional(id),
 project_id INTEGER NOT NULL REFERENCES project(id),
 project_membership_id INTEGER REFERENCES project_membership(id),
 scope TEXT NOT NULL DEFAULT '*',
 issued_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
 expires_at TEXT, status TEXT NOT NULL DEFAULT 'active',
 temporary INTEGER NOT NULL DEFAULT 0 CHECK (temporary IN (0,1)),
 CHECK (julianday(issued_at) IS NOT NULL AND (expires_at IS NULL OR (julianday(expires_at) IS NOT NULL AND julianday(expires_at) > julianday(issued_at)))),
 CHECK (temporary = 0 OR expires_at IS NOT NULL)
);
CREATE TABLE IF NOT EXISTS access_restriction (
 id INTEGER PRIMARY KEY, uid TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))) UNIQUE,
 project_id INTEGER REFERENCES project(id), organisation_id INTEGER REFERENCES organisation(id),
 authority_grant_id INTEGER REFERENCES authority_grant(id),
 resource_id INTEGER REFERENCES knowledge_resource(id),
 visibility TEXT NOT NULL DEFAULT 'restricted',
 reuse_allowed INTEGER NOT NULL DEFAULT 0 CHECK (reuse_allowed IN (0,1)),
 valid_from TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
 valid_until TEXT, reason TEXT NOT NULL DEFAULT '',
 CHECK (julianday(valid_from) IS NOT NULL AND (valid_until IS NULL OR (julianday(valid_until) IS NOT NULL AND julianday(valid_until) > julianday(valid_from))))
);

-- Knowledge Governance (CW1 Fig. 9)
CREATE TABLE IF NOT EXISTS knowledge_resource (
 id INTEGER PRIMARY KEY, uid TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))) UNIQUE,
 title TEXT NOT NULL, lifecycle_status TEXT NOT NULL DEFAULT 'active',
 visibility TEXT NOT NULL DEFAULT 'internal',
 project_id INTEGER REFERENCES project(id), owner_id INTEGER REFERENCES professional(id),
 description TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS regional_variant (
 id INTEGER PRIMARY KEY, uid TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))) UNIQUE,
 resource_id INTEGER NOT NULL REFERENCES knowledge_resource(id),
 region TEXT NOT NULL, equipment TEXT NOT NULL, applicability TEXT NOT NULL DEFAULT '',
 status TEXT NOT NULL DEFAULT 'pending', approved_by INTEGER REFERENCES professional(id)
);
CREATE TABLE IF NOT EXISTS procedure_edition (
 id INTEGER PRIMARY KEY, uid TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))) UNIQUE,
 resource_id INTEGER NOT NULL REFERENCES knowledge_resource(id),
 variant_id INTEGER REFERENCES regional_variant(id), edition TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'draft' CHECK(status IN ('draft','approved','published','superseded')), published_at TEXT, content_digest TEXT NOT NULL DEFAULT '',
 content TEXT NOT NULL DEFAULT '', author_id INTEGER REFERENCES professional(id),
 UNIQUE(resource_id,edition)
);
CREATE TABLE IF NOT EXISTS content_section (
 id INTEGER PRIMARY KEY, uid TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))) UNIQUE,
 edition_id INTEGER NOT NULL REFERENCES procedure_edition(id), heading TEXT NOT NULL,
 content_digest TEXT NOT NULL DEFAULT '', content TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS contribution (
 id INTEGER PRIMARY KEY, uid TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))) UNIQUE,
 section_id INTEGER REFERENCES content_section(id),
 organisation_id INTEGER REFERENCES organisation(id), professional_id INTEGER NOT NULL REFERENCES professional(id),
 kind TEXT NOT NULL DEFAULT 'original',
 submitted_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
 withdrawn_at TEXT, status TEXT NOT NULL DEFAULT 'submitted',
 ownership_status TEXT NOT NULL DEFAULT 'pending', content TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS review_decision (
 id INTEGER PRIMARY KEY, uid TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))) UNIQUE,
 edition_id INTEGER NOT NULL REFERENCES procedure_edition(id),
 professional_id INTEGER NOT NULL REFERENCES professional(id),
 decision TEXT NOT NULL, decided_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
 decision_note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS guidance_adoption (
 id INTEGER PRIMARY KEY, uid TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))) UNIQUE,
 edition_id INTEGER NOT NULL REFERENCES procedure_edition(id), project_id INTEGER NOT NULL REFERENCES project(id),
 professional_id INTEGER REFERENCES professional(id),
 effective_from TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
 effective_until TEXT, status TEXT NOT NULL DEFAULT 'active',
 CHECK (julianday(effective_from) IS NOT NULL AND (effective_until IS NULL OR (julianday(effective_until) IS NOT NULL AND julianday(effective_until) > julianday(effective_from))))
);
CREATE TABLE IF NOT EXISTS project_decision (
 id INTEGER PRIMARY KEY, uid TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))) UNIQUE,
 project_id INTEGER NOT NULL REFERENCES project(id),
 professional_id INTEGER REFERENCES professional(id), edition_id INTEGER REFERENCES procedure_edition(id),
 assignment_id INTEGER REFERENCES specialist_assignment(id),
 decision_type TEXT NOT NULL, justification TEXT NOT NULL,
 recorded_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
 valid_until TEXT, status TEXT NOT NULL DEFAULT 'active',
 CHECK (julianday(recorded_at) IS NOT NULL AND (valid_until IS NULL OR (julianday(valid_until) IS NOT NULL AND julianday(valid_until) > julianday(recorded_at)))),
 CHECK (decision_type <> 'exception' OR valid_until IS NOT NULL)
);

-- Specialist Coordination (CW1 Fig. 11)
CREATE TABLE IF NOT EXISTS specialist_assignment (
 id INTEGER PRIMARY KEY, uid TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))) UNIQUE,
 project_id INTEGER NOT NULL REFERENCES project(id), professional_id INTEGER REFERENCES professional(id),
 replaces_id INTEGER REFERENCES specialist_assignment(id), status TEXT NOT NULL DEFAULT 'pending',
 starts_at TEXT NOT NULL, ends_at TEXT NOT NULL, required_expertise TEXT NOT NULL,
 CHECK (julianday(starts_at) IS NOT NULL AND julianday(ends_at) IS NOT NULL AND julianday(ends_at) > julianday(starts_at)), CHECK (replaces_id IS NULL OR replaces_id <> id)
);
CREATE TABLE IF NOT EXISTS qualification (
 id INTEGER PRIMARY KEY, uid TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))) UNIQUE,
 professional_id INTEGER NOT NULL REFERENCES professional(id),
 kind TEXT NOT NULL, valid_from TEXT NOT NULL, expires_on TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'active',
 CHECK (julianday(valid_from) IS NOT NULL AND julianday(expires_on) IS NOT NULL AND julianday(expires_on) > julianday(valid_from))
);
CREATE TABLE IF NOT EXISTS reservation (
 id INTEGER PRIMARY KEY, uid TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))) UNIQUE,
 assignment_id INTEGER NOT NULL REFERENCES specialist_assignment(id),
 professional_id INTEGER NOT NULL REFERENCES professional(id),
 starts_at TEXT NOT NULL, ends_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'held',
 hold_until TEXT,
 CHECK (julianday(starts_at) IS NOT NULL AND julianday(ends_at) IS NOT NULL AND julianday(ends_at) > julianday(starts_at))
);
CREATE TABLE IF NOT EXISTS client_acceptance (
 id INTEGER PRIMARY KEY, uid TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))) UNIQUE,
 assignment_id INTEGER NOT NULL REFERENCES specialist_assignment(id), organisation_id INTEGER REFERENCES organisation(id),
 decision TEXT NOT NULL, decided_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
 accepted_by TEXT NOT NULL, professional_id INTEGER REFERENCES professional(id)
);

-- Inspection Evidence (CW1 Fig. 12)
CREATE TABLE IF NOT EXISTS inspection_record (
 id INTEGER PRIMARY KEY, uid TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))) UNIQUE,
 project_id INTEGER NOT NULL REFERENCES project(id), assignment_id INTEGER REFERENCES specialist_assignment(id),
 reference TEXT NOT NULL UNIQUE, status TEXT NOT NULL DEFAULT 'open'
);
CREATE TABLE IF NOT EXISTS inspection_revision (
 id INTEGER PRIMARY KEY, uid TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))) UNIQUE,
 record_id INTEGER NOT NULL REFERENCES inspection_record(id),
 professional_id INTEGER NOT NULL REFERENCES professional(id),
 edition_id INTEGER REFERENCES procedure_edition(id), project_decision_id INTEGER REFERENCES project_decision(id),
 parent_revision_id INTEGER REFERENCES inspection_revision(id),
 revision TEXT NOT NULL, recorded_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
 captured_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
 findings TEXT NOT NULL, content_digest TEXT NOT NULL,
 review_status TEXT NOT NULL DEFAULT 'pending',
 UNIQUE(record_id,revision)
);
CREATE TABLE IF NOT EXISTS signed_copy (
 id INTEGER PRIMARY KEY, uid TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))) UNIQUE,
 revision_id INTEGER NOT NULL REFERENCES inspection_revision(id),
 organisation_id INTEGER REFERENCES organisation(id),
 signed_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
 signer_name TEXT NOT NULL, evidence_ref TEXT NOT NULL, content_digest TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS submission (
 id INTEGER PRIMARY KEY, uid TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))) UNIQUE,
 revision_id INTEGER REFERENCES inspection_revision(id), submission_key TEXT NOT NULL UNIQUE,
 status TEXT NOT NULL DEFAULT 'accepted',
 received_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
 payload_digest TEXT NOT NULL, authority_outcome TEXT NOT NULL,
 receipt_ref TEXT UNIQUE
);

-- Reuse and Reporting (CW1 Fig. 10)
CREATE TABLE IF NOT EXISTS reuse_event (
 id INTEGER PRIMARY KEY, uid TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))) UNIQUE,
 project_id INTEGER NOT NULL REFERENCES project(id), resource_id INTEGER NOT NULL REFERENCES knowledge_resource(id),
 professional_id INTEGER REFERENCES professional(id),
 classification TEXT NOT NULL,
 occurred_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
 classification_reason TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS metric_snapshot (
 id INTEGER PRIMARY KEY, uid TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))) UNIQUE,
 project_id INTEGER REFERENCES project(id),
 period_start TEXT NOT NULL, period_end TEXT NOT NULL, metric_name TEXT NOT NULL,
 metric_value REAL, disclosure_status TEXT NOT NULL DEFAULT 'pending',
 released_at TEXT, audience TEXT NOT NULL DEFAULT 'internal',
 created_by INTEGER REFERENCES professional(id),
 CHECK (julianday(period_start) IS NOT NULL AND julianday(period_end) IS NOT NULL AND julianday(period_end) > julianday(period_start)),
 CHECK (disclosure_status <> 'withheld' OR metric_value IS NULL)
);

-- Association tables map the original multiple-to-multiple relationships rather than
-- invent additional business entities. Direct FK fields retain each primary relation.
CREATE TABLE IF NOT EXISTS project_organisation (
 project_id INTEGER NOT NULL REFERENCES project(id), organisation_id INTEGER NOT NULL REFERENCES organisation(id),
 PRIMARY KEY(project_id,organisation_id)
);
CREATE TABLE IF NOT EXISTS membership_source (
 project_membership_id INTEGER NOT NULL REFERENCES project_membership(id), source_record_id INTEGER NOT NULL REFERENCES source_record(id),
 PRIMARY KEY(project_membership_id,source_record_id)
);
CREATE TABLE IF NOT EXISTS grant_restriction (
 authority_grant_id INTEGER NOT NULL REFERENCES authority_grant(id), restriction_id INTEGER NOT NULL REFERENCES access_restriction(id),
 PRIMARY KEY(authority_grant_id,restriction_id)
);
CREATE TABLE IF NOT EXISTS restriction_resource (
 restriction_id INTEGER NOT NULL REFERENCES access_restriction(id), resource_id INTEGER NOT NULL REFERENCES knowledge_resource(id),
 PRIMARY KEY(restriction_id,resource_id)
);
CREATE TABLE IF NOT EXISTS contribution_author (
 contribution_id INTEGER NOT NULL REFERENCES contribution(id), professional_id INTEGER NOT NULL REFERENCES professional(id),
 PRIMARY KEY(contribution_id,professional_id)
);
CREATE TABLE IF NOT EXISTS metric_snapshot_project (
 snapshot_id INTEGER NOT NULL REFERENCES metric_snapshot(id), project_id INTEGER NOT NULL REFERENCES project(id),
 PRIMARY KEY(snapshot_id,project_id)
);
CREATE TABLE IF NOT EXISTS metric_snapshot_reuse_event (
 snapshot_id INTEGER NOT NULL REFERENCES metric_snapshot(id), reuse_event_id INTEGER NOT NULL REFERENCES reuse_event(id),
 PRIMARY KEY(snapshot_id,reuse_event_id)
);
CREATE TABLE IF NOT EXISTS assignment_qualification (
 assignment_id INTEGER NOT NULL REFERENCES specialist_assignment(id), qualification_id INTEGER NOT NULL REFERENCES qualification(id),
 PRIMARY KEY(assignment_id,qualification_id)
);
CREATE TABLE IF NOT EXISTS inspection_revision_edition (
 revision_id INTEGER NOT NULL REFERENCES inspection_revision(id), edition_id INTEGER NOT NULL REFERENCES procedure_edition(id),
 PRIMARY KEY(revision_id,edition_id)
);
CREATE TABLE IF NOT EXISTS inspection_revision_decision (
 revision_id INTEGER NOT NULL REFERENCES inspection_revision(id), decision_id INTEGER NOT NULL REFERENCES project_decision(id),
 PRIMARY KEY(revision_id,decision_id)
);
CREATE TABLE IF NOT EXISTS inspection_revision_parent (
 revision_id INTEGER NOT NULL REFERENCES inspection_revision(id), parent_revision_id INTEGER NOT NULL REFERENCES inspection_revision(id),
 PRIMARY KEY(revision_id,parent_revision_id), CHECK(revision_id <> parent_revision_id)
);

-- Indexed authority, evidence and eligibility look-ups.
CREATE INDEX IF NOT EXISTS idx_membership_professional_project ON project_membership(professional_id,project_id,status);
CREATE INDEX IF NOT EXISTS idx_grant_professional_project ON authority_grant(professional_id,project_id,status,scope);
CREATE INDEX IF NOT EXISTS idx_source_professional ON source_record(professional_id,resolution_status);
CREATE INDEX IF NOT EXISTS idx_restriction_project_resource ON access_restriction(project_id,resource_id);
CREATE INDEX IF NOT EXISTS idx_editions_resource_status ON procedure_edition(resource_id,status);
CREATE INDEX IF NOT EXISTS idx_adoption_project_effective ON guidance_adoption(project_id,effective_from,effective_until);
CREATE INDEX IF NOT EXISTS idx_qualification_professional_kind ON qualification(professional_id,kind,status,expires_on);
CREATE INDEX IF NOT EXISTS idx_reservation_professional_interval ON reservation(professional_id,starts_at,ends_at,status);
CREATE INDEX IF NOT EXISTS idx_revisions_record ON inspection_revision(record_id,review_status);
CREATE INDEX IF NOT EXISTS idx_reuse_event_period ON reuse_event(project_id,occurred_at);
CREATE INDEX IF NOT EXISTS idx_metric_period ON metric_snapshot(metric_name,period_start,period_end,audience);

-- Evidence protection at the persistence boundary.
CREATE TRIGGER IF NOT EXISTS protect_published_edition_update BEFORE UPDATE ON procedure_edition
WHEN OLD.status IN ('approved','published','superseded')
 AND (NEW.resource_id IS NOT OLD.resource_id OR NEW.variant_id IS NOT OLD.variant_id
      OR NEW.edition IS NOT OLD.edition OR NEW.content IS NOT OLD.content
      OR NEW.content_digest IS NOT OLD.content_digest OR NEW.author_id IS NOT OLD.author_id
      OR NEW.uid IS NOT OLD.uid OR NEW.status NOT IN ('approved','published','superseded')
      OR (OLD.status='published' AND NEW.status='approved')
      OR (OLD.status='superseded' AND NEW.status<>'superseded')
      OR (OLD.published_at IS NOT NULL AND NEW.published_at IS NOT OLD.published_at))
BEGIN SELECT RAISE(ABORT,'Approved procedure content is immutable'); END;
CREATE TRIGGER IF NOT EXISTS protect_published_edition_delete BEFORE DELETE ON procedure_edition
WHEN OLD.status IN ('approved','published','superseded')
BEGIN SELECT RAISE(ABORT,'Approved procedures must be retained'); END;
CREATE TRIGGER IF NOT EXISTS protect_published_section_update BEFORE UPDATE ON content_section
WHEN EXISTS(SELECT 1 FROM procedure_edition WHERE id IN (OLD.edition_id,NEW.edition_id) AND status IN ('approved','published','superseded'))
BEGIN SELECT RAISE(ABORT,'Published content sections are immutable'); END;
CREATE TRIGGER IF NOT EXISTS protect_published_section_delete BEFORE DELETE ON content_section
WHEN EXISTS(SELECT 1 FROM procedure_edition WHERE id=OLD.edition_id AND status IN ('approved','published','superseded'))
BEGIN SELECT RAISE(ABORT,'Published content sections must be retained'); END;
CREATE TRIGGER IF NOT EXISTS protect_signed_copy_update BEFORE UPDATE ON signed_copy
BEGIN SELECT RAISE(ABORT,'Signed client evidence is immutable'); END;
CREATE TRIGGER IF NOT EXISTS protect_signed_copy_delete BEFORE DELETE ON signed_copy
BEGIN SELECT RAISE(ABORT,'Signed client evidence must be retained'); END;
CREATE TRIGGER IF NOT EXISTS protect_signed_revision_update BEFORE UPDATE ON inspection_revision
WHEN EXISTS(SELECT 1 FROM signed_copy WHERE revision_id=OLD.id)
 AND (NEW.record_id IS NOT OLD.record_id OR NEW.professional_id IS NOT OLD.professional_id
      OR NEW.edition_id IS NOT OLD.edition_id OR NEW.project_decision_id IS NOT OLD.project_decision_id
      OR NEW.parent_revision_id IS NOT OLD.parent_revision_id OR NEW.revision IS NOT OLD.revision
      OR NEW.recorded_at IS NOT OLD.recorded_at OR NEW.captured_at IS NOT OLD.captured_at
      OR NEW.findings IS NOT OLD.findings OR NEW.content_digest IS NOT OLD.content_digest OR NEW.uid IS NOT OLD.uid)
BEGIN SELECT RAISE(ABORT,'Signed inspection findings cannot be overwritten'); END;
CREATE TRIGGER IF NOT EXISTS protect_released_snapshot_update BEFORE UPDATE ON metric_snapshot
WHEN OLD.disclosure_status IN ('released','withheld')
BEGIN SELECT RAISE(ABORT,'Released or withheld disclosure assessment is immutable'); END;
CREATE TRIGGER IF NOT EXISTS protect_released_snapshot_delete BEFORE DELETE ON metric_snapshot
WHEN OLD.disclosure_status IN ('released','withheld')
BEGIN SELECT RAISE(ABORT,'Disclosure assessment evidence must be retained'); END;

-- SC01 & SC05: no overlapping non-expired holds or confirmed reservations.
-- Transactional API also performs this check before writing to provide a useful conflict message.
CREATE TRIGGER IF NOT EXISTS reservation_no_overlap_insert BEFORE INSERT ON reservation
WHEN NEW.status IN ('held','confirmed')
 AND (NEW.status='confirmed' OR NEW.hold_until IS NULL OR julianday(NEW.hold_until)>julianday('now'))
 AND EXISTS(SELECT 1 FROM reservation r WHERE r.professional_id=NEW.professional_id
   AND r.status IN ('held','confirmed')
   AND (r.status='confirmed' OR r.hold_until IS NULL OR julianday(r.hold_until)>julianday('now'))
   AND julianday(r.starts_at)<julianday(NEW.ends_at) AND julianday(r.ends_at)>julianday(NEW.starts_at))
BEGIN SELECT RAISE(ABORT,'Specialist reservation overlaps an active booking'); END;
CREATE TRIGGER IF NOT EXISTS reservation_no_overlap_update BEFORE UPDATE ON reservation
WHEN NEW.status IN ('held','confirmed')
 AND (NEW.status='confirmed' OR NEW.hold_until IS NULL OR julianday(NEW.hold_until)>julianday('now'))
 AND EXISTS(SELECT 1 FROM reservation r WHERE r.professional_id=NEW.professional_id AND r.id<>OLD.id
   AND r.status IN ('held','confirmed')
   AND (r.status='confirmed' OR r.hold_until IS NULL OR julianday(r.hold_until)>julianday('now'))
   AND julianday(r.starts_at)<julianday(NEW.ends_at) AND julianday(r.ends_at)>julianday(NEW.starts_at))
BEGIN SELECT RAISE(ABORT,'Specialist reservation overlaps an active booking'); END;

-- Populate primary association links for all newly inserted records.
CREATE TRIGGER IF NOT EXISTS project_primary_org_link AFTER INSERT ON project
WHEN NEW.organisation_id IS NOT NULL
BEGIN INSERT OR IGNORE INTO project_organisation VALUES(NEW.id,NEW.organisation_id); END;
CREATE TRIGGER IF NOT EXISTS source_membership_link AFTER INSERT ON source_record
WHEN NEW.project_membership_id IS NOT NULL
BEGIN INSERT OR IGNORE INTO membership_source VALUES(NEW.project_membership_id,NEW.id); END;
CREATE TRIGGER IF NOT EXISTS restriction_resource_link AFTER INSERT ON access_restriction
WHEN NEW.resource_id IS NOT NULL
BEGIN INSERT OR IGNORE INTO restriction_resource VALUES(NEW.id,NEW.resource_id); END;
CREATE TRIGGER IF NOT EXISTS grant_restriction_link AFTER INSERT ON access_restriction
WHEN NEW.authority_grant_id IS NOT NULL
BEGIN INSERT OR IGNORE INTO grant_restriction VALUES(NEW.authority_grant_id,NEW.id); END;
CREATE TRIGGER IF NOT EXISTS contribution_author_link AFTER INSERT ON contribution
BEGIN INSERT OR IGNORE INTO contribution_author VALUES(NEW.id,NEW.professional_id); END;
CREATE TRIGGER IF NOT EXISTS snapshot_project_link AFTER INSERT ON metric_snapshot
WHEN NEW.project_id IS NOT NULL
BEGIN INSERT OR IGNORE INTO metric_snapshot_project VALUES(NEW.id,NEW.project_id); END;
CREATE TRIGGER IF NOT EXISTS revision_edition_link AFTER INSERT ON inspection_revision
WHEN NEW.edition_id IS NOT NULL
BEGIN INSERT OR IGNORE INTO inspection_revision_edition VALUES(NEW.id,NEW.edition_id); END;
CREATE TRIGGER IF NOT EXISTS revision_decision_link AFTER INSERT ON inspection_revision
WHEN NEW.project_decision_id IS NOT NULL
BEGIN INSERT OR IGNORE INTO inspection_revision_decision VALUES(NEW.id,NEW.project_decision_id); END;
CREATE TRIGGER IF NOT EXISTS revision_parent_link AFTER INSERT ON inspection_revision
WHEN NEW.parent_revision_id IS NOT NULL
BEGIN INSERT OR IGNORE INTO inspection_revision_parent VALUES(NEW.id,NEW.parent_revision_id); END;

-- Protect evidence and domain identity even when services are bypassed.
CREATE TRIGGER IF NOT EXISTS protect_published_section_insert BEFORE INSERT ON content_section
WHEN EXISTS(SELECT 1 FROM procedure_edition WHERE id=NEW.edition_id AND status IN ('approved','published','superseded'))
BEGIN SELECT RAISE(ABORT,'Create content sections before publication'); END;
CREATE TRIGGER IF NOT EXISTS signed_copy_digest_matches BEFORE INSERT ON signed_copy
WHEN NOT EXISTS(SELECT 1 FROM inspection_revision WHERE id=NEW.revision_id AND content_digest=NEW.content_digest)
BEGIN SELECT RAISE(ABORT,'Signature evidence digest must match its original revision'); END;
CREATE TRIGGER IF NOT EXISTS protect_submission_update BEFORE UPDATE ON submission
BEGIN SELECT RAISE(ABORT,'Submission receipts are append-only evidence'); END;
CREATE TRIGGER IF NOT EXISTS protect_submission_delete BEFORE DELETE ON submission
BEGIN SELECT RAISE(ABORT,'Submission receipts must be retained'); END;
CREATE TRIGGER IF NOT EXISTS protect_withdrawn_contribution_update BEFORE UPDATE ON contribution
WHEN OLD.status='withdrawn'
BEGIN SELECT RAISE(ABORT,'Withdrawn contribution evidence is immutable'); END;
CREATE TRIGGER IF NOT EXISTS protect_withdrawn_contribution_delete BEFORE DELETE ON contribution
WHEN OLD.status='withdrawn'
BEGIN SELECT RAISE(ABORT,'Withdrawn contribution evidence must be retained'); END;
CREATE TRIGGER IF NOT EXISTS authority_membership_consistency_insert BEFORE INSERT ON authority_grant
WHEN NEW.project_membership_id IS NOT NULL AND
 NOT EXISTS(SELECT 1 FROM project_membership m WHERE m.id=NEW.project_membership_id
          AND m.professional_id=NEW.professional_id AND m.project_id=NEW.project_id)
BEGIN SELECT RAISE(ABORT,'Grant must refer to matching project membership'); END;
CREATE TRIGGER IF NOT EXISTS authority_membership_consistency_update BEFORE UPDATE ON authority_grant
WHEN NEW.project_membership_id IS NOT NULL AND
 NOT EXISTS(SELECT 1 FROM project_membership m WHERE m.id=NEW.project_membership_id
          AND m.professional_id=NEW.professional_id AND m.project_id=NEW.project_id)
BEGIN SELECT RAISE(ABORT,'Grant must refer to matching project membership'); END;
CREATE TRIGGER IF NOT EXISTS reservation_assignment_matches_insert BEFORE INSERT ON reservation
WHEN NOT EXISTS(SELECT 1 FROM specialist_assignment a WHERE a.id=NEW.assignment_id AND a.professional_id=NEW.professional_id)
BEGIN SELECT RAISE(ABORT,'Reservation professional must match assignment'); END;
CREATE TRIGGER IF NOT EXISTS reservation_assignment_matches_update BEFORE UPDATE ON reservation
WHEN NOT EXISTS(SELECT 1 FROM specialist_assignment a WHERE a.id=NEW.assignment_id AND a.professional_id=NEW.professional_id)
BEGIN SELECT RAISE(ABORT,'Reservation professional must match assignment'); END;
CREATE TRIGGER IF NOT EXISTS client_acceptance_assignment_matches BEFORE INSERT ON client_acceptance
WHEN NEW.professional_id IS NOT NULL AND
 NOT EXISTS(SELECT 1 FROM specialist_assignment a WHERE a.id=NEW.assignment_id AND a.professional_id=NEW.professional_id)
BEGIN SELECT RAISE(ABORT,'Client acceptance must refer to the assigned specialist'); END;
CREATE TRIGGER IF NOT EXISTS adoption_published_guidance BEFORE INSERT ON guidance_adoption
WHEN NOT EXISTS(SELECT 1 FROM procedure_edition e WHERE e.id=NEW.edition_id AND e.status IN ('approved','published'))
BEGIN SELECT RAISE(ABORT,'Project may only adopt published guidance'); END;
CREATE TRIGGER IF NOT EXISTS revision_parent_same_record BEFORE INSERT ON inspection_revision_parent
WHEN NOT EXISTS(SELECT 1 FROM inspection_revision r JOIN inspection_revision p
  ON r.record_id=p.record_id WHERE r.id=NEW.revision_id AND p.id=NEW.parent_revision_id)
BEGIN SELECT RAISE(ABORT,'Revision parents must belong to the same inspection record'); END;
CREATE TRIGGER IF NOT EXISTS protect_organisation_identity BEFORE UPDATE OF id,uid ON organisation
WHEN NEW.id IS NOT OLD.id OR NEW.uid IS NOT OLD.uid
BEGIN SELECT RAISE(ABORT,'Persistent identity cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS protect_office_identity BEFORE UPDATE OF id,uid ON office
WHEN NEW.id IS NOT OLD.id OR NEW.uid IS NOT OLD.uid
BEGIN SELECT RAISE(ABORT,'Persistent identity cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS protect_professional_identity BEFORE UPDATE OF id,uid ON professional
WHEN NEW.id IS NOT OLD.id OR NEW.uid IS NOT OLD.uid
BEGIN SELECT RAISE(ABORT,'Persistent identity cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS protect_affiliation_identity BEFORE UPDATE OF id,uid ON affiliation
WHEN NEW.id IS NOT OLD.id OR NEW.uid IS NOT OLD.uid
BEGIN SELECT RAISE(ABORT,'Persistent identity cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS protect_project_identity BEFORE UPDATE OF id,uid ON project
WHEN NEW.id IS NOT OLD.id OR NEW.uid IS NOT OLD.uid
BEGIN SELECT RAISE(ABORT,'Persistent identity cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS protect_project_membership_identity BEFORE UPDATE OF id,uid ON project_membership
WHEN NEW.id IS NOT OLD.id OR NEW.uid IS NOT OLD.uid
BEGIN SELECT RAISE(ABORT,'Persistent identity cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS protect_source_record_identity BEFORE UPDATE OF id,uid ON source_record
WHEN NEW.id IS NOT OLD.id OR NEW.uid IS NOT OLD.uid
BEGIN SELECT RAISE(ABORT,'Persistent identity cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS protect_authority_grant_identity BEFORE UPDATE OF id,uid ON authority_grant
WHEN NEW.id IS NOT OLD.id OR NEW.uid IS NOT OLD.uid
BEGIN SELECT RAISE(ABORT,'Persistent identity cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS protect_access_restriction_identity BEFORE UPDATE OF id,uid ON access_restriction
WHEN NEW.id IS NOT OLD.id OR NEW.uid IS NOT OLD.uid
BEGIN SELECT RAISE(ABORT,'Persistent identity cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS protect_knowledge_resource_identity BEFORE UPDATE OF id,uid ON knowledge_resource
WHEN NEW.id IS NOT OLD.id OR NEW.uid IS NOT OLD.uid
BEGIN SELECT RAISE(ABORT,'Persistent identity cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS protect_procedure_edition_identity BEFORE UPDATE OF id,uid ON procedure_edition
WHEN NEW.id IS NOT OLD.id OR NEW.uid IS NOT OLD.uid
BEGIN SELECT RAISE(ABORT,'Persistent identity cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS protect_content_section_identity BEFORE UPDATE OF id,uid ON content_section
WHEN NEW.id IS NOT OLD.id OR NEW.uid IS NOT OLD.uid
BEGIN SELECT RAISE(ABORT,'Persistent identity cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS protect_contribution_identity BEFORE UPDATE OF id,uid ON contribution
WHEN NEW.id IS NOT OLD.id OR NEW.uid IS NOT OLD.uid
BEGIN SELECT RAISE(ABORT,'Persistent identity cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS protect_regional_variant_identity BEFORE UPDATE OF id,uid ON regional_variant
WHEN NEW.id IS NOT OLD.id OR NEW.uid IS NOT OLD.uid
BEGIN SELECT RAISE(ABORT,'Persistent identity cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS protect_review_decision_identity BEFORE UPDATE OF id,uid ON review_decision
WHEN NEW.id IS NOT OLD.id OR NEW.uid IS NOT OLD.uid
BEGIN SELECT RAISE(ABORT,'Persistent identity cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS protect_guidance_adoption_identity BEFORE UPDATE OF id,uid ON guidance_adoption
WHEN NEW.id IS NOT OLD.id OR NEW.uid IS NOT OLD.uid
BEGIN SELECT RAISE(ABORT,'Persistent identity cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS protect_project_decision_identity BEFORE UPDATE OF id,uid ON project_decision
WHEN NEW.id IS NOT OLD.id OR NEW.uid IS NOT OLD.uid
BEGIN SELECT RAISE(ABORT,'Persistent identity cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS protect_reuse_event_identity BEFORE UPDATE OF id,uid ON reuse_event
WHEN NEW.id IS NOT OLD.id OR NEW.uid IS NOT OLD.uid
BEGIN SELECT RAISE(ABORT,'Persistent identity cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS protect_metric_snapshot_identity BEFORE UPDATE OF id,uid ON metric_snapshot
WHEN NEW.id IS NOT OLD.id OR NEW.uid IS NOT OLD.uid
BEGIN SELECT RAISE(ABORT,'Persistent identity cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS protect_specialist_assignment_identity BEFORE UPDATE OF id,uid ON specialist_assignment
WHEN NEW.id IS NOT OLD.id OR NEW.uid IS NOT OLD.uid
BEGIN SELECT RAISE(ABORT,'Persistent identity cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS protect_qualification_identity BEFORE UPDATE OF id,uid ON qualification
WHEN NEW.id IS NOT OLD.id OR NEW.uid IS NOT OLD.uid
BEGIN SELECT RAISE(ABORT,'Persistent identity cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS protect_reservation_identity BEFORE UPDATE OF id,uid ON reservation
WHEN NEW.id IS NOT OLD.id OR NEW.uid IS NOT OLD.uid
BEGIN SELECT RAISE(ABORT,'Persistent identity cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS protect_client_acceptance_identity BEFORE UPDATE OF id,uid ON client_acceptance
WHEN NEW.id IS NOT OLD.id OR NEW.uid IS NOT OLD.uid
BEGIN SELECT RAISE(ABORT,'Persistent identity cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS protect_inspection_record_identity BEFORE UPDATE OF id,uid ON inspection_record
WHEN NEW.id IS NOT OLD.id OR NEW.uid IS NOT OLD.uid
BEGIN SELECT RAISE(ABORT,'Persistent identity cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS protect_inspection_revision_identity BEFORE UPDATE OF id,uid ON inspection_revision
WHEN NEW.id IS NOT OLD.id OR NEW.uid IS NOT OLD.uid
BEGIN SELECT RAISE(ABORT,'Persistent identity cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS protect_signed_copy_identity BEFORE UPDATE OF id,uid ON signed_copy
WHEN NEW.id IS NOT OLD.id OR NEW.uid IS NOT OLD.uid
BEGIN SELECT RAISE(ABORT,'Persistent identity cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS protect_submission_identity BEFORE UPDATE OF id,uid ON submission
WHEN NEW.id IS NOT OLD.id OR NEW.uid IS NOT OLD.uid
BEGIN SELECT RAISE(ABORT,'Persistent identity cannot be changed'); END;

-- Original signed guidance and revision lineage are part of the evidence.
CREATE TRIGGER IF NOT EXISTS protect_signed_guidance_insert BEFORE INSERT ON inspection_revision_edition
WHEN EXISTS(SELECT 1 FROM signed_copy WHERE revision_id=NEW.revision_id)
 AND NOT EXISTS(SELECT 1 FROM inspection_revision_edition WHERE revision_id=NEW.revision_id AND edition_id=NEW.edition_id)
BEGIN SELECT RAISE(ABORT,'Guidance references of a signed original are immutable'); END;
CREATE TRIGGER IF NOT EXISTS protect_signed_guidance_update BEFORE UPDATE ON inspection_revision_edition
WHEN EXISTS(SELECT 1 FROM signed_copy WHERE revision_id IN (OLD.revision_id,NEW.revision_id))
BEGIN SELECT RAISE(ABORT,'Guidance references of a signed original are immutable'); END;
CREATE TRIGGER IF NOT EXISTS protect_signed_guidance_delete BEFORE DELETE ON inspection_revision_edition
WHEN EXISTS(SELECT 1 FROM signed_copy WHERE revision_id=OLD.revision_id)
BEGIN SELECT RAISE(ABORT,'Guidance references of a signed original must be retained'); END;
CREATE TRIGGER IF NOT EXISTS protect_signed_lineage_insert BEFORE INSERT ON inspection_revision_parent
WHEN EXISTS(SELECT 1 FROM signed_copy WHERE revision_id=NEW.revision_id)
 AND NOT EXISTS(SELECT 1 FROM inspection_revision_parent WHERE revision_id=NEW.revision_id AND parent_revision_id=NEW.parent_revision_id)
BEGIN SELECT RAISE(ABORT,'Revision lineage of a signed original is immutable'); END;
CREATE TRIGGER IF NOT EXISTS protect_signed_lineage_update BEFORE UPDATE ON inspection_revision_parent
WHEN EXISTS(SELECT 1 FROM signed_copy WHERE revision_id IN (OLD.revision_id,NEW.revision_id))
BEGIN SELECT RAISE(ABORT,'Revision lineage of a signed original is immutable'); END;
CREATE TRIGGER IF NOT EXISTS protect_signed_lineage_delete BEFORE DELETE ON inspection_revision_parent
WHEN EXISTS(SELECT 1 FROM signed_copy WHERE revision_id=OLD.revision_id)
BEGIN SELECT RAISE(ABORT,'Revision lineage of a signed original must be retained'); END;
