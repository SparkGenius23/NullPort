# Slack Integration Plan

Date: 2026-06-19

This plan defines Slack as a product communication surface for Access Automation
Platform. Slack provides guided request intake and operational visibility, while
ServiceNow remains the ticket system of record and automation continues through
the existing intake, job, bot, evidence, and writeback pipeline.

Related decision record: [Slack integration boundaries](adr/0001-slack-integration-boundaries.md).

## Goals

- Show a stakeholder/team live feed of platform-tracked tickets.
- Let users create structured access requests from Slack through either a guided
  form or a simple uploaded request workbook.
- Show what the platform believes it will do before creating a ServiceNow
  ticket.
- Create ServiceNow tickets only after requester confirmation.
- Reuse existing ServiceNow intake, job queue, bot execution, evidence, and
  writeback behavior.
- Provide useful ticket/status queries from Slack.

## Non-Goals

- No LLM parsing in the MVP.
- Slack does not approve access.
- Slack does not create automation jobs directly.
- Slack does not replace ServiceNow, the dashboard, or the evidence store.
- Slack does not upload raw evidence or terminal transcripts by default.
- Slack does not expose retry, cancel, escalation, or evidence download commands
  in the MVP.

## Slack Commands

Canonical command: `/aap`.

MVP commands:

```text
/aap help
/aap options
/aap request
/aap request excel
/aap status INC0010022
/aap tickets
```

Secondary convenience surface:

```text
@access-bot request app=payroll_management employee=E1007 action=grant role="Payroll Viewer"
```

The mention shortcut must use deterministic `key=value` fields. If a message is
ambiguous or unsupported, the bot should explain the supported formats and point
the user to `/aap request` or `/aap options`.

## Supported MVP Options

Slack should only accept backend-declared supported automation options.

Initial demo-safe options:

```text
payroll_management
  - grant Payroll Viewer
  - remove Payroll Viewer
  - grant Payroll Admin
  - disable account

mainframe_racf_demo
  - grant PAYROLL group
  - revoke PAYROLL group
```

`/aap options` and the `/aap request` modal should be driven by backend
application registry and recipe metadata. For MVP, requestable options can live
in `TargetApplication.config`.

## Request Intake Flow

```text
/aap request
  -> Slack modal collects Access, Target user, and Business reason
  -> backend creates Slack Access Request in draft/previewed state
  -> backend validates supported app/action/entitlement
  -> backend shows Confirmation Preview
  -> requester clicks "Confirm and create ServiceNow ticket"
  -> backend creates ServiceNow ticket with structured text fields
  -> backend attempts targeted intake sync
  -> existing intake creates AutomationJob
  -> bot claims and executes job
  -> ServiceNow writeback closes or escalates
  -> Slack Ticket Thread shows milestone updates
```

Excel intake uses the same confirmation and ServiceNow handoff:

```text
/aap request excel
  -> Slack modal accepts one .xlsx or .csv request file
  -> backend parses one request row
  -> backend creates Slack Access Request in draft/previewed state
  -> backend shows Confirmation Preview
  -> requester clicks "Confirm and create ServiceNow ticket"
  -> existing ServiceNow intake, bot execution, evidence, writeback, and Slack
     Ticket Thread flow continues unchanged
```

The supported workbook shape is intentionally small:

```text
app,user,action,role,reason
payroll_management,E1007,grant,Payroll Viewer,Quarterly payroll report
payroll_management,E1008,remove,Payroll Viewer,Role no longer needed
payroll_management,E1010,disable,account,Termination request
```

Rules:

- One request row per uploaded file in the MVP.
- `app` can be `payroll_management`, `Payroll Management App`,
  `mainframe_racf_demo`, or `Mainframe RACF Demo`.
- `user` is the target employee/mainframe id. It maps to the same internal
  `employee` field used by ServiceNow intake.
- `action` accepts `grant`, `add`, `remove`, `revoke`, or `disable`.
- `role` is required for grant/remove. For disable, leave it blank or use
  `account`.
- Optional columns are `email` and `target_bot`.

Template: [slack-access-request-template.csv](examples/slack-access-request-template.csv).

