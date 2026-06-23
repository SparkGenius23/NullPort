# Access Automation Platform Architecture

Date: 2026-06-19

## 1. Product Framing

Access Automation Platform is the execution and evidence layer for
non-connected applications.

It does not replace SailPoint, ServiceNow, HR workflows, or approval systems.
Those systems decide whether access should be granted or removed. This platform
takes approved work, operates the target application safely, verifies the final
state, and records evidence.

The platform is designed for systems that do not have a usable connector or API:

- Windows desktop admin consoles.
- Browser-based legacy admin UIs.
- Mainframe / 3270 systems.
- Future runtimes such as SAP GUI, Oracle Forms, terminal apps, and custom
  internal tools.

The Slack MVP is a control-plane surface, not a runtime target. It gives
requesters and stakeholders structured `/aap` commands, a confirmation step,
ticket/job status lookup, and a live Ticket Thread feed while ServiceNow remains
the durable system of record.

## 2. Decisions From Architecture Interview

### 2.1 Product / Repo Name

Chosen name: `access-automation-platform`.

Reason:

- Broad enough for backend, frontend, agents, recipes, audit, and evidence.
- Better than names tied only to `legacy`, `executor`, or `runtime`.
- Still aligns with the existing `provisioning-engine` language.

### 2.2 Architecture Style

Chosen architecture: central control plane plus runtime-specific agents.

The backend coordinates approved jobs. Agents run near the target application and
execute automation locally.

This is preferred over remote-controlling every click from the backend because
desktop automation, mainframe automation, and private customer networks need
local timing, recovery, screenshots, sessions, and cleanup.

### 2.3 Backend Language

Chosen backend stack: Python + FastAPI.

Reason:

- Existing POC/domain engine is Python.
- Playwright support is strong.
- FastAPI gives OpenAPI by default.
- Fast iteration for the POC while staying production-shaped.

### 2.4 Windows Agent Language

Chosen Windows agent stack: C# / .NET.

Reason:

- Best fit for Windows UI Automation and FlaUI.
- Easier Windows service packaging.
- Better process/window/session control for desktop apps.

### 2.5 Job Granularity

Chosen job unit: one app action.

One job represents:

- One user.
- One application.
- One entitlement.
- One action, either grant or remove.

A ServiceNow ticket or spreadsheet row can expand into one or many jobs. This
keeps retries, audit, partial failure, and evidence simple.

### 2.6 Queue

Chosen queue for MVP: PostgreSQL job table.

Reason:

- One durable source of truth.
- Jobs, leases, retries, events, results, and evidence metadata stay together.
- Avoids adding Redis, RabbitMQ, Kafka, or Celery before scale requires it.

Later, a broker can be introduced for high-throughput dispatch without changing
the core job model.

### 2.7 Agent Work Acquisition

Chosen agent flow: pull/claim jobs over outbound HTTPS.

Reason:

- Works behind firewalls and NAT.
- Easier for Windows VMs, jump hosts, and customer networks.
- Server does not need inbound access to agents.

WebSocket is deferred. It can be added later for live logs, live screenshots, or
video streaming.

### 2.8 Recipe Ownership

Chosen recipe ownership: agent-side plugin/package.

The backend stores metadata:

- App key.
- Runtime type.
- Required capability.
- Active recipe version.
- Allowed actions.
- Config references.

The agent owns executable automation code because desktop/mainframe/web recipes
need local selectors, waits, screenshots, and recovery logic.

### 2.9 Repo Shape

Chosen shape for POC: monorepo.

The repo contains:

- Backend.
- Frontend.
- Contracts.
- Windows agent.
- Demo assets.
- Docs.

This keeps contracts aligned while the architecture is still changing quickly.

### 2.10 Frontend

Chosen frontend scope: minimal admin UI.

Initial UI should show:

- Jobs.
- Job status.
- Agent status.
- Application registry.
- Evidence artifacts.

It should not become a full IAM approval system in v1.

### 2.11 First Demo Flow

Chosen first demo: Windows desktop app automation.

Reason:

- Most differentiated stakeholder demo.
- Proves the hardest claim: automation of an app with no API, no browser DOM,
  and no SailPoint connector.

### 2.11.1 Second Demo Flow

Chosen second demo: mainframe TN3270 automation against a local TK4/TK5
Hercules target.

Reason:

