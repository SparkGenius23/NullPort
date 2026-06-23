# Access Automation Platform

Access Automation Platform is a control plane and bot runtime for executing
approved access changes in non-connected applications.

It is designed for systems that cannot be controlled through a normal
SailPoint/IGA connector, SCIM API, REST API, or vendor integration. The platform
receives approved work, routes it to a capable bot, operates the target system,
verifies the result, stores evidence, and writes status back to ServiceNow.

## What This POC Proves

The current POC demonstrates a full ticket-to-bot-to-evidence workflow:

```text
ServiceNow incident with payroll-request.xlsx or mainframe-request.xlsx
  -> ServiceNow intake worker
  -> parsed request and automation job
  -> a capable bot claims one job at a time
  -> Windows desktop UI or mainframe TN3270 target is operated
  -> before/after screenshots, terminal screens, and transcripts are uploaded
  -> dashboard shows ticket/job/bot trace
  -> ServiceNow writeback worker resolves or escalates the incident
```

This is intentionally not a generic approval system. ServiceNow, SailPoint, HR,
and access review tools remain the request, approval, and policy systems. This
platform is the execution and evidence layer.

## Core Concepts

| Concept | Meaning |
| --- | --- |
| Application | Target system to operate, for example `payroll_management`. |
| Bot | Runtime executor capable of claiming jobs and executing recipes against specific apps. |
| Recipe | Execution path such as standard grant, standard remove, elevated grant, or disable account. |
| Job | One app/action/user/entitlement unit of work. |
| Evidence | Screenshots and metadata uploaded by the bot after execution. |
| Intake worker | Syncs ServiceNow tickets, parses request attachments, and creates jobs. |
| Writeback worker | Updates ServiceNow after terminal bot results exist. |

## Repository Layout

```text
access-automation-platform/
|-- backend/                         FastAPI control plane
|   |-- app/api/                     REST API routes
|   |-- app/db/                      SQLAlchemy models/session
|   |-- app/domain/                  enums and Pydantic schemas
|   |-- app/services/                business logic
|   |-- app/workers/                 intake and writeback loops
|   `-- tests/                       integration tests
|-- frontend/                        React + TanStack Query + shadcn dashboard
|-- agents/windows/                  C# Windows bot
|-- agents/mainframe/                Python TN3270 bot
|-- samples/windows-desktop/         Payroll Management App and desktop sidecar
|-- samples/mainframe/               TK4/TK5 demo target files and seed data
|-- scripts/                         ServiceNow CLI and Windows runner
|-- contracts/                       agent/evidence JSON schemas
|-- docs/                            architecture, setup, decisions
`-- docker-compose.yml               local Postgres/backend/frontend stack
```

## Architecture

The backend is a modular FastAPI app backed by PostgreSQL. Bots pull work from a
common DB-backed queue. The server filters claims by capability, supported app,
supported recipe, and optional target bot.

```text
ServiceNow
  -> backend intake worker
  -> PostgreSQL ticket/job queues
  -> runtime bot polling over HTTP
  -> Windows desktop sidecar or TN3270 session
  -> target non-connected app
  -> evidence upload
  -> backend writeback worker
  -> ServiceNow work notes / close / escalation
```

The Windows demo uses a local sidecar so the bot can keep platform
responsibilities separate from desktop UI automation details. The mainframe demo
uses a Python bot that connects to a local TK4/TK5 Hercules TN3270 target.

## Quick Start

From this folder:

```bash
docker compose up --build
```

Open:

```text
Frontend: http://127.0.0.1:5173
Backend:  http://127.0.0.1:8000
OpenAPI:  http://127.0.0.1:8000/docs
Health:   http://127.0.0.1:8000/api/v1/health
```

The backend reads ServiceNow credentials from the root workspace `.env` or from
`AAP_SERVICENOW_*` variables.

Expected root `.env` shape:

```dotenv
SN_INSTANCE=devXXXXX.service-now.com
SN_USER=admin
SN_PASS=<password>
```

Do not commit secrets.

## Local Development

### Backend

