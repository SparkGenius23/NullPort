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

- Use SQLite/aiosqlite for fast local backend integration tests where SQL syntax
  allows.
- Keep Postgres as the production database and Docker Compose default.
- Add Postgres-backed integration tests later if claim concurrency semantics need
  database-specific validation.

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