- Proves the same control plane can route work to a non-Windows runtime.
- Exercises terminal automation, fixed-width host tables, console activation,
  and terminal evidence.
- Keeps the mainframe-specific implementation in an agent package while reusing
  the same ServiceNow intake queue, bot job queue, evidence model, and
  writeback queue.

### 2.12 Evidence

Chosen evidence flow:

1. Agent captures screenshots and structured execution events locally during the
   job.
2. Agent uploads the evidence bundle to the main server.
3. Server stores artifact metadata, checksums, and links in PostgreSQL.
4. Server stores files in local managed storage for POC.

For MVP, mandatory evidence is:

- Before/action/after screenshots where available.
- Timestamped structured event log.

Video is deferred but the artifact model leaves room for it.

### 2.13 Agent Security

Chosen first security model: per-agent token.

Each agent has:

- Identity.
- Token hash.
- Capabilities.
- Status.
- Heartbeat.

mTLS can be added later for stronger enterprise deployment.

### 2.14 Execution Isolation

Chosen agent execution model: long-running agent process plus per-job child
process.

Reason:

- Agent polling/auth stays stable.
- A stuck UI automation can be timed out or killed.
- Logs and evidence can be scoped to one job.

### 2.15 Contracts

Chosen contract approach: OpenAPI plus JSON schemas.

FastAPI provides OpenAPI for server APIs. Shared JSON schemas document job,
event, evidence, and result payloads for agents written in different languages.

### 2.16 App Registry

Chosen app onboarding model: database-backed app registry.

The existing POC uses YAML routing. For the platform, app mappings should be
visible and manageable via backend APIs and UI.

### 2.17 Approval Boundary

Chosen approval boundary: execute approved requests only.

The platform validates and safely executes work. It does not decide whether a
user deserves access in v1.

### 2.18 Intake

Chosen first intake: ServiceNow polling of approved tickets and attachments.

The adapter should create the same internal jobs as manual/API intake. This
keeps the core platform independent of ServiceNow.

### 2.19 Slack Surface

Chosen Slack scope: structured intake, explicit confirmation, ticket lookup, and
live feed.

Slack does not create jobs directly. A confirmed Slack Access Request creates a
ServiceNow ticket with correlation fields, then targeted ServiceNow intake parses
that ticket through the same code path as spreadsheet-backed incidents. Slack
notifications are delivered through durable `slack_outbox_items`; Slack API
failures must not block intake, bot execution, evidence upload, or ServiceNow
writeback.

## 3. Component Interaction

```text
Slack / approved requester
        |
        v
Slack request confirmation
        |
        v
ServiceNow / approved source
        |
        v
Backend intake adapter
        |
        v
Postgres jobs + app registry + audit events
        ^
        |
Agent polls and claims by capability
        |
        v
Runtime recipe executes near target app
  - Windows desktop sidecar
  - Mainframe TN3270 session
        |
        v
Screenshots + events + result uploaded to backend
        |
        +--> Frontend displays status and evidence
        |
        +--> Slack outbox updates Ticket Thread
```

## 4. Core Backend Modules

- `applications`: target app registry and runtime/capability mapping.
- `agents`: agent registration, token identity, heartbeat, and capability
  reporting.
- `jobs`: job creation, claim leases, retries, cancellation, completion, and
  failure.
- `events`: timestamped execution timeline.
- `evidence`: artifact upload, checksum calculation, server-side storage, and
  metadata.
- `servicenow`: polling adapter that converts approved tickets/attachments into
  jobs and writes status back.
- `slack`: structured `/aap` intake, confirmation previews, ServiceNow handoff,
  live-feed thread mapping, and durable Slack outbox delivery.

## 5. Job Lifecycle

Initial lifecycle:

- `queued`
- `claimed`
- `running`
- `succeeded`
- `already_present`
- `already_absent`
- `blocked`
- `escalated`
- `business_error`
- `technical_error`
- `retry_scheduled`
- `dead_lettered`
- `cancelled`

Claiming rules:

- Agent can claim only jobs whose application requires one of the agent's
  capabilities.
- The MVP claim path returns at most one job per claim request.
- A bot with an active non-expired `claimed` or `running` lease cannot claim
  another job. Back-to-back execution is multiple claim/process cycles in one
  bot process, not one multi-job claim.