```bash
cd backend
python -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
export AAP_DATABASE_URL='sqlite+aiosqlite:///./dev.db'
export AAP_AUTO_CREATE_DB=true
uvicorn app.main:app --reload
```

For tests, use this repo's Postgres container:

```bash
cd ..
docker compose up -d postgres
cd backend
. .venv/bin/activate
pytest
```

### Frontend

```bash
cd frontend
pnpm install
pnpm dev
```

Build check:

```bash
pnpm build
```

Headless dashboard smoke check, with screenshots written to `/tmp` by default:

```bash
cd ..
node scripts/ui_smoke_check.mjs
```

From `frontend/`, the same check is available as:

```bash
pnpm smoke:dashboard
```

The smoke check runs desktop and mobile viewport passes, validates bounded
dashboard scroll regions, writes screenshots such as
`/tmp/aap-ui-flow-trace.png`, and writes a run manifest at
`/tmp/aap-ui-smoke-manifest.json`. Override output locations with
`AAP_UI_SMOKE_SCREENSHOT_DIR` and `AAP_UI_SMOKE_MANIFEST`.
The Chrome DevTools port is selected automatically; set
`AAP_UI_SMOKE_CDP_PORT` only when you need a fixed port.

## Payroll Desktop Demo

The Windows demo target is the Payroll Management App.

Built-in scenarios:

| Scenario | Employee | Action | Role |
| --- | --- | --- | --- |
| `standard-grant` | `E1007` | grant | Payroll Viewer |
| `standard-remove` | `E1008` | remove | Payroll Viewer |
| `elevated-admin-grant` | `E1018` | grant | Payroll Admin |
| `disable-account` | `E1010` | disable | account |

The demo app data lives in:

```text
samples/windows-desktop/payroll-users.seed.csv
samples/windows-desktop/payroll-users.csv
```

The Windows VM normally maps the Linux share as `Z:\`.

Before testing new Linux-side code from Windows, sync the active repo into the
VM share:

```bash
scripts/windows/sync-to-vmshare.sh
scripts/windows/sync-to-vmshare.sh --apply
```

The first command is a dry run. The second updates
`/home/bhavesh/vmshare/access-automation-platform`, which Windows sees as
`Z:\access-automation-platform`.

Run from Windows PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File Z:\access-automation-platform\scripts\windows\run-desktop-mvp.ps1 `
  -AgentToken "<agent token>" `
  -BackendUrl "http://192.168.122.1:8000/api/v1" `
  -Continuous
```

That script:

1. Resets payroll demo data.
2. Builds the desktop app, desktop sidecar, and Windows bot.
3. Copies binaries to a local temp run directory.
4. Starts the Payroll Management App.
5. Starts the desktop sidecar.
6. Checks sidecar and backend health.
7. Starts `payroll-bot-01`.

The foreground PowerShell terminal streams the Windows bot lifecycle: heartbeat,
claim attempts, ticket and recipe context, recipe operation start/end, evidence
upload, and a final terminal summary with status, before/after state, evidence
count, and message. The desktop sidecar writes detailed operation logs to
`Z:\evidence\sidecar.stdout.log` and `Z:\evidence\sidecar.stderr.log`.

Evidence is written under `Z:\evidence` and uploaded to the backend for each
completed job.

## Mainframe TN3270 Demo

The mainframe runtime runs on Linux and does not require Windows. It uses a
Dockerized TK4/TK5 Hercules target as the local TN3270 host and a Python bot
under `agents/mainframe`. The default terminal driver is `py3270`, backed by
`s3270`; the runner builds a small Dockerized agent image with `s3270` installed
when the host does not provide it.

Register a bot token, then run:

```bash
export AAP_BACKEND_URL=http://127.0.0.1:8000/api/v1
scripts/mainframe/run-mainframe-mvp.sh --agent-token "<agent token>"
```

The bot claims jobs for:

- `mainframe_racf_demo`
- `mf_racf_grant_user`
- `mf_racf_revoke_user`

It uploads SVG terminal screen artifacts for each step plus a text transcript.
The dashboard previews those artifacts inline with previous/next navigation.

On the stock TK4 target, the default recipe edits the RAKF users table
`SYS1.SECURE.CNTL(USERS)` through TSO `EDIT`, then activates user-table changes
through the Hercules console with `/S RAKFUSER`. TK4/RACF-style ids are limited
to 8 characters, so the demo group is `PAYROLL`.

The demo runner bootstraps the disposable TK4 target by default. It resets only
the sample `ZZZ1008`/`ZZZ1009` rows, seeds `ZZZ1008/PAYROLL` for the revoke
scenario, and does not delete or modify ServiceNow incidents. Set
`AAP_MAINFRAME_BOOTSTRAP_DEMO=0` to skip that target setup.

The older RACF-style command templates (`LISTUSER`, `CONNECT`, `REMOVE`) remain
available only by setting `AAP_MAINFRAME_RECIPE_MODE=commands`; on stock TK4
those commands are treated as placeholders and escalate instead of reporting a
false success.

Back-to-back demo run:

```bash
AGENT_NAME=mainframe-bot-01
AGENT_TOKEN="<agent token>"