Slack confirmation means "the parsed request is correct; create the ServiceNow
ticket." It is not business approval and does not run automation directly.

## Confirmation Preview

The confirmation preview should show:

```text
Application
Target user
Action
Access
Business reason
Expected automation steps
```

Normal requesters should not see:

```text
app_key
recipe_key
runtime_type
capability
target_bot
Requester Slack user id/name
Source workspace/channel/message timestamp
```

Buttons:

```text
Confirm and create ServiceNow ticket
Edit request
Cancel
```

Avoid wording such as "Approve" or "Run now".

## ServiceNow Ticket Shape

Slack-created ServiceNow tickets should use structured ticket text, not generated
ServiceNow attachments. When the Slack source was an uploaded workbook, the
ticket text records `source=slack_excel`, `source_file_name`, and `source_row`.

Example ticket text:

```text
IAM POC Slack automation request.
source=slack
slack_request_id=<id>
slack_workspace_id=<workspace-id>
slack_channel_id=<channel-id>
slack_user_id=<user-id>
requested_by=<display-name>
app=payroll_management
employee=E1007
email=e1007@example.test
action=grant
role=Payroll Viewer
reason=<business reason>
target_bot=
```

The existing ServiceNow text parser can then create the same internal job shape
used by ServiceNow-native and CLI-created demo tickets.
The friendly Slack modal does not ask requesters for `target_bot`; the field is
left blank unless a deterministic demo/debug shortcut explicitly supplies it.

## Slack Access Request Lifecycle

MVP statuses:

```text
draft
previewed
cancelled
confirmed
servicenow_created
intake_synced
job_queued
completed
escalated
failed
```

Cancelled or abandoned Slack Access Requests should remain stored so the origin
trail is not lost.

## Correlation

For Slack-origin work, copy `slack_request_id` forward:

```text
SlackAccessRequest.id
  -> ServiceNow ticket structured text
  -> local ServiceNowTicket snapshot/raw/source fields
  -> AutomationJob.source_ref
  -> Slack Ticket Thread mapping
```

For non-Slack-origin work, correlation begins at ServiceNow `number` / `sys_id`.

## Live Feed

The live feed covers all platform-tracked tickets, not only Slack-created
requests.

One parent message per ticket:

```text
INC0010025 | ServiceNow | Mainframe PAYROLL revoke | queued
```

Thread milestones:

```text
Parsed request from ticket text
Job queued: mf_racf_revoke_user
Claimed by mainframe-bot-01
Terminal evidence captured: 8 artifacts
ServiceNow writeback complete: resolved
```

Update the parent message as high-level status changes:

```text
INC0010025 | ServiceNow | Mainframe PAYROLL revoke | resolved
```

Create the parent Ticket Thread when a ticket first becomes platform-tracked,
including tickets that later fail parsing.

## Status Query

`/aap status INC...` should return a Slack Status Summary:

```text
ServiceNow number and state
Platform ticket status
Origin: Slack / ServiceNow / CLI
Requested action summary
Current job status
Claimed bot name
Last milestone
Writeback status
Evidence count and labels
Dashboard link
ServiceNow link
Error summary if escalated
```

Do not show raw screenshots, raw terminal transcripts, raw ServiceNow payloads,
credentials, tokens, or environment values by default.

## Data Model Sketch

New first-class records:

```text
slack_access_requests
  id
  status
  workspace_id
  channel_id
  channel_name
  user_id
  user_name
  message_ts
  thread_ts
  input_payload
  normalized_payload
  preview_payload
  confirmation_status
  servicenow_number
  servicenow_sys_id
  created_job_ids
  last_error
  created_at
  updated_at

slack_outbox_items
  id
  status
  event_source_type
  event_source_id
  ticket_number
  channel_id
  parent_message_ts
  thread_ts
  operation
  payload
  attempts
  next_attempt_at
  last_error
  sent_at
  created_at
  updated_at

slack_ticket_threads
  id
  ticket_number
  servicenow_sys_id
  origin
  channel_id
  parent_message_ts
  thread_ts
  latest_status
  created_at
  updated_at
```

Existing fields that should be populated:

