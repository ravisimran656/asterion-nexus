"""Executable persistence invariants and Type Model traceability tests."""

from __future__ import annotations
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import tempfile
import unittest

from .db import DOMAIN_TABLES, initialise, transaction
from .entities import ENTITY_TYPES, CORE_TYPES, AccessRestriction, AuthorityGrant, get_entity


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.db = initialise(":memory:")

    def tearDown(self):
        self.db.close()

    def assert_rejected(self, sql, params=()):
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(sql, params)

    def test_01_all_27_domain_types_and_seven_core_types(self):
        self.assertEqual(len(DOMAIN_TABLES), 27)
        self.assertEqual(len(ENTITY_TYPES), 27)
        self.assertEqual(len(CORE_TYPES), 7)
        self.assertEqual(set(DOMAIN_TABLES), {t.table for t in ENTITY_TYPES})
        schema = {
            r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        self.assertTrue(set(DOMAIN_TABLES) <= schema)
        for t in ENTITY_TYPES:
            row = self.db.execute(f"SELECT * FROM {t.table} LIMIT 1").fetchone()
            self.assertIsNotNone(row, t.table)
            self.assertIsNotNone(t.from_row(row).uid)

    def test_02_sqlite_integrity_and_foreign_keys(self):
        self.assertEqual(self.db.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        self.assertEqual(self.db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assert_rejected(
            "INSERT INTO office(organisation_id,location,region) VALUES(999,'X','Y')"
        )

    def test_03_typed_temporal_and_boolean_conversion(self):
        grant = get_entity(self.db, AuthorityGrant, 1)
        restriction = get_entity(self.db, AccessRestriction, 1)
        self.assertIsInstance(grant.issued_at, datetime)
        self.assertEqual(grant.issued_at.tzinfo, timezone.utc)
        self.assertIs(grant.temporary, False)
        self.assertIs(restriction.reuse_allowed, False)

    def test_04_persistent_identity(self):
        self.assert_rejected("UPDATE professional SET uid='wrong' WHERE id=1")
        self.assert_rejected("UPDATE knowledge_resource SET id=77 WHERE id=1")

    def test_05_bounded_authority(self):
        self.assert_rejected(
            "INSERT INTO authority_grant(professional_id,project_id,scope,temporary) VALUES(1,1,'read',1)"
        )
        self.assert_rejected(
            "INSERT INTO authority_grant(professional_id,project_id,project_membership_id,scope) VALUES(2,2,1,'read')"
        )
        self.assert_rejected(
            "INSERT INTO authority_grant(professional_id,project_id,scope,issued_at,expires_at) VALUES(1,1,'read','2028-01-01','2027-01-01')"
        )

    def test_06_approved_edition_and_sections_immutable(self):
        self.assert_rejected("UPDATE procedure_edition SET content='tamper' WHERE id=1")
        self.assert_rejected("UPDATE procedure_edition SET status='arbitrary' WHERE id=1")
        self.assert_rejected("UPDATE procedure_edition SET status='draft' WHERE id=1")
        self.assert_rejected("DELETE FROM procedure_edition WHERE id=1")
        self.assert_rejected("UPDATE content_section SET content='tamper' WHERE id=1")
        self.assert_rejected("UPDATE content_section SET edition_id=1 WHERE id=2")
        self.assert_rejected(
            "INSERT INTO content_section(edition_id,heading,content) VALUES(1,'late','tamper')"
        )
        self.db.execute("UPDATE procedure_edition SET content='Draft correction' WHERE id=2")
        self.assertEqual(
            self.db.execute("SELECT content FROM procedure_edition WHERE id=2").fetchone()[0],
            "Draft correction",
        )

    def test_07_only_published_guidance_adopted(self):
        self.assert_rejected("INSERT INTO guidance_adoption(project_id,edition_id) VALUES(1,2)")

    def test_08_exception_expiry_required(self):
        self.assert_rejected(
            "INSERT INTO project_decision(project_id,decision_type,justification) VALUES(1,'exception','Unbounded')"
        )

    def test_09_withdrawn_contribution_is_retained(self):
        self.db.execute(
            "UPDATE contribution SET status='withdrawn',withdrawn_at='2027-01-01' WHERE id=1"
        )
        self.assert_rejected("DELETE FROM contribution WHERE id=1")
        self.assert_rejected("UPDATE contribution SET status='active' WHERE id=1")

    def test_10_interval_validity(self):
        self.assert_rejected(
            "INSERT INTO specialist_assignment(project_id,professional_id,required_expertise,starts_at,ends_at) VALUES(1,12,'Testing','2028-01-02','2028-01-01')"
        )
        self.assert_rejected(
            "INSERT INTO specialist_assignment(project_id,professional_id,required_expertise,starts_at,ends_at) VALUES(1,12,'Testing','invalid','2028-01-01')"
        )

    def test_11_overlapping_reservation_rejected(self):
        row = self.db.execute("SELECT starts_at,ends_at FROM reservation WHERE id=1").fetchone()
        assignment = self.db.execute(
            "INSERT INTO specialist_assignment(project_id,professional_id,required_expertise,starts_at,ends_at) VALUES(1,12,'Structural inspection',?,?)",
            tuple(row),
        ).lastrowid
        self.assert_rejected(
            "INSERT INTO reservation(assignment_id,professional_id,starts_at,ends_at,status) VALUES(?,12,?,?,'confirmed')",
            (assignment, *row),
        )
        # Same interval for a different, qualified professional is not an overlap.
        other = self.db.execute(
            "INSERT INTO specialist_assignment(project_id,professional_id,required_expertise,starts_at,ends_at) VALUES(1,13,'Structural inspection',?,?)",
            tuple(row),
        ).lastrowid
        self.db.execute(
            "INSERT INTO reservation(assignment_id,professional_id,starts_at,ends_at,status) VALUES(?,13,?,?,'confirmed')",
            (other, *row),
        )
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM reservation").fetchone()[0], 2)

    def test_12_client_acceptance_matches_assignment(self):
        self.assert_rejected(
            "INSERT INTO client_acceptance(assignment_id,decision,accepted_by,professional_id) VALUES(1,'approved','8',13)"
        )

    def test_13_signed_original_immutable_and_fingerprinted(self):
        self.assert_rejected("UPDATE signed_copy SET signer_name='tamper' WHERE id=1")
        self.assert_rejected("DELETE FROM signed_copy WHERE id=1")
        self.assert_rejected("UPDATE inspection_revision SET findings='tamper' WHERE id=1")
        original = self.db.execute(
            "SELECT content_digest FROM inspection_revision WHERE id=1"
        ).fetchone()[0]
        signed = self.db.execute("SELECT content_digest FROM signed_copy WHERE id=1").fetchone()[0]
        self.assertEqual(original, signed)
        self.assert_rejected(
            "INSERT INTO inspection_revision_edition(revision_id,edition_id) VALUES(1,3)"
        )
        self.assert_rejected("DELETE FROM inspection_revision_edition WHERE revision_id=1")
        self.assert_rejected(
            "INSERT INTO signed_copy(revision_id,signer_name,evidence_ref,content_digest) VALUES(1,'X','TEST','tampered')"
        )

    def test_14_duplicate_submission_rejected_and_receipt_protected(self):
        self.assert_rejected(
            "INSERT INTO submission(revision_id,submission_key,payload_digest,authority_outcome) VALUES(1,'demo-hb024-001','another','valid')"
        )
        self.assert_rejected("UPDATE submission SET receipt_ref='changed' WHERE id=1")

    def test_15_revision_lineage(self):
        self.assert_rejected(
            "INSERT INTO inspection_revision_parent(revision_id,parent_revision_id) VALUES(1,2)"
        )
        self.assert_rejected(
            "INSERT INTO inspection_revision_parent(revision_id,parent_revision_id) VALUES(1,1)"
        )

    def test_16_disclosure_release_immutable_and_masked(self):
        self.assert_rejected("UPDATE metric_snapshot SET metric_value=999 WHERE id=1")
        self.assert_rejected("DELETE FROM metric_snapshot WHERE id=1")
        self.assert_rejected(
            "INSERT INTO metric_snapshot(period_start,period_end,metric_name,metric_value,disclosure_status) VALUES('2027-01-01','2027-02-01','private',1,'withheld')"
        )
        self.assertIsNone(
            self.db.execute("SELECT metric_value FROM metric_snapshot WHERE id=2").fetchone()[0]
        )

    def test_17_idempotent_initialisation_and_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nexus.sqlite3"
            connection = initialise(path)
            n = connection.execute("SELECT COUNT(*) FROM professional").fetchone()[0]
            connection.execute(
                "INSERT INTO project(title,status) VALUES('Persistence test','active')"
            )
            connection.commit()
            connection.close()
            connection = initialise(path)
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM professional").fetchone()[0], n
            )
            self.assertIsNotNone(
                connection.execute(
                    "SELECT id FROM project WHERE title='Persistence test'"
                ).fetchone()
            )
            connection.close()

    def test_18_atomic_rollback(self):
        self.db.commit()
        with self.assertRaises(RuntimeError):
            with transaction(self.db, immediate=True):
                self.db.execute(
                    "INSERT INTO project(title,status) VALUES('Rollback test','active')"
                )
                raise RuntimeError("Simulated operation failure")
        self.assertIsNone(
            self.db.execute("SELECT id FROM project WHERE title='Rollback test'").fetchone()
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