scripts/servicenow_cli.py create-mainframe-ticket \
  --scenario revoke-group \
  --target-bot "$AGENT_NAME" \
  --attachment-format xlsx
scripts/servicenow_cli.py create-mainframe-ticket \
  --scenario grant-group \
  --target-bot "$AGENT_NAME" \
  --attachment-format xlsx

curl -sS -X POST http://127.0.0.1:8000/api/v1/servicenow/intake/sync | python3 -m json.tool

scripts/mainframe/run-mainframe-mvp.sh \
  --agent-token "$AGENT_TOKEN" \
  --agent-name "$AGENT_NAME" \
  --backend-url http://127.0.0.1:8000/api/v1 \
  --max-jobs 2
```

Then write back each newly completed job by ID:

```bash
curl -sS -X POST "http://127.0.0.1:8000/api/v1/servicenow/writeback/run?job_id=<job-id>" | python3 -m json.tool
```

This project intentionally keeps mainframe jobs in the same `bot_job_queue` as
Windows jobs. Bot capability, supported app, supported recipe, optional
`target_bot`, and the one-active-job claim rule determine what each bot can
claim. There is no separate physical mainframe queue in the MVP.

## ServiceNow CLI

Use the CLI to create valid demo incidents from the payroll seed CSV:

```bash
scripts/servicenow_cli.py suggest-payroll-tickets
scripts/servicenow_cli.py create-payroll-ticket --scenario standard-grant
scripts/servicenow_cli.py create-payroll-ticket --scenario standard-remove
scripts/servicenow_cli.py create-payroll-ticket --scenario elevated-admin-grant
scripts/servicenow_cli.py create-payroll-ticket --scenario disable-account
```

Create mainframe/TN3270 demo incidents:

```bash
scripts/servicenow_cli.py suggest-mainframe-tickets
scripts/servicenow_cli.py create-mainframe-ticket --scenario grant-group
scripts/servicenow_cli.py create-mainframe-ticket --scenario revoke-group
```

By default, `create-payroll-ticket` uploads `payroll-request.xlsx`. The backend
prefers supported attachments and falls back to structured ticket text only when
no supported attachment is available.

If a slow ServiceNow PDI call creates an incident but times out before attachment
upload, repair it without creating a duplicate:

```bash
scripts/servicenow_cli.py repair-payroll-attachment INC0010037
```

Clean demo incidents from ServiceNow:

```bash
scripts/servicenow_cli.py delete-poc-incidents --yes
scripts/servicenow_cli.py delete-poc-incidents --scope mainframe --yes
scripts/servicenow_cli.py delete-poc-incidents --scope all --yes
```

The delete command defaults to payroll incidents for backwards compatibility.
Use `--scope mainframe` or `--scope all` when cleaning up mainframe demo
incidents too.

## Dashboard

The dashboard shows:

- ServiceNow connection and queue status.
- Incoming ServiceNow work first, with closed/escalated/parse_failed history hidden unless `All` is selected.
- Overview metrics show incoming ticket count first, with total ServiceNow history as secondary context.
- Safe ServiceNow connectivity test.
- Synced ServiceNow tickets and parsed request rows.
- Flow Trace for one end-to-end request across ticket, job, evidence, writeback, and Slack notification state.
- Created automation jobs.
- Bot status, supported apps, supported recipes, and matching queue.
- Job timelines and inline evidence screenshot/transcript carousel.

Primary tabs:

- `ServiceNow`
- `Flow Trace`
- `Queues & Workers`
- `Applications`
- `Jobs`
- `Bots`
- `Slack`

## Slack Intake

Slack has two deterministic request paths:

- `/aap request` opens the guided form. The requester chooses a supported access
  option, enters the target user, and supplies a business reason.
- `/aap request excel` opens an upload modal for one `.xlsx` or `.csv` request
  file. The MVP accepts one request row per file.

Simple workbook columns:

```csv
app,user,action,role,reason
payroll_management,E1007,grant,Payroll Viewer,Quarterly payroll report
payroll_management,E1008,remove,Payroll Viewer,Role no longer needed
payroll_management,E1010,disable,account,Termination request
```

Optional columns are `email` and `target_bot`. Slack always shows a confirmation
preview before creating the ServiceNow ticket; Slack does not create jobs
directly. A CSV template that opens cleanly in Excel is available at
[docs/examples/slack-access-request-template.csv](docs/examples/slack-access-request-template.csv).

## API Highlights

ServiceNow:

```text
GET  /api/v1/servicenow/connection
POST /api/v1/servicenow/connection/test
POST /api/v1/servicenow/intake/sync
POST /api/v1/servicenow/writeback/run
GET  /api/v1/servicenow/tickets
GET  /api/v1/servicenow/tickets/{ticket_id}/events
```

Slack:

```text
GET  /api/v1/slack/status
GET  /api/v1/slack/access-requests
GET  /api/v1/slack/outbox
GET  /api/v1/slack/ticket-threads
```

Flow trace:

```text
GET  /api/v1/flow-traces/by-ticket/{number}
GET  /api/v1/flow-traces/by-job/{job_id}
GET  /api/v1/flow-traces/by-slack-request/{request_id}
```

These endpoints assemble one backend-owned request trace from the existing
ServiceNow, Slack, job, evidence, and writeback records.

Bots and jobs:

```text
POST /api/v1/agents/register
POST /api/v1/agent/heartbeat
POST /api/v1/agent/jobs/claim
POST /api/v1/agent/jobs/{job_id}/events
POST /api/v1/agent/jobs/{job_id}/evidence
POST /api/v1/agent/jobs/{job_id}/complete
POST /api/v1/agent/jobs/{job_id}/fail
GET  /api/v1/jobs/{job_id}/evidence/{artifact_id}/content
```

## Safety Model

- Bots only claim jobs matching their registered capability, app support,
  recipe support, and optional target bot.
- Grant jobs can retry after technical errors.
- Remove jobs do not blindly retry after technical errors; they escalate because
  the target system may have partially changed.
- Bot completion persists locally first.
- ServiceNow writeback is separate so slow upstream API calls do not block bot
  execution.
- Evidence artifacts are checksummed and linked to job results.

## Documentation

Read in this order:

1. [Architecture](docs/ARCHITECTURE.md)
2. [Setup](docs/SETUP.md)
3. [Implementation Decisions](docs/IMPLEMENTATION_DECISIONS.md)
4. [Slack Integration Plan](docs/SLACK_INTEGRATION_PLAN.md)
5. [Windows Agent Next Phase Plan](docs/WINDOWS_AGENT_NEXT_PHASE_PLAN.md)

Stakeholder-friendly HTML versions are kept beside the Markdown docs.

## Current Limitations

- Payroll Management App is a controlled demo target, not a real vendor system.
- Runtime/recipe metadata is still mostly code/config, not a full recipe catalog.
- Evidence storage is local for the POC.
- ServiceNow writeback currently targets incident-style fields.
- Slack MVP is implemented for live feed, `/aap` commands, structured form
  intake, and one-row Excel/CSV intake; live workspace testing still requires
  Slack app credentials.
- Vault, WORM audit storage, and production packaging are future slices.
- Real client apps require onboarding validation before automation can be
  claimed.