```text
AutomationJob.source_type = "servicenow"
AutomationJob.source_ref.request_source = "slack"
AutomationJob.source_ref.slack_request_id = <id>
AutomationJob.requested_by = <Slack display name or ServiceNow requestor>
AutomationJob.approval_ref = <ServiceNow number>
```

## Backend Shape

Slack belongs in backend services/workers, not in automation agents:

```text
backend/app/services/slack.py
backend/app/workers/slack_outbox_worker.py
backend/app/workers/slack_socket_worker.py
backend/app/api/slack.py       future production HTTP endpoint
```

Local POC should use Slack Socket Mode. Production can later expose HTTPS
request URLs while reusing the same service layer.

## Configuration

Secrets stay in environment variables for MVP:

```text
AAP_SLACK_BOT_TOKEN=xoxb-...
AAP_SLACK_APP_TOKEN=xapp-...
AAP_SLACK_SIGNING_SECRET=...
AAP_SLACK_LIVE_FEED_CHANNEL_ID=C...
AAP_SLACK_ALLOWED_REQUESTER_IDS=U123,U456
```

Non-secret routing and requestability settings can move into database-backed
configuration later.

## Failure Behavior

Slack delivery is isolated:

- Slack failures do not fail intake.
- Slack failures do not fail automation jobs.
- Slack failures do not delay ServiceNow writeback.
- Outbox items retry transient failures and record permanent failures.
- Dashboard should show pending/sent/failed Slack outbox counts.

If Slack creates a ServiceNow ticket but targeted intake fails, keep the Slack
Access Request at `servicenow_created` and let normal ServiceNow polling pick it
up.

## Authorization

MVP policy:

```text
/aap help      -> allowed for workspace users
/aap options   -> allowed for workspace users
/aap status    -> allowed in configured channel, summary only
/aap tickets   -> allowed in configured channel, summary only
/aap request   -> allowed for configured Slack Requesters
```

Slack Requesters are configured by user/channel allowlist for the POC.

## Dashboard Additions

Add a compact Slack panel:

```text
Slack configured: yes/no
Live feed channel id/name
Outbox counts: pending / sent / failed
Recent Slack Access Requests
Ticket Thread link/message timestamp on ticket detail
```

## Implementation Slices

### Slice 1: Outbound Live Feed

- Add Slack config and client.
- Add Slack Outbox table and worker.
- Add Ticket Thread mapping.
- Map selected `ServiceNowTicketEvent` and `AutomationJobEvent` rows into Slack
  milestones.
- Post parent messages and thread replies.
- Add dashboard outbox health counts.

### Slice 2: Read-Only Commands

- Add Socket Mode worker.
- Implement `/aap help`.
- Implement `/aap options` from backend app/recipe metadata.
- Implement `/aap status INC...`.
- Implement `/aap tickets`.
- Enforce summary-only disclosure.

### Slice 3: Structured Request Intake

- Add Slack Access Request table.
- Add `/aap request` modal.
- Add deterministic `@access-bot request key=value` shortcut.
- Add validation for supported automation options.
- Add Confirmation Preview.
- Create ServiceNow ticket after confirmation.
- Attempt targeted intake sync and fall back to normal polling.
- Correlate Slack request, ServiceNow ticket, jobs, and Ticket Thread.

## Demo Checklist

1. Start backend, frontend, ServiceNow connectivity, and one automation bot.
2. Start Slack outbox worker and Socket Mode worker.
3. Run `/aap help` and `/aap options`.
4. Create a ServiceNow/CLI ticket and confirm the live feed posts a Ticket
   Thread.
5. Run `/aap status <INC number>`.
6. Run `/aap request` for a supported payroll or mainframe option.
7. Confirm the preview and create a ServiceNow ticket.
8. Confirm targeted intake queues a job.
9. Let the bot execute the job.
10. Confirm ServiceNow writeback closes/escalates.
11. Confirm Slack parent/thread shows milestone updates and final state.

## Open Questions For Later

- Whether to support per-app/per-client live-feed channels.
- Whether to add Slack message shortcuts for "Create access request".
- Whether to allow operational commands such as retry, cancel, or escalate.
- Whether to allow raw evidence previews in private demo channels.
- Whether to add LLM-assisted field drafting after the deterministic MVP works.
