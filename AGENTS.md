# Agent Guide

This is the active implementation repo for Access Automation Platform.

## What You Are Working On

Access Automation Platform executes approved access requests in non-connected
applications and records verifiable evidence. The current POC has two working
runtimes: a Windows Payroll Management App demo operated by `payroll-bot-01`
and a Linux mainframe TN3270 demo operated by `mainframe-bot-01`.

Do not reposition this as an approval engine or SailPoint replacement. It is an
execution and evidence layer.

## Current End-To-End Flow

```text
ServiceNow incident + payroll-request.xlsx or mainframe-request.xlsx
  -> backend ServiceNow intake
  -> ServiceNowTicket events
  -> AutomationJob
  -> matching bot claims one job at a time
  -> Windows sidecar or mainframe TN3270 driver operates target app
  -> evidence screenshots, terminal SVGs, and transcripts uploaded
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

Mainframe runtime:

- `agents/mainframe/agent.py`: Python TN3270 polling bot.
- `samples/mainframe/mainframe-users.seed.csv`: mainframe ticket seed data.
- `samples/mainframe/docker-compose.tk4.yml`: local Hercules TK4/TK5 target.
- `scripts/mainframe/run-mainframe-mvp.sh`: Linux demo runner.

CLI:

- `scripts/servicenow_cli.py`: ServiceNow PDI helper, payroll ticket creation,
  safe cleanup.

Docs:

- `docs/ARCHITECTURE.md` and `.html`: stakeholder architecture.
- `docs/SETUP.md` and `.html`: setup guide.
- `docs/IMPLEMENTATION_DECISIONS.md` and `.html`: engineering decisions.
- `docs/SLACK_INTEGRATION_PLAN.md` and `.html`: Slack live feed, `/aap`
  commands, structured intake, and ServiceNow handoff.

## Conventions

- Use "bot" in user-facing UI and docs.
- Keep `AutomationAgent` internally unless a migration is explicitly requested.
- Count/display Bots as live runtime executors only. Backend workers,
  Slack/socket/outbox processes, sidecars, and stale historical Agent rows are
  not active Bots in the dashboard.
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

- Before asking the user to run Windows-side tests, refresh the VM share from
  Linux with `scripts/windows/sync-to-vmshare.sh --apply` unless the change is
  already present under `/home/bhavesh/vmshare/access-automation-platform`.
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

## Mainframe Demo Rules

- Mainframe work uses the existing ServiceNow intake/writeback queues and
  shared `bot_job_queue`; do not add a separate physical queue unless the user
  explicitly asks.
- Runtime type and capability are `mainframe_3270`.
- Demo app key is `mainframe_racf_demo`.
- Demo bot is `mainframe-bot-01`.
- First recipe keys are `mf_racf_grant_user` and `mf_racf_revoke_user`.
- Terminal evidence should be uploaded for every step as ordered SVG artifacts,
  plus a `text/plain` transcript artifact.
- Default local terminal driver is `py3270` backed by `s3270`; `tnz` is allowed
  as an alternate driver but did not work reliably against the stock TK4
  Hercules console during the local spike.
- Treat TK4/TK5 as a local TN3270 demo target, not as licensed production z/OS
  or real client RACF.
- Stock TK4 uses RAKF tables, not RACF TSO commands. The default mainframe
  recipe edits `SYS1.SECURE.CNTL(USERS)` with TSO `EDIT` as HERC01 and activates
  with `/S RAKFUSER` through the Hercules console.
- TK4/RACF ids are limited to 8 characters. Use the demo group `PAYROLL`, not
  longer sample names such as `PAYROLLGRP`.
- The demo runner sets `AAP_MAINFRAME_BOOTSTRAP_DEMO=1` by default and resets
  only the disposable `ZZZ1008`/`ZZZ1009` TK4 rows before processing a job.
- `127.0.0.1:3270` is TN3270, not HTTP. Use `py3270`/`s3270` or another 3270
  terminal client; the browser UI is the Hercules console on `127.0.0.1:8038`.
- At the TK4 TSO Applications menu, press `PF3` to reach `READY`; pressing
  Enter selects RFE and can put automation in the wrong application.
- TSO can pause at `***`; clear held output before typing the next command.
- RAKF masks password fields after activation, so verify rows by stable
  user/group key, not full row text.
- Use `/S RAKFUSER` through the Hercules console; plain `S RAKFUSER` is a
  Hercules command and fails.
- Use targeted writeback when testing mainframe tickets:
  `/servicenow/writeback/run?job_id=<job-id>`.

## Slack MVP Rules

- Slack is a control-plane integration, not an automation agent.
- ServiceNow remains the system of record; Slack confirmation creates a
  ServiceNow ticket and does not create jobs directly.
- Slack request creation uses structured `/aap request` intake,
  `/aap request excel` one-row workbook intake, or deterministic `key=value`
  mention shortcuts. Do not add natural-language parsing or LLM use in MVP.
- Slack Excel/CSV intake columns are `app`, `user`, `action`, `role`, and
  `reason`; optional columns are `email` and `target_bot`. Grant/remove require
  `role`; disable can leave `role` blank or use `account`.
- Slack live feed uses one parent Ticket Thread per platform-tracked ticket and
  thread replies for milestones.
- Slack delivery uses `slack_outbox_items`; Slack failures must not block
  intake, job execution, evidence upload, or ServiceNow writeback.
- Slack secrets stay in env vars. Do not print or commit `AAP_SLACK_*` tokens.
- Local Slack inbound testing uses Socket Mode worker:
  `python -m app.workers.slack_socket_worker`.
- Outbound delivery uses:
  `python -m app.workers.slack_outbox_worker`.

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
scripts/servicenow_cli.py create-mainframe-ticket --scenario revoke-group
scripts/servicenow_cli.py create-mainframe-ticket --scenario grant-group
```

## Current Gaps

- No full production recipe catalog yet.
- Slack MVP still needs live workspace credential testing.
- No Vault or WORM storage integration yet.
- No production packaging for Windows bot yet.
- Real client app onboarding is not validated by this POC.
