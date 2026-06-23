# Slack integration boundaries

Slack integration will use first-class Slack Access Request records for
pre-ticket drafts, create ServiceNow Tickets only after requester confirmation,
and let the existing ServiceNow intake path create Automation Jobs. Slack
notifications will be delivered through a durable Slack Outbox instead of inline
state-change side effects, so Slack failures or rate limits cannot block intake,
bot execution, evidence capture, or ServiceNow writeback.

For the local POC, inbound Slack interactions will use Socket Mode so the app can
receive commands and events without exposing a public HTTPS endpoint. The backend
services should stay independent of Socket Mode so a production HTTP request URL
can replace the transport later.

The Slack request form and `/aap options` command will be driven from backend
application registry and recipe metadata, not hardcoded only in the Slack app.
For the MVP, this metadata can live in application config as requestable
app/action/entitlement combinations.

Slack-created ServiceNow Tickets will carry structured request fields in the
ticket text rather than generated Excel attachments. This reuses the existing
ServiceNow text parser while keeping Excel attachments available for ServiceNow
native and CLI demo flows.

The Slack Access Request id will be copied into the ServiceNow ticket text and
then into job source references so Slack-origin work can be correlated across the
Slack request, ServiceNow ticket, Automation Jobs, and Ticket Thread.

MVP Slack commands are limited to `/aap help`, `/aap options`, `/aap request`,
`/aap status`, and `/aap tickets`. Operational commands such as retry, cancel,
evidence download, and escalation remain out of Slack until authorization rules
are designed.

Slack request creation will be restricted by a simple configured user/channel
allowlist for the MVP. Read-only help, options, status, and ticket summaries can
be available in the configured workspace/channel because they expose only
operational summaries and links.

After creating a ServiceNow Ticket from Slack, the backend should attempt a
targeted intake sync for that ticket so the Slack requester sees a queued job
quickly. Normal ServiceNow polling remains the fallback if targeted intake is
unavailable or temporarily fails.

Slack live-feed milestones will be derived from the existing
ServiceNowTicketEvent and AutomationJobEvent tables for the MVP, then mapped into
Slack Outbox items. A broader domain-event system is deferred until more
integrations need the same event stream.

Before confirmation, Slack intake will validate that the selected application,
action, and entitlement are supported automation options. It may also validate
target user existence when demo or app-registry data is available, but full
enterprise identity validation remains outside the Slack MVP boundary.

Implementation will proceed in three slices: outbound Slack live feed first,
read-only Slack commands second, and structured Slack request intake third. This
keeps stakeholder visibility independent from the higher-risk ServiceNow ticket
creation and confirmation flow.

Slack will live in backend services and workers, not as an automation agent.
Slack is a control-plane communication integration like ServiceNow; it does not
claim Automation Jobs or execute target-app recipes.

Slack bot tokens, app tokens, and signing secrets will be read from environment
configuration for the MVP. Non-secret channel and requestability settings can
move into database-backed configuration later.

Slack delivery failures will retry through the Slack Outbox and may eventually
mark the notification failed, but they must not fail or delay ticket intake,
Automation Jobs, evidence capture, or ServiceNow writeback.

The MVP uses one configured Slack live-feed channel. Per-app, per-team, or
per-client channel routing is deferred until the product needs those routing
rules.

The dashboard should expose minimal Slack health, outbox counts, recent Slack
Access Requests, and Ticket Thread links so Slack delivery can be debugged from
the control plane.

Considered options were direct Slack-to-job creation and synchronous Slack
posting. They were rejected because ServiceNow is the system-of-record path for
the current product boundary, and Slack is a live communication surface rather
than an audit or execution dependency.
