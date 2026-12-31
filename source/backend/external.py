"""Simulated corporate-service adapters for the CW1 external contracts.

No actual corporate integrations or personal data. The independent sources
are represented by seeded affiliation/membership/source/qualification facts.
"""
from __future__ import annotations
from datetime import datetime, timezone, timedelta
from .common import one, rows, iso
from model.entities import Professional, get_entity

def getEmployment(db,professional_id):
    """IHRSource: return typed identity and employment affiliation records."""
    return get_entity(db,Professional,professional_id), rows(db,'SELECT * FROM affiliation WHERE professional_id=?',(professional_id,))

def getMembership(db,professional_id,project_id):
    """IProjectSource: retrieve the independently recorded membership facts."""
    return rows(db,'SELECT * FROM project_membership WHERE professional_id=? AND project_id=?',(professional_id,project_id))

def getAuthorisation(db,professional_id,project_id):
    """IClientSource: retrieve source conflicts and client authorisation entries."""
    return rows(db,'SELECT s.* FROM source_record s LEFT JOIN project_membership m ON m.id=s.project_membership_id WHERE s.professional_id=? AND (m.project_id=? OR m.project_id IS NULL) ORDER BY s.received_at DESC,s.id DESC',(professional_id,project_id))

def getQualifications(db,professional_id):
    """IQualificationSource: simulated certification registry."""
    return rows(db,'SELECT * FROM qualification WHERE professional_id=?',(professional_id,))

def continuous_qualifications(db,professional,expertise,start,end):
    candidates=[]
    for q in getQualifications(db,professional):
        if q['status'] not in ('valid','active','verified'):continue
        if expertise.lower() not in q['kind'].lower() and q['kind'].lower() not in expertise.lower():continue
        expiry=iso(q['expires_on'])+(timedelta(days=1) if len(q['expires_on'])==10 else timedelta(0))
        if iso(q['valid_from'])<=start and expiry>=end:candidates.append(q)
    return candidates
