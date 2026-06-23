# Implementation Decisions Log

Date: 2026-06-16

This file records engineering decisions made while implementing the platform.
Product and architecture decisions from the user interview are captured in
`docs/ARCHITECTURE.md`.

## 1. New Repo Location

Decision: create the new implementation under `access-automation-platform/` and
initialize it as its own git repository.

Reason:

- Keeps the new product-shaped platform separate from the existing
  `provisioning-engine` POC.
- Allows independent commits and history for the new architecture.
- Avoids deleting or renaming the earlier empty `legacy-access-orchestrator`
  scaffold without explicit cleanup approval.

## 2. Backend Layout

Decision: use a modular FastAPI backend layout:

- `app/api`
- `app/core`
- `app/db`
- `app/domain`
- `app/services`
- `app/workers`

Reason:

- Keeps API handlers thin.
- Puts state transitions and business rules in services where tests can exercise
  them without HTTP.
- Keeps SQLAlchemy models separate from Pydantic API schemas.

## 3. Database Model Shape

Decision: start with first-class tables for:

- Target applications.
- Automation agents.
- Automation jobs.
- Job events.
- Evidence artifacts.
- Automation results.

Reason:

- These are the durable control-plane concepts.
- They map cleanly to the architecture decisions.
- They avoid hiding job status or evidence inside opaque JSON blobs.

## 4. Test Strategy

Decision: prefer integration tests with real FastAPI routes and real SQLAlchemy
sessions. Use stubs/recordings only for external HTTP systems such as
ServiceNow.

Reason:

- The risky part of this product is component behavior, not isolated functions.
- Job claim leases, evidence upload, retries, and result transitions need
  realistic persistence tests.
- Over-mocking would hide contract bugs between API, services, and database.

Initial practical default:

- Use this repo's own Docker Compose PostgreSQL container for backend integration
  tests.
- Do not use unrelated local Postgres containers from other projects.
- Keep SQLite only as an optional quick local development database, not as the
  integration-test target.

## 5. Retry Semantics

Decision: keep the old provisioning-engine safety distinction.

- Grant jobs may be retried after a technical error until `max_attempts`.
- Remove jobs are not blindly retried after a technical error; they are escalated
  because a prior attempt may have partially changed target-system state.

Reason:

- Additive grants have lower blast radius.
- Re-running removals without human review can be unsafe.

## 6. Evidence Storage Default

Decision: store uploaded evidence files under backend-managed local storage for
the POC, and store artifact metadata/checksums in PostgreSQL.

Reason:

- Keeps the first demo self-contained.
- Preserves the long-term server-as-system-of-record model.
- Allows later replacement of local storage with object storage without changing
  the agent upload contract.

## 7. External HTTP Test Stubbing

Decision: use `httpx` for outbound integrations and `respx` for deterministic
HTTP stubbing in tests.

Reason:

- `respx` fits async `httpx` clients cleanly.
- It keeps ServiceNow adapter tests deterministic without storing cassettes too
  early.
- VCR-style recorded fixtures can be added later when testing against a real
  ServiceNow PDI becomes useful.

## 8. First Windows Agent Recipe

Decision: make the first Windows agent recipe call the existing
`LegacyAccessSidecar` HTTP contract instead of embedding FlaUI directly in the
agent process.

Reason:

- Reuses the working desktop sidecar and demo app.
- Keeps the new agent focused on platform responsibilities: polling, claiming,
  event reporting, evidence upload, and completion.
- Leaves room to move FlaUI code into child-process recipe plugins later.

## 9. ServiceNow Credentials

Decision: read ServiceNow credentials from backend environment variables and the
existing root `.env` for the first implementation instead of storing the password
from the UI.

Reason:

- Lets the UI show connection status and tickets without making the database a
  password store.
- Keeps the first demo simple while preserving the later path to Vault or another
  secrets provider.

Current variables:

- Existing CLI-compatible names:
  - `SN_INSTANCE`
  - `SN_USER`
  - `SN_PASS`
- Backend-prefixed names:
  - `AAP_SERVICENOW_INSTANCE_URL`
  - `AAP_SERVICENOW_USERNAME`
  - `AAP_SERVICENOW_PASSWORD`
  - `AAP_SERVICENOW_TABLE`
  - `AAP_SERVICENOW_ASSIGNMENT_QUERY`

Default table/query intentionally match the existing ServiceNow CLI PDI smoke
flow:

- table: `incident`
- query: `short_descriptionLIKEIAM POC^ORDERBYDESCsys_created_on`

Previous planned variables remain supported:

- `AAP_SERVICENOW_INSTANCE_URL`
- `AAP_SERVICENOW_USERNAME`
- `AAP_SERVICENOW_PASSWORD`
- `AAP_SERVICENOW_TABLE`
- `AAP_SERVICENOW_ASSIGNMENT_QUERY`

