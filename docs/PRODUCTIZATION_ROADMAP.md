# Productization Roadmap

Date: 2026-06-23

This roadmap turns the current working POC into a product-shaped platform. Each
slice should be implemented and committed independently so the platform remains
demoable after every step.

## Principles

- Keep ServiceNow as the system of record for request/ticket lifecycle.
- Keep Queues PostgreSQL-backed until broker-level scale is actually needed.
- Make backend Workers independently deployable and observable.
- Keep Bots focused on operating Target Applications from their Runtime.
- Make the UI easy for non-technical stakeholders without hiding operational
  detail from technical users.
- Ensure every terminal Automation Job outcome has Evidence when the Runtime can
  capture it.

## Slice 1: Worker Services And Worker Health

Make backend Workers real deployment services and expose their liveness in the
dashboard.

Code areas:

- `docker-compose.yml`
- `backend/app/db/models.py`
- `backend/alembic/versions/`
- `backend/app/domain/enums.py`
- `backend/app/domain/schemas.py`
- `backend/app/services/workers.py`
- `backend/app/api/workers.py`
- `backend/app/workers/service_now_worker.py`
- `backend/app/workers/service_now_writeback_worker.py`
- `backend/app/workers/slack_outbox_worker.py`
- `backend/app/workers/slack_socket_worker.py`
- `frontend/src/App.tsx`
- `frontend/src/api.ts`

Implementation:

- Add current-state `platform_workers` table.
- Add shared Worker Health statuses: `starting`, `online`, `idle`, `running`,
  `missing_config`, `degraded`, `failed`, `offline`, `disabled`.
- Add worker health service helpers for heartbeat, run start, run completion,
  missing config, and failure.
- Split Compose into API plus backend worker services:
  - `backend-api`
  - `servicenow-intake-worker`
  - `servicenow-writeback-worker`
  - `slack-outbox-worker`
  - `slack-socket-worker`
- Keep Workers alive and report `missing_config` when external settings are
  absent.
- Add `GET /api/v1/workers`.
- Add dashboard `Queues & Workers` view with Worker Health and queue counts.
- Keep only Safe Operational Controls in the dashboard: refresh and
  connectivity diagnostics. Intake and writeback should run automatically from
  Workers; targeted runbook/API commands are for demos and debugging, not
  default dashboard controls.

Acceptance criteria:

- `docker compose up --build` starts API, frontend, Postgres, and all backend
  Workers.
- Missing Slack or ServiceNow config does not crash the Compose stack.
- UI clearly shows worker liveness, last heartbeat, last run, last error, and
  queue counts.
- Existing backend tests and frontend build pass.

## Slice 2: Windows Bot Terminal Logging

Make the Windows Bot understandable from its PowerShell terminal while preserving
backend event logging.

Code areas:

- `agents/windows/AccessAutomation.Agent/Program.cs`
- `scripts/windows/run-desktop-mvp.ps1`
- `agents/windows/README.md`

Implementation:

- Print structured per-job logs:
  - heartbeat
  - claim result
  - job start
  - each recipe step
  - sidecar response
  - evidence upload
  - completion/failure
- Include timestamps and compact job identifiers.
- Do not print tokens, credentials, or raw environment values.
- Keep backend events as the durable log of record.

Acceptance criteria:

- Running the Windows Bot shows a clear live execution trace in PowerShell.
- Backend job events remain unchanged or richer, not reduced.
- A no-job polling loop is quiet enough to leave running.

## Slice 3: Payroll Management App Multi-View Workflow

Upgrade the Windows desktop target so the demo looks like a real admin workflow.

Code areas:

- `samples/windows-desktop/LegacyAccessAdmin/Program.cs`
- `samples/windows-desktop/LegacyAccessSidecar/Program.cs`
- `samples/windows-desktop/README.md`
- `agents/windows/AccessAutomation.Agent/Program.cs`
- `backend/tests/test_api_integration.py` where needed

Product shape:

- Login view.
- Employee list view.
- Employee detail view with Identity Profile fields as read-only context.
- Edit access view for Access Changes only.
- Review changes view showing previous value to new value.
- Save/confirmation view.
- Activity/audit view.

Implementation:

- Keep WinForms and one main process/window.
- Use separate panels/views with stable AutomationIds.
- Bot navigates the same visible workflow as a human operator.
- Sidecar operations map to visible navigation and save actions.
- Evidence is captured for every terminal outcome:
  - `succeeded`
  - `already_present`
  - `already_absent`
  - `blocked`
  - `business_error` when a screen is available
  - `technical_error` best effort

Acceptance criteria:

- Payroll grant, remove, elevated admin grant, disable account, already-present,
  and blocked scenarios all work through visible screens.
- Every terminal job has Evidence when the UI is reachable.
- Evidence screenshots show list/detail/edit/review/final state where relevant.

## Slice 4: Flow Trace Backend API

Add backend-owned correlation for one end-to-end request trace.

Code areas:

- `backend/app/api/flow_traces.py`
- `backend/app/services/flow_traces.py`
- `backend/app/domain/schemas.py`
- `backend/tests/`
- `frontend/src/api.ts`

API shape:

```text
GET /api/v1/flow-traces/by-ticket/{number}
GET /api/v1/flow-traces/by-job/{job_id}
GET /api/v1/flow-traces/by-slack-request/{request_id}
```

Trace contents:

- Origin summary.
- Slack Access Request when present.
- ServiceNow Ticket.
- Ticket events.
- Automation Jobs.
- Job events.
- Automation Results.
- Evidence metadata.
- Slack Ticket Thread.
- Slack Outbox rows.
- Writeback outcome.

Implementation:

