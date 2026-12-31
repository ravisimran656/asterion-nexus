# REST interface

All bodies are JSON. `POST /api/login` returns a token; send it as `Authorization: Bearer <token>`.

| Method and path | Purpose |
|---|---|
| GET /api/health | Readiness check |
| GET /api/demo-users | Fictional demonstration identities |
| POST /api/login, POST /api/logout | Start and end a session |
| GET /api/me | Current identity |
| GET /api/components | Components, interfaces and dependencies of the running assembly |
| GET /api/dashboard | Overview; directors receive released figures only |
| GET /api/search?q= | Visibility-filtered resources and experts |
| GET /api/{component} | Records and permitted actions, with field descriptions |
| POST /api/{component}/{operation} | Run one operation in one transaction |

| Component path | System interface | Operations |
|---|---|---|
| knowledge | IGovernanceService | contribute, ownership, withdraw, correct, review, resolve-reviews, publish, variant, approve-variant, adopt, impact, exception, history |
| assignments | IAssignmentService | request, hold, accept, confirm, replace |
| inspections | IInspectionService | create, sync, reconcile, review, signed-copy |
| authority | IAuthorityService | check, request-access, decide-access, grant, revoke, resolve-source, restrict |
| reporting | IReportingService | open, reuse, release |

A successful operation returns `{"message": ..., "data": ...}`. Errors return `{"error": ...}` with
400 invalid input, 401 no session, 403 forbidden, 404 unknown, 409 business rule conflict,
413 too large, 415 not JSON, 429 too many sign-in failures, or 500/503 server fault.