## 10. Frontend Component System

Decision: use shadcn/ui with **Base UI** primitives, not Radix primitives.

Reason:

- The user explicitly preferred latest shadcn with Base UI.
- Base UI keeps the frontend aligned with the newest shadcn direction.
- The dashboard should use source-controlled UI components rather than
  hand-written custom table/card/button markup.

Implementation notes:

- Initialize shadcn in the Vite app with `--base base`.
- Use shadcn components for cards, tables, badges, fields, inputs, tabs,
  alerts, skeletons, and buttons.
- Keep styling on semantic theme tokens in `src/styles.css`.

## 11. Frontend Scope Expansion

Decision: include ServiceNow visibility in the first dashboard, not only
application/job/agent views.

Reason:

- The stakeholder demo should start from ServiceNow because that is the intake
  system users recognize.
- The UI should show how tickets move through the backend, not only the final
  automation job.

Initial UI tabs:

- `ServiceNow`: connection status, test connection, sync tickets, ticket list,
  and ticket intake events.
- `Automation`: app registry, manual job queueing, jobs, job events, and
  evidence.
- `Agents`: agent status and capabilities.

## 12. ServiceNow Ticket Persistence

Decision: add ServiceNow ticket snapshot tables instead of only calling
ServiceNow live from the UI.

Tables:

- `servicenow_tickets`
- `servicenow_ticket_events`

Reason:

- The UI needs to show what the backend saw and when it saw it.
- Ticket sync should leave an auditable intake trail.
- Later attachment parsing and job expansion can attach events to the same
  ticket timeline.

## 13. Test Database

Decision: backend integration tests should use this repo's own Docker Compose
PostgreSQL service.

Reason:

- The user explicitly rejected using an unrelated existing Postgres container.
- Production database target is PostgreSQL, so tests should exercise PostgreSQL
  behavior.
- Claim leases and concurrency semantics are database-sensitive.

Default test URL:

```text
postgresql+asyncpg://access:access@127.0.0.1:5432/access_automation
```

Override variable:

```text
AAP_TEST_DATABASE_URL
```

## 14. Async SQLite Issue

Decision: do not use SQLite/aiosqlite for backend integration tests in this
environment.

Reason:

- Async SQLite commits and async schema creation hung under the local Python
  3.14 toolchain during verification.
- Synchronous SQLite schema creation worked, but the async app path still hung on
  commit.
- Using PostgreSQL avoids spending time on test infrastructure that does not
  match the production target.

## 15. Docker Network Issue

Decision: keep the app-owned Postgres service in `docker-compose.yml`, but do
not commit any workaround that depends on the current host firewall state.

Observed issue:

```text
iptables: No chain/target/match by that name
failed to create network access-automation-platform_default
```

Reason:

- The failure is host Docker/firewall state, not application configuration.
- The correct product repo shape is still to own a dedicated Postgres service.
- We should fix Docker networking on the host separately instead of wiring the
  app to another project's database.

## 16. Verification Discipline

Decision: verify each implementation slice before committing it.

Current checks:

- Backend syntax: `python -m compileall backend/app backend/alembic`
- Frontend build: `pnpm build`
- Backend integration tests: `pytest` against app-owned PostgreSQL once Docker
  networking is healthy.
- Frontend runtime/layout: run Vite and inspect with Playwright or Chrome
  DevTools before considering the UI slice done.

## 17. Commit Discipline

Decision: make small commits after coherent verified slices instead of one final
large commit.

Reason:

- The platform has multiple moving parts: backend, frontend, contracts, Windows
  agent, docs, and tests.
- Small commits make it easier to review or revert one slice without disturbing
  unrelated work.
- Unverified code should not be committed as complete.

## 18. Documentation Formats

Decision: maintain the core planning and decision documents in both Markdown and
HTML.

Current paired documents:

- `docs/ARCHITECTURE.md`
- `docs/ARCHITECTURE.html`
- `docs/IMPLEMENTATION_DECISIONS.md`
- `docs/IMPLEMENTATION_DECISIONS.html`
- `docs/SETUP.md`
- `docs/SETUP.html`

Reason:

- Markdown is easiest to review in git.
- HTML is easier to open in a browser during stakeholder walkthroughs.
- The decision log is the place to record implementation choices made without
  stopping the user for every low-risk coding decision.

## 19. Dashboard Light Theme And Feedback Polish

Decision: keep the dashboard light-only for now and remove the dark-mode toggle
after browser review.

Decision: use toast plus inline feedback for ServiceNow test/sync actions.

Decision: include the broader UI review fixes from Kimi K2.7 and local review:

