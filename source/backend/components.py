"""Composition root: the component architecture of Figure 13 in executable form.

This is the only module that names concrete classes together. One Nexus object
is assembled per request around that request's database connection.
"""
from __future__ import annotations

from .assignments import SpecialistCoordination
from .contracts import BUSINESS_INTERFACES, EXTERNAL_INTERFACES, SYSTEM_INTERFACES
from .external import CertificationRegistry, ClientAuthorisationList, HRSystem, ProjectSystem
from .identity import IdentityAuthority
from .inspections import InspectionEvidence
from .knowledge import KnowledgeGovernance
from .reporting import ReuseReporting


class Nexus:
    def __init__(self, db):
        self.external = (HRSystem(db), ProjectSystem(db), ClientAuthorisationList(db),
                         CertificationRegistry(db))
        hr, projects, clients, registry = self.external
        self.authority = IdentityAuthority(db, hr, projects, clients)
        self.knowledge = KnowledgeGovernance(db, self.authority)
        self.specialists = SpecialistCoordination(db, self.authority, registry, self.knowledge)
        self.inspections = InspectionEvidence(db, self.authority, self.knowledge, self.specialists)
        self.reporting = ReuseReporting(db, self.authority, self.knowledge, self.specialists,
                                        self.inspections)
        #: REST path segment -> system interface used by the web client.
        self.services = {
            "knowledge": self.knowledge, "assignments": self.specialists,
            "inspections": self.inspections, "authority": self.authority,
            "reporting": self.reporting,
        }

    def architecture(self) -> dict:
        """Describe the running assembly by inspecting the objects themselves."""
        def realised(obj, interfaces):
            return [i.__name__ for i in interfaces if isinstance(obj, i)]

        every = BUSINESS_INTERFACES + EXTERNAL_INTERFACES
        components = []
        for path, component in self.services.items():
            uses = sorted({name for value in vars(component).values()
                           for name in realised(value, every)})
            components.append({
                "component": type(component).__name__, "path": "/api/" + path,
                "business_interface": realised(component, BUSINESS_INTERFACES)[0],
                "system_interface": realised(component, SYSTEM_INTERFACES)[0],
                "uses": uses, "operations": component.operations})
        return {"components": components, "external_services": [
            {"service": type(e).__name__, "interface": realised(e, EXTERNAL_INTERFACES)[0]}
            for e in self.external]}
