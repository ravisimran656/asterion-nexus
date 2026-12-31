# Asterion Nexus

A component-based mobile web application for engineering knowledge governance, specialist coordination, inspection evidence, identity and authority, and controlled reporting.

## Start

Requirements: Python 3.11+ with standard-library SQLite support. No external runtime packages.

```sh
python3 -m backend.server --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. The service creates a SQLite database with synthetic data on first run. The sign-in screen lists fictional roles; the shared **demo-only** password is `NexusDemo2026!`. Never use these credentials, the synthetic identity source, or demo data in a production installation.

## Architecture

- `model/`: retained domain types, relational schema, constraints and demo seed.
- `backend/`: HTTP boundary, authentication, identity policy and domain services.
- `frontend/`: responsive REST client and inspection draft workflow.
- `tests/`: reproducible integration and browser checks.
- `docs/`: model and implementation documentation.

Run the API and storage tests using the instructions in the test files. The local database is deliberately excluded from source control. Client and API use the same origin.

## Deployment

The supplied Dockerfile runs the same HTTP application as the local environment. Hosted instances must bind to 0.0.0.0 and use a persistent writable SQLite volume if preserving data across restarts. Demo credentials are intentionally public; do not put private data into a demonstration instance.

External HR, project, client and qualification sources are represented by fictional simulated records. This is an assessment demonstration, not a certified engineering or enterprise identity system.

## Verification commands

```sh
python3 -m unittest model.test_model -v
python3 -m unittest backend.test_api -v
python3 -m unittest discover -s tests -p 'test_*.py' -v
node --check frontend/app.js
```

For rendered viewport checks, install Playwright and its Chromium dependency in the development environment, start a fresh server, then run `node tests/responsive.mjs`. This generates a result for nine requested widths and screenshots at 390 and 1440 px. A blocked run is recorded in the evidence folder rather than being described as a pass.

Model traceability and the independent audit are in `docs/`; verification outputs are in `evidence/`. The project uses sample typed attestations only, not independently authenticated or legally accredited digital signatures. The disclosure policy is intentionally conservative and is not formal differential privacy. The offline feature supports drafts in an already loaded inspection workspace; it does not guarantee a cold-start offline reload. Before production, replace demo auth, use HTTPS, conduct a full security and accessibility audit, configure durable storage, and implement enterprise integrations.

The supplied Render blueprint is a deployment option, not evidence that hosting has been completed. A free instance may lose local SQLite state on redeployment; use persistent storage if required.