- Stronger active tab and selected row state.
- Keyboard-accessible job and ticket rows.
- Empty table states.
- Query error banner.
- Runtime selector for application registration.
- Trimmed form values and job form reset after success.
- Better ServiceNow upstream error messages from the backend.
- Normalized ServiceNow display-value objects, including `sys_id`, before
  storing ticket snapshots.

Reason:

- The user prefers the simple/minimal dashboard but needs selected navigation to
  be unmistakable.
- ServiceNow sync can take time or fail upstream, so the UI needs visible
  pending/success/error states.
- The light theme looked stronger for this dashboard and should be the demo
  default without an extra theme decision in the UI.

## 20. Windows Agent Next Phase

Decision: keep the Windows desktop MVP on .NET 8, using `dotnet-sdk-8.0` on
Arch for host-side editing/build checks and the .NET 8 SDK x64 inside Windows
for the actual WinForms/FlaUI runtime.

Decision: use the existing `LegacyAccessAdmin` demo app, `LegacyAccessSidecar`,
and `AccessAutomation.Agent` scaffold for the next proof point.

Decision: prove one manual queued job end to end before building automatic
ServiceNow ticket-to-job expansion.

Reason:

- The project files already target `net8.0` and `net8.0-windows`.
- FlaUI/WinForms need an interactive Windows desktop session, so the real build
  and run path belongs inside the Windows 11 VM.
- Manual job execution isolates the hardest unknown: whether the Windows agent
  can claim a job, operate the desktop app, upload evidence, and complete the
  job through the backend contract.

## 21. VM-Facing Desktop MVP Runner

Decision: keep the existing local backend on `127.0.0.1:8000` for the web UI
and run a second FastAPI listener on `0.0.0.0:8001` when the Windows VM needs to
reach the control plane through `192.168.122.1`.

Decision: add `scripts/windows/run-desktop-mvp.ps1` as a repeatable
Windows-side runner. The script accepts the agent token as a runtime parameter,
builds the demo WinForms app, FlaUI sidecar, and Windows agent from the Samba
share, starts the desktop app and sidecar, verifies `/health`, then runs the
agent once unless `-Continuous` is passed.

Consequence: no agent token is committed to source control, and the MVP demo
has a single Windows command instead of a fragile manual command sequence.

## 22. Tracked Windows Desktop Sample

Decision: move the Windows demo source into
`samples/windows-desktop` inside the new repo instead of leaving it only in the
top-level workspace.

Decision: have the Windows runner copy the built WinForms app output to
`%TEMP%\access-automation-mvp\LegacyAccessAdmin` before launching it.

Update: extend the same local-copy execution rule to the FlaUI sidecar and
Windows agent outputs.

Reason:

- The FlaUI sidecar fix needs to be committed with the MVP codebase.
- Windows can block or prompt when launching executables directly from a mapped
  Samba drive. Launching the demo app, sidecar, and agent from local temp avoids
  that prompt while keeping source/build inputs on the shared drive.

## 23. Mainframe TN3270 MVP

Decision: add `mainframe_3270` as a runtime capability using a Python bot under
`agents/mainframe`, with `py3270`/`s3270` as the default driver and `tnz`
available only as an alternate experiment.

Decision: keep mainframe work in the existing `bot_job_queue` and ServiceNow
intake/writeback queues. Do not add a separate physical mainframe queue for the
MVP.

Decision: cap each claim response to one job and block additional claims while a
bot has an active non-expired `claimed` or `running` lease.

Decision: use a TK4/RAKF-specific recipe by default. The recipe edits
`SYS1.SECURE.CNTL(USERS)` through TSO `EDIT` and activates changes with
`/S RAKFUSER` through the Hercules console. RACF-style `LISTUSER`, `CONNECT`,
and `REMOVE` templates remain available only in `AAP_MAINFRAME_RECIPE_MODE=commands`.

Decision: make writeback targetable by `job_id`, `ticket_id`, or ServiceNow
`number` so testing one incident does not write back older queued tickets.

Reason:

- The same control plane should support Windows desktop and mainframe runtimes
  through capabilities and recipe keys, not separate queue infrastructure.
- Stock TK4 does not provide the RACF TSO commands used as early placeholders.
  It stores user/group rows in RAKF fixed-width tables.
- 3270 automation is stateful. The bot must handle splash screens, logon
  prompts, the TSO Applications menu, held-output `***` prompts, `READY`, and
  editor state before each recipe.
- TK4/RAKF masks password fields after activation, so verification must use
  stable user/group keys rather than full row text.
- Back-to-back operation is safer as repeated one-job claim/process cycles in
  one bot process. That matches the current deployment assumption of one bot
  serving one queue lane at a time.
