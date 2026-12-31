# REST interface and component contracts

All requests use JSON on same-origin paths. Obtain a bearer token via
`POST /api/login`, then supply `Authorization: Bearer <token>`.
The application uses fictional demo roles and SQLite; corporate services are
simulated by local records, not live integrations. Mutations are serialised
with `BEGIN IMMEDIATE` and rollback on failure.

## Transport

| Method / path | Purpose |
|---|---|
| GET /api/health | Database readiness |
| GET /api/demo-users | Public fictional assessment identities |
| POST /api/login | Username/password; returns token and principal |
| POST /api/logout | Revoke current token |
| GET /api/me | Current principal |
| GET /api/dashboard | Authorised overview (director: released metrics only) |
| GET /api/search?q=… | Visibility-filtered resource and expertise discovery |
| GET /api/{domain} | Component projections and data-driven action descriptors |
| POST /api/{domain}/{action} | Execute component operation (see below) |

Successful mutations return `{"message":"…","data":{…}}`, with 200 OK.
Errors return `{"error":"…"}` with status 400 (invalid data), 401
(authentication), 403 (forbidden), 404 (not found), 409 (invariant conflict),
413 (oversize), 415 (content type), 429 (login throttle), 500/503 (server).
Action descriptors supply exact field names, field types, choices and required
flags and are generated from authorised records. Client form hiding is not
an authorisation check; the API independently validates identity, role, scoped
grant, temporal evidence and business invariants.

## System interfaces

| Domain / implementing module | REST operation keys | Key controls |
|---|---|---|
| knowledge / knowledge.py | contribute, ownership, withdraw, correct, review, resolve-reviews, publish, variant, approve-variant, adopt, impact, exception, history | Independent review and approval, draft publication, verified section ownership, historical retention, explicit adoption and bounded exceptions |
| assignments / assignments.py | request, hold, accept, confirm, replace | Continuous certification, verified project access, interval overlap, atomic reservation, fresh acceptance and reassessment |
| inspections / inspections.py | create, sync, reconcile, review, signed-copy | Canonical idempotency key, historical/current authority, guidance assessment, typed attestation, parent lineage, restricted quarantine, reviewed reconciliation |
| authority / identity.py | check, grant, revoke, resolve-source, restrict | Verified typed identity, affiliation, membership, source conflict resolution, exact scoped grants, bounded temporary authority and client restrictions |
| reporting / reporting.py | open, reuse, release | Audit, no-reuse/withdrawal, classifications, threshold and historical-period comparison, immutable disclosure releases |

## Implementation and security notes

- Passwords are hashed with PBKDF2-HMAC-SHA256 and individual salts, and random
  session tokens are persisted only as SHA-256 hashes, with eight-hour expiry.
- Public demo credentials are intentional for assessment. They do **not**
  constitute live production identity management. Replace demonstration login
  and deploy behind TLS before using real records. Transport-layer TLS is
  provided by the hosting platform, not the local HTTP adapter.
- Login throttling is process-local, SQLite is a single-instance database, and
  there is no distributed session store or external security monitoring.
- Four external interfaces are locally simulated by `external.py`; no HR,
  registry, project or client-system credentials are required.
- A typed signer's name is a simulated client attestation, not a legally
  accredited electronic signature or remote authenticated sign-off. A hash
  binds the stored evidence and the database prevents modification.
- Withheld extracts have null metric values. The release policy suppresses
  counts below three and conservatively withholds overlapping or changed
  period totals. This is a demonstrable policy, not a formal differential-
  privacy guarantee.
- A withdrawal conservatively prevents future reuse of the entire affected
  resource until remediation, while published content and historical evidence
  remain unchanged.