- Assemble on demand from existing tables.
- Do not create a persisted `flow_traces` table yet.
- Handle Slack-origin, ServiceNow-origin, CLI-origin, failed parse,
  writeback-failed, escalated, and multi-job tickets.

Acceptance criteria:

- Backend tests cover the main trace paths.
- One API response can power a full request timeline without frontend
  correlation logic.

## Slice 5: Dashboard Redesign

Make the UI navigable by product workflows instead of raw table tabs.

Code areas:

- `frontend/src/App.tsx`
- `frontend/src/api.ts`
- `frontend/src/styles.css`
- frontend component files if extraction becomes useful

Information architecture:

- `Overview`
- `Applications`
- `Queues & Workers`
- `Tickets`
- `Flow Trace`
- `Jobs & Evidence`
- `Bots`
- `Slack`

Implementation:

- Overview shows platform health, open exceptions, active Workers, live Bots,
  recent completions, and stuck work.
- Application detail shows supported actions, assigned Bots, matching queue,
  recent tickets, recent jobs, evidence, and integration health.
- Queues & Workers shows Worker Health and logical queue counts.
- Flow Trace shows the full request journey in one place.
- Jobs & Evidence keeps technical detail and artifact preview.
- Slack view remains focused on request intake, live feed, and outbox health.

Acceptance criteria:

- A non-technical stakeholder can answer: "What happened to this request?"
  without switching between many tabs.
- A technical operator can still inspect queues, Worker Health, Bot status,
  events, and evidence.
- Frontend build passes and responsive layout remains usable on laptop widths.

## Slice 6: Slack Human-Facing Request UX

Make Slack intake use friendly options while hiding routing internals.

Code areas:

- `backend/app/services/slack.py`
- `backend/app/workers/slack_socket_worker.py`
- `backend/app/services/applications.py`
- `backend/tests/test_slack.py`
- `docs/SLACK_INTEGRATION_PLAN.md`

Implementation:

- `/aap request` modal uses selects/options for:
  - Application
  - User
  - Action
  - Access
  - Business reason
- Hide `app_key`, `recipe_key`, `runtime_type`, `capability`, and `target_bot`
  from normal requesters.
- Keep deterministic `key=value` shortcut for power/demo users.
- Preview remains explicit: "Confirm and create ServiceNow ticket".
- `/aap options` can include technical keys in compact form for demo/debug.

Acceptance criteria:

- A user can create Payroll and Mainframe requests without knowing recipe keys.
- Unsupported app/action/access combinations return helpful guidance.
- Confirmation still creates a ServiceNow Ticket and uses targeted intake.

## Slice 7: Mainframe Product Polish

Make the mainframe scenario understandable as group access automation.

Code areas:

- `backend/app/services/applications.py`
- `agents/mainframe/agent.py`
- `samples/mainframe/README.md`
- `scripts/mainframe/run-mainframe-mvp.sh`
- `scripts/servicenow_cli.py`
- `docs/ARCHITECTURE.md`
- dashboard labels

Implementation:

- Use product-facing display name `Mainframe Group Access`.
- Keep internal key `mainframe_racf_demo` for compatibility.
- Present access as `PAYROLL group`.
- Improve evidence labels from host mechanics to product steps:
  - connect
  - sign in
  - open group membership table
  - before membership
  - update membership
  - activate change
  - after membership
- Keep TK4/RAKF details in technical docs, not primary UI labels.

Acceptance criteria:

- Stakeholder-facing UI/docs explain "mainframe group grant/revoke" clearly.
- Terminal evidence still remains detailed for technical review.

## Slice 8: App And Recipe Catalog Productization

Move requestable options and recipe metadata toward first-class product data.

Code areas:

- `backend/app/db/models.py`
- `backend/app/services/applications.py`
- `backend/app/api/applications.py`
- `frontend/src/App.tsx`
- migrations and tests

Implementation:

- Add or model first-class recipe/request option records when needed.
- Keep existing app config support during migration.
- Show supported actions and requestable options in the UI.
- Make Slack request options come from catalog data.
- Preserve app capability and runtime routing metadata.

Acceptance criteria:

- Adding a requestable role/group does not require editing Slack worker code.
- UI can show what an application supports and which Bot can run it.

## Slice 9: Demo Runners And E2E Scripts

Make demo execution repeatable without manual stitching.

Code areas:

- `scripts/demo/`
- `scripts/servicenow_cli.py`
- `scripts/windows/run-desktop-mvp.ps1`
- `scripts/mainframe/run-mainframe-mvp.sh`
- docs setup/runbooks

Implementation:

- Add guided scripts for:
  - payroll ServiceNow-to-Windows E2E
  - mainframe ServiceNow-to-TN3270 E2E
  - Slack-to-ServiceNow-to-bot E2E
- Each script should print commands and state transitions clearly.
- Scripts should avoid deleting incidents unless explicitly requested.
- Scripts should output ticket number, job id, and Flow Trace URL when available.

Acceptance criteria:

- A demo can be run from a clean local stack with documented commands.
- Scripts make it clear what is automatic and what requires Windows/Slack setup.

## Slice 10: Production Hardening Backlog

These are important but should not block the next productized demo slices.

Candidates:

- Object storage for Evidence.
- Vault or secrets manager integration.
- mTLS or stronger Bot identity.
- Audit/WORM storage.
- Role-based dashboard authorization.
- Worker run history and retention policy.
- Broker-backed queues if Postgres queue throughput becomes a limit.
- Per-client/per-application Slack channel routing.
- Real app onboarding workflow and selector validation.
- Browser automation runtime with Playwright.

## Recommended Work Loop

For each slice:

1. Confirm scope and any open decision.
2. Implement code/docs/tests.
3. Run backend tests.
4. Run frontend build if UI changed.
5. Run targeted demo or API smoke test.
6. Commit the slice independently.
