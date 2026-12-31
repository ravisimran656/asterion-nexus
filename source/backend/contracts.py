"""Component contracts of Asterion Nexus.

Each class below is one interface from the design report:
  * Table 4 - five business interfaces and five system interfaces
  * Table 5 - four external interfaces to simulated corporate services

Components depend on these abstractions only. Concrete classes are selected in
components.py, so a simulated service can be replaced without editing a component.
Operation names use the camelCase spelling of the UML models.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime

from .common import check


# --------------------------------------------------------------------------
# External interfaces (Table 5)
# --------------------------------------------------------------------------
class IHRSource(ABC):
    @abstractmethod
    def getEmployment(self, professionalId: int):
        """Return (Professional, [affiliation rows])."""


class IProjectSource(ABC):
    @abstractmethod
    def getMembership(self, professionalId: int, projectId: int) -> list[dict]:
        """Return the memberships recorded by the project system."""


class IClientSource(ABC):
    @abstractmethod
    def getAuthorisation(self, professionalId: int, projectId: int) -> list[dict]:
        """Return source records that confirm, restrict or dispute access."""


class IQualificationSource(ABC):
    @abstractmethod
    def getQualifications(self, professionalId: int | None = None) -> list[dict]:
        """Return certifications held by one professional, or by everyone."""


# --------------------------------------------------------------------------
# Business interfaces (Table 4): domain behaviour used by other components
# --------------------------------------------------------------------------
class IAuthorityPolicy(ABC):
    @abstractmethod
    def checkPermission(self, professionalId: int, projectId: int, scope: str = "read") -> bool:
        """Is the professional authorised for this scope right now?"""

    @abstractmethod
    def evaluateAuthority(self, professionalId: int, projectId: int, at: datetime,
                          scope: str) -> dict:
        """Return {'current': bool, 'historical': bool} for a past moment."""

    @abstractmethod
    def authorisedProjects(self, professionalId: int, scope: str = "read") -> list[dict]:
        """Projects the professional may use."""

    @abstractmethod
    def isResourceVisible(self, professionalId: int, resource: dict,
                          forReuse: bool = False) -> bool:
        """Apply client and project access restrictions to a resource."""

    @abstractmethod
    def isAudienceAuthorised(self, role: str, projectId: int) -> bool:
        """May every holder of this role see the project's figures?"""

    def requirePermission(self, user: dict, projectId: int, scope: str = "read") -> None:
        """Raise 403 unless checkPermission() allows the operation."""
        check(self.checkPermission(user["id"], projectId, scope),
              "Project access is denied or has expired", 403)


class IKnowledgeGovernance(ABC):
    @abstractmethod
    def publishEdition(self, editionId: int, stewardId: int) -> None: ...

    @abstractmethod
    def withdrawContribution(self, contributionId: int) -> None: ...

    @abstractmethod
    def permittedResources(self, professionalId: int, forReuse: bool = False) -> list[dict]: ...

    @abstractmethod
    def reusableResource(self, professionalId: int, resourceId: int) -> dict: ...

    @abstractmethod
    def openResource(self, user: dict, resourceId: int) -> tuple[dict, dict]: ...

    @abstractmethod
    def getEdition(self, editionId: int) -> dict: ...

    @abstractmethod
    def wasAdopted(self, projectId: int, editionId: int) -> bool: ...

    @abstractmethod
    def isGuidanceInEffect(self, projectId: int, editionId: int, at: datetime) -> bool: ...

    @abstractmethod
    def currentSuccessors(self, projectId: int, editionIds: list[int], at: datetime) -> list[int]: ...

    @abstractmethod
    def adoptedEditions(self, projectIds: set[int]) -> list[dict]: ...

    @abstractmethod
    def recordDecision(self, projectId: int, professionalId: int, kind: str, reason: str,
                       **links) -> int: ...

    @abstractmethod
    def getKnowledgeFacts(self, projectId: int, start: datetime, end: datetime) -> list[int]: ...


class ISpecialistCoordination(ABC):
    @abstractmethod
    def holdSlot(self, assignmentId: int) -> int: ...

    @abstractmethod
    def confirmedAssignments(self, projectIds: set[int]) -> list[dict]: ...

    @abstractmethod
    def assignmentSummaries(self, projectIds: set[int]) -> list[dict]: ...

    @abstractmethod
    def getAllocationFacts(self, projectId: int, start: datetime, end: datetime) -> list[int]: ...


class IInspectionEvidence(ABC):
    @abstractmethod
    def reconcile(self, recordId: int, revisionIds: list[int], findings: str,
                  professionalId: int) -> tuple[int, str]: ...

    @abstractmethod
    def inspectionSummaries(self, projectIds: set[int]) -> list[dict]: ...

    @abstractmethod
    def getInspectionFacts(self, projectId: int, start: datetime, end: datetime) -> list[int]: ...


class IReuseMetrics(ABC):
    @abstractmethod
    def calculateSnapshot(self, projectId: int, metric: str, start: datetime, end: datetime,
                          audience: str, professionalId: int) -> int: ...

    @abstractmethod
    def assessDisclosure(self, snapshotId: int, audience: str) -> bool: ...

    @abstractmethod
    def releaseSnapshot(self, snapshotId: int) -> None: ...

    @abstractmethod
    def withholdSnapshot(self, snapshotId: int) -> None: ...

    @abstractmethod
    def getReleasedMetrics(self, professionalId: int, audience: str) -> list[dict]: ...


# --------------------------------------------------------------------------
# System interfaces (Table 4): stakeholder workflows used by the web client
# --------------------------------------------------------------------------
class ISystemService(ABC):
    """Behaviour shared by the five services that the REST adapter exposes."""

    #: REST operation key -> name of the method that implements it.
    operations: dict[str, str] = {}

    @abstractmethod
    def describe(self, user: dict) -> dict:
        """Records and actions that this user may see."""

    def execute(self, user: dict, operation: str, body: dict) -> dict:
        """Dispatch POST /api/{component}/{operation} to its method."""
        method = self.operations.get(operation)
        check(method is not None, "Unknown operation", 404)
        return getattr(self, method)(user, body)


class IGovernanceService(ISystemService):
    @abstractmethod
    def requestWithdrawal(self, user: dict, body: dict) -> dict: ...


class IAssignmentService(ISystemService):
    @abstractmethod
    def replaceProfessional(self, user: dict, body: dict) -> dict: ...


class IInspectionService(ISystemService):
    @abstractmethod
    def syncInspection(self, user: dict, body: dict) -> dict: ...

    @abstractmethod
    def consolidateFindings(self, user: dict, body: dict) -> dict: ...


class IAuthorityService(ISystemService):
    @abstractmethod
    def requestAccess(self, user: dict, body: dict) -> dict: ...


class IReportingService(ISystemService):
    @abstractmethod
    def viewDashboard(self, user: dict, body: dict) -> dict: ...

    @abstractmethod
    def overview(self, user: dict) -> dict: ...

    @abstractmethod
    def search(self, user: dict, term: str) -> dict: ...


EXTERNAL_INTERFACES = (IHRSource, IProjectSource, IClientSource, IQualificationSource)
BUSINESS_INTERFACES = (IKnowledgeGovernance, ISpecialistCoordination, IInspectionEvidence,
                       IAuthorityPolicy, IReuseMetrics)
SYSTEM_INTERFACES = (IGovernanceService, IAssignmentService, IInspectionService,
                     IAuthorityService, IReportingService)
