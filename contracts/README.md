# Contracts

The backend exposes OpenAPI at `/docs` and `/openapi.json`.

These JSON schemas document the stable agent-facing payloads so agents can be
implemented in C#, Python, Go, or another runtime without importing backend code.

Initial contract files:

- `agent-job.schema.json`: job returned by `/api/v1/agent/jobs/claim`.
- `agent-event.schema.json`: event accepted by `/api/v1/agent/jobs/{job_id}/events`.
- `evidence-manifest.schema.json`: metadata shape for an evidence bundle.

The backend currently accepts individual multipart evidence uploads. The
manifest schema defines the bundle shape we should use when we add batch upload
or video evidence.

