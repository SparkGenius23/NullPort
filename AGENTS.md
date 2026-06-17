# Agent Guide

This is the active implementation repo for Access Automation Platform.

## What You Are Working On

Access Automation Platform executes approved access requests in non-connected
applications and records verifiable evidence. The current POC is centered on a
Windows Payroll Management App demo operated by `payroll-bot-01`.

Do not reposition this as an approval engine or SailPoint replacement. It is an
execution and evidence layer.

## Current End-To-End Flow

```text
ServiceNow incident + payroll-request.xlsx
  -> backend ServiceNow intake
  -> ServiceNowTicket events
  -> AutomationJob
  -> payroll-bot-01 claims job
  -> Windows desktop sidecar drives Payroll Management App
  -> evidence screenshots uploaded
  -> AutomationResult
  -> ServiceNow writeback
  -> dashboard trace
```

## Important Commands

Run full local stack:

```bash
docker compose up --build
```

Backend tests:

```bash
docker compose up -d postgres
cd backend
. .venv/bin/activate
pytest
```

Frontend build:

```bash
cd frontend
pnpm build
```

Docs HTML sanity check:

```bash
xmllint --html --noout docs/ARCHITECTURE.html
```

Git status:

```bash
git status --short
```

## Source Map

Backend:

- `backend/app/db/models.py`: durable tables.
- `backend/app/services/servicenow.py`: ServiceNow sync, attachment parsing,
  ticket-to-job creation, writeback.
- `backend/app/services/jobs.py`: job creation, claim filtering, completion,
  retry/escalation behavior.
- `backend/app/services/agents.py`: bot registration and heartbeat.
- `backend/app/services/evidence.py`: artifact upload and checksums.
- `backend/app/workers/service_now_worker.py`: intake loop.
- `backend/app/workers/service_now_writeback_worker.py`: writeback loop.

Frontend:

- `frontend/src/App.tsx`: dashboard tabs, dialogs, ticket/job/bot views.
- `frontend/src/api.ts`: API client and shared frontend types.
- `frontend/src/styles.css`: shadcn/Tailwind theme.

Windows runtime:

- `samples/windows-desktop/LegacyAccessAdmin/Program.cs`: Payroll Management
  App.
- `samples/windows-desktop/LegacyAccessSidecar/Program.cs`: desktop automation
  sidecar.
- `agents/windows/AccessAutomation.Agent/Program.cs`: polling bot.
- `scripts/windows/run-desktop-mvp.ps1`: Windows demo runner.

CLI:

- `scripts/servicenow_cli.py`: ServiceNow PDI helper, payroll ticket creation,
  safe cleanup.

Docs:

- `docs/ARCHITECTURE.md` and `.html`: stakeholder architecture.
- `docs/SETUP.md` and `.html`: setup guide.
- `docs/IMPLEMENTATION_DECISIONS.md` and `.html`: engineering decisions.

## Conventions

- Use "bot" in user-facing UI and docs.
- Keep `AutomationAgent` internally unless a migration is explicitly requested.
- Use "Payroll Management App" for the target desktop app.
- Use "Windows desktop runtime" in stakeholder docs instead of naming internal
  automation libraries.
- Keep root and app-owned ServiceNow CLI scripts in sync if both are edited.
- Do not print `.env` secrets.
- Keep docs in Markdown and HTML pairs when editing the core docs.

## Backend Rules

- Keep API handlers thin; put state transitions in `app/services`.
- Prefer integration tests through FastAPI routes and real SQLAlchemy sessions.
- Test ServiceNow HTTP behavior with `respx`.
- Keep claim filtering server-side. Bots should not receive random jobs and
  reject them client-side.
- Bot completion should store DB results/evidence only. ServiceNow writeback
  should remain separate.
- Preserve safety semantics:
  - grant technical errors may retry;
  - remove technical errors escalate rather than blind retry.

## Frontend Rules

- Current UI stack is React, TanStack Query, shadcn/ui with Base UI primitives,
  Tailwind v4, and Sonner.
- Keep the interface compact and operational.
- Avoid landing-page treatment. This is a control plane.
- Do not reintroduce dark mode unless the user asks.
- Job and application rows open dialogs.
- Evidence screenshots should remain visible in the job dialog.
- Health should poll `/api/v1/health`.

## Windows Demo Rules

- The Windows runner should build from `Z:\access-automation-platform`, copy
  outputs to local temp, then run from local temp.
- Evidence lives at `Z:\evidence`.
- The sidecar should attach to an existing Payroll Management App if one is
  already running, or launch it.
- Each recipe should start with an idempotent preamble:
  - ensure app running;
  - ensure logged in;
  - open employee list.
- Payroll demo data uses CSV:
  - `payroll-users.seed.csv` is reset source;
  - `payroll-users.csv` is mutable runtime state.

## Known Good Demo Scenarios

| Scenario | Employee | Action | Role |
| --- | --- | --- | --- |
| `standard-grant` | `E1007` | grant | Payroll Viewer |
| `standard-remove` | `E1008` | remove | Payroll Viewer |
| `elevated-admin-grant` | `E1018` | grant | Payroll Admin |
| `disable-account` | `E1010` | disable | account |

CLI:

```bash
scripts/servicenow_cli.py create-payroll-ticket --scenario standard-grant
```

## Current Gaps

- No full production recipe catalog yet.
- No Slack integration yet.
- No Vault or WORM storage integration yet.
- No production packaging for Windows bot yet.
- Real client app onboarding is not validated by this POC.

