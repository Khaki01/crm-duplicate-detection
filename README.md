# CRM duplicate detection

A CRM module that accepts applications, detects duplicate deals and merges them — with a
React dashboard to run the `mock.json` scenarios, inspect every decision and resolve
cases that need a person.

**Design, rules and schema changes:** [docs/design.md](docs/design.md) ·
**Original task:** [docs/task.md](docs/task.md)

## Start

```bash
docker-compose up
```

| What | URL |
| --- | --- |
| Dashboard | http://localhost:3000 |
| API | http://localhost:8000/api |
| API docs (OpenAPI) | http://localhost:8000/docs |
| PostgreSQL | `localhost:5433`, user/password/db `crm` |

Migrations run automatically when the backend starts. The scenarios from `mock.json` are
available immediately: every run imports a fresh copy of `initial_state` (original IDs
preserved) into its own workspace, so runs never affect each other and stay inspectable.
Ports can be changed with `WEB_PORT`, `API_PORT` and `DB_PORT`.

## Running scenarios

On the dashboard:

- **Run all** processes the 18 requests in order; progress is shown live.
- **Run** next to a scenario runs only that request. A repeated delivery (the last
  scenario) automatically runs its original delivery first.
- **Custom request** accepts one body or an array of bodies in the `body` format.

Click a result row to see the original request, the matches, why the primary deal was
chosen, the field/contact/document merge report and the data before and after. Review
cases are resolved from that page. **Run history** lists all runs, persisted in PostgreSQL.

The same logic is available over HTTP:

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/api/scenarios` | Scenarios from `mock.json` |
| `POST` | `/api/runs` | Start a run: `{"mode": "ALL"}`, `{"mode": "SCENARIO", "scenario_index": 15}` or `{"mode": "CUSTOM", "requests": [...]}` |
| `GET` | `/api/runs`, `/api/runs/{id}` | History, status, summary and results |
| `GET` | `/api/runs/{id}/items/{item_id}` | Full decision record of one request |
| `POST` | `/api/workspaces/{ws}/applications` | Process one application synchronously |
| `GET` | `/api/workspaces/{ws}/deals[/{id}]` | Deals with contacts, documents and history |
| `GET` | `/api/workspaces/{ws}/review-cases[/{id}]` | Review queue and side-by-side comparison |
| `POST` | `/api/workspaces/{ws}/review-cases/{id}/merge` · `/distinct` | Resolve a case |

## Checks and tests

Prerequisites: Docker, [uv](https://docs.astral.sh/uv/) and Node.js 22.12+ (24 LTS recommended).

```bash
make check   # ruff (lint + format), mypy --strict, eslint, prettier, tsc
make test    # pytest (starts the compose PostgreSQL) and vitest
```

Or directly:

```bash
cd backend  && uv sync && uv run ruff check . && uv run ruff format --check . && uv run mypy app tests
docker compose up -d --wait db && uv run pytest   # in backend/
cd frontend && npm ci && npm run lint && npm run format:check && npm run typecheck && npm test
```

Backend integration tests run against real PostgreSQL (`crm_test`, created by the compose
database; override with `CRM_TEST_DATABASE_URL`). The test fixture refuses any database
whose name does not end with `_test`.

## GitLab CI/CD

`.gitlab-ci.yml` runs `check` (lint, format, types) → `test` (pytest with a PostgreSQL
service, vitest) → `build` (backend and frontend images). The build jobs `need` every
check and test job, so a single failure stops the pipeline before any image is built.

Prerequisites for the pipeline:

- A runner with the Docker executor in **privileged** mode (the build jobs use
  `docker:27-dind`) and access to Docker Hub for `python`, `node`, `postgres` and `nginx` images.
- Optional: the GitLab Container Registry. When enabled, images are tagged
  `$CI_REGISTRY_IMAGE/{backend,frontend}:$CI_COMMIT_SHORT_SHA` and pushed from the default
  branch; without it the images are built (verifying the Dockerfiles) but not pushed.

## Layout

```text
backend/    FastAPI app: app/domain (pure rules), app/services, app/api, migrations, tests
frontend/   React + TypeScript SPA (Vite, TanStack Query)
schemas/    Revised deal and contact JSON Schemas (the API contract)
docs/       Design notes and the original task
mock.json   Initial CRM state and scenarios
```
