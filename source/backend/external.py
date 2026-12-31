"""Simulated corporate services (Table 5 of the design report).

Each class stands in for one existing enterprise system. The facts come from
seeded, fictional rows. No real corporate system or personal data is used.
"""
from __future__ import annotations

from model.entities import Professional, get_entity

from .common import rows
from .contracts import IClientSource, IHRSource, IProjectSource, IQualificationSource


class HRSystem(IHRSource):
    def __init__(self, db):
        self.db = db

    def getEmployment(self, professionalId):
        person = get_entity(self.db, Professional, professionalId)
        return person, rows(
            self.db, "SELECT * FROM affiliation WHERE professional_id=?", (professionalId,))


class ProjectSystem(IProjectSource):
    def __init__(self, db):
        self.db = db

    def getMembership(self, professionalId, projectId):
        return rows(
            self.db,
            "SELECT * FROM project_membership WHERE professional_id=? AND project_id=?",
            (professionalId, projectId))


class ClientAuthorisationList(IClientSource):
    def __init__(self, db):
        self.db = db

    def getAuthorisation(self, professionalId, projectId):
        return rows(
            self.db,
            "SELECT s.* FROM source_record s "
            "LEFT JOIN project_membership m ON m.id=s.project_membership_id "
            "WHERE s.professional_id=? AND (m.project_id=? OR m.project_id IS NULL) "
            "ORDER BY s.received_at DESC, s.id DESC",
            (professionalId, projectId))


class CertificationRegistry(IQualificationSource):
    def __init__(self, db):
        self.db = db

    def getQualifications(self, professionalId=None):
        return rows(
            self.db,
            "SELECT q.*, n.name AS specialist FROM qualification q "
            "JOIN professional n ON n.id=q.professional_id "
            "WHERE ? IS NULL OR q.professional_id=? ORDER BY q.id",
            (professionalId, professionalId))
