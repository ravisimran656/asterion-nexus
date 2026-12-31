# Asterion Nexus

A component-based mobile web application for engineering knowledge governance, specialist
coordination, inspection evidence, identity and authority, and disclosure-controlled reporting.

## Run

Python 3.11 or later is the only requirement. There are no runtime packages to install.

```sh
python3 -m backend.server --host 127.0.0.1 --port 8000
```

Or in a container:

```sh
docker compose up --build
```

Open http://127.0.0.1:8000 and choose a role. The accounts and the shared password
`NexusDemo2026!` are fictional and public by design. Do not store real data in a demonstration
instance.

## Structure

| Path | Purpose |
|---|---|
| `model/` | 27 domain types, relational schema, constraints, triggers and demonstration data |
| `backend/contracts.py` | The 14 interfaces of the design report |
| `backend/components.py` | Composition root: connects the components of the architecture diagram |
| `backend/{knowledge,assignments,inspections,identity,reporting}.py` | Five business components |
| `backend/external.py` | Four simulated corporate services |
| `backend/server.py` | REST adapter and static file server |
| `frontend/` | Installable mobile web client with offline inspection drafts |
| `tests/` | Component, HTTP, browser and deployment tests |
| `docs/` | REST interface and model traceability |

## Test

```sh
python3 -m unittest model.test_model backend.test_api tests.test_independent tests.test_components
python3 tests/smoke.py http://127.0.0.1:8000            # any running instance
python3 tests/browser_journeys.py http://127.0.0.1:8000 # fresh instance; needs Playwright
```

## Deploy

`render.yaml` in the repository root deploys this directory to Render as one web service. Any
container host can run the `Dockerfile`; mount a volume at `/data` to keep the database. Render's
free plan has no persistent disk, so its demonstration data resets on each deployment.

## Known limits

- Signatures are typed attestations, not legally accredited electronic signatures.
- Suppression of small and overlapping totals is a demonstrable policy, not differential privacy.
- SQLite and the login throttle serve one instance. Use a shared database to scale out.
- Offline use covers inspection drafts in the browser session where the user signed in.
- Replace demonstration sign-in with an enterprise identity provider before real use.