- Agent claim creates a lease.
- Expired leases can be reclaimed.
- Completion/failure must come from the agent that owns the current lease.

ServiceNow writeback rules:

- Writeback can be run broadly for the worker path.
- Tests and demos should use targeted writeback by `job_id`, `ticket_id`, or
  `number` so one test does not close or update older queued tickets.
- Successful and idempotent terminal states close the incident; failed or
  escalated states write notes and escalate.

## 6. Mainframe Runtime Notes

The mainframe runtime uses:

- `mainframe_racf_demo` app key.
- `mainframe_3270` runtime type and capability.
- `mf_racf_grant_user` and `mf_racf_revoke_user` recipe keys.
- `py3270` backed by `s3270` as the default local terminal driver.
- Dockerized TK4/TK5 Hercules as the local target.

Important target details:

- `127.0.0.1:3270` is the TN3270 endpoint, not a browser page.
- `127.0.0.1:8038` is the Hercules web console.
- Stock TK4 uses RAKF tables, not RACF commands. The default recipe edits
  `SYS1.SECURE.CNTL(USERS)` with TSO `EDIT` and activates with `/S RAKFUSER`.
- The correct TK4 interactive path is `CLEAR`, `HERC01`, `CUL8TR`, step through
  welcome screens, then `PF3` from the TSO Applications menu to reach `READY`.
- TSO held-output prompts ending in `***` must be cleared before typing the next
  command.
- RAKF identifiers are 8 characters wide; demo values are `ZZZ1008`,
  `ZZZ1009`, and `PAYROLL`.
- RAKF masks passwords after activation, so verification uses the stable
  user/group key rather than full row text.
- Demo bootstrap resets only the disposable `ZZZ1008`/`ZZZ1009` rows and seeds
  `ZZZ1008/PAYROLL` for repeatable revoke tests.

## 7. Slack Control Surface

The Slack MVP includes:

- `/aap help`, `/aap options`, `/aap request`, `/aap tickets`, and
  `/aap status <ticket-number>`.
- Structured request intake through Slack modals and deterministic `key=value`
  mention shortcuts.
- A preview that says which application, user, entitlement, recipe, and
  expected automation path will run.
- Explicit confirmation before creating a ServiceNow ticket.
- Correlation fields such as `source=slack`, `slack_request_id`,
  `slack_channel_id`, and `slack_user_id` copied through the ServiceNow ticket,
  parsed payload, and created job source reference.
- One Slack Ticket Thread per tracked ServiceNow ticket.
- Durable, retryable Slack outbox delivery for parent thread messages, thread
  replies, and parent message updates.
- A dashboard Slack tab for configuration state, outbox health, access requests,
  and ticket-thread mappings.

## 8. Testing Direction

Testing should avoid excessive mocking.

Use:

- Unit tests for pure domain/state transition rules.
- FastAPI integration tests with real request/response calls.
- Database integration tests against a real SQLAlchemy session.
- HTTP stubbing only for external systems such as ServiceNow.

Preferred future external HTTP test approach:

- Use recorded/stubbed ServiceNow HTTP interactions for adapter tests.
- Keep the core job/agent/evidence tests independent of ServiceNow.
- Exercise the mainframe path with real TK4/TK5 in Docker for end-to-end tests,
  because 3270 screen state, TSO held output, and RAKF activation are hard to
  mock accurately.

## 9. Validation Results

Validated E2E results on 2026-06-18:

- `INC0010018`: ServiceNow mainframe revoke ticket to TK4/RAKF execution to
  targeted writeback and ServiceNow resolution.
- `INC0010021`: back-to-back revoke job succeeded in one bounded bot process.
- `INC0010022`: back-to-back grant job succeeded in the same bounded bot
  process.

For the final back-to-back run, both local ticket rows reached `closed` /
`complete`, both jobs reached `succeeded`, and ServiceNow state became `6` with
close notes describing the mainframe result.

## 10. Scale Path

The MVP architecture should scale by adding capabilities, not by rewriting the
core:

- Add more agents.
- Add more runtime capabilities.
- Add more app recipes.
- Move artifact storage from filesystem to object storage.
- Run the Slack Socket Mode and outbox workers under supervised production
  process management.
- Add WebSocket/live streaming for job observation.
- Add broker-backed dispatch only when Postgres queue throughput is no longer
  enough.
- Add mTLS and stronger enterprise identity for agents.
