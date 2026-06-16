# Backend

FastAPI control plane for Access Automation Platform.

## Responsibilities

- Register target applications and their required runtime capabilities.
- Register automation agents and authenticate them with per-agent tokens.
- Create one-app-action jobs.
- Let agents claim jobs by capability with leases.
- Accept job events, evidence artifacts, completion, and failure.
- Store durable job/evidence/audit metadata in PostgreSQL.

## Local Run

From the repo root:

```bash
docker compose up --build
```

Backend API:

```text
http://localhost:8000/api/v1/health
```

OpenAPI:

```text
http://localhost:8000/docs
```

## Local Development Without Docker

```bash
cd backend
python -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
export AAP_DATABASE_URL='sqlite+aiosqlite:///./dev.db'
export AAP_AUTO_CREATE_DB=true
uvicorn app.main:app --reload
```

SQLite is useful for quick local API work. PostgreSQL remains the production and
compose default.

## API Flow

1. Create an application:

```bash
curl -X POST http://localhost:8000/api/v1/applications \
  -H 'Content-Type: application/json' \
  -d '{
    "app_key": "legacy_desktop_app",
    "display_name": "Legacy Desktop App",
    "runtime_type": "desktop_fla_ui",
    "required_capability": "desktop_fla_ui",
    "active_recipe": "legacy-access-admin@0.1.0"
  }'
```

2. Register an agent and save the returned token:

```bash
curl -X POST http://localhost:8000/api/v1/agents/register \
  -H 'Content-Type: application/json' \
  -d '{
    "name": "win-vm-01",
    "hostname": "win-vm-01",
    "os": "windows",
    "version": "0.1.0",
    "capabilities": ["desktop_fla_ui"]
  }'
```

3. Create a job:

```bash
curl -X POST http://localhost:8000/api/v1/jobs \
  -H 'Content-Type: application/json' \
  -d '{
    "app_key": "legacy_desktop_app",
    "action": "grant",
    "user_ref": {"employee_id": "E1001"},
    "entitlement_ref": {"role": "Payroll Viewer"},
    "source_type": "manual",
    "approval_ref": "demo"
  }'
```

4. Agent claims work:

```bash
curl -X POST http://localhost:8000/api/v1/agent/jobs/claim \
  -H "X-Agent-Token: $AGENT_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"limit": 1}'
```

