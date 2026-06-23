# Access Automation Platform

Access Automation Platform is the execution and evidence context for approved
access changes in non-connected applications.

## Language

**Target Application**:
A non-connected system where access is changed by a Bot after the work is
approved and represented as an Automation Job.
_Avoid_: Runtime, ServiceNow, Slack

**Mainframe Group Access**:
The product-facing Target Application for mainframe group grant and revoke
demonstrations. Internal implementation may use TK4/RAKF demo mechanics, but
the user-facing access concept is group membership.
_Avoid_: Mainframe RACF Demo as user-facing name

**Runtime**:
The environment where a Bot operates a Target Application, such as a Windows
desktop session or a mainframe terminal session.
_Avoid_: Application, queue

**Bot**:
A registered runtime executor that claims Automation Jobs and performs Recipes
against Target Applications from its Runtime.
Dashboard bot counts should represent live, recently heartbeating automation
executors only. Stale historical Agent rows, backend Workers, Slack app
processes, and sidecars are not active Bots.
_Avoid_: Worker, Slack bot

**Agent**:
The technical/runtime identity of a Bot when discussing registration,
heartbeats, job claims, and API contracts. Use Bot for product-facing language.
Old Agent rows may remain for audit/history, but they should not be presented
as live Bots unless they are currently heartbeating.
_Avoid_: Worker

**Worker**:
A backend background process that moves records through integration flows such
as intake, writeback, or notification delivery. A Worker does not operate a
Target Application.
Workers appear in Worker Health and queue observability, not in Bot inventory.
_Avoid_: Bot, Agent

**Worker Health**:
The observable liveness and recent activity of a Worker, including last
heartbeat, last run, last result, and last error.
Shared statuses are `starting`, `online`, `idle`, `running`, `missing_config`,
`degraded`, `failed`, `offline`, and `disabled`.
_Avoid_: Queue count only

**Safe Operational Control**:
A limited dashboard action that observes or validates platform wiring, such as
refreshing dashboard data or testing ServiceNow connectivity. It does not run
broad intake/writeback passes, delete records, force-claim jobs, restart
processes, or bypass approval and audit boundaries. Targeted demo/debug
commands may exist in CLI or API runbooks, but they should not become default
dashboard controls.
_Avoid_: Destructive admin action, manual execution path

**Queue**:
A logical backlog of platform work with status, ownership, and retry state.
Queue does not imply a dedicated container, broker, or physical queue service.
_Avoid_: Worker, container

**Recipe**:
A deterministic automation path for one supported action on one Target
Application, such as granting a role or revoking a group.
_Avoid_: Policy, approval, free-form script

**Identity Profile**:
Read-only person context shown by a Target Application, such as name, email,
department, manager, or employee id. Bots do not change Identity Profile fields.
_Avoid_: Editable employee details

**Access Change**:
A modification to access-related state in a Target Application, such as adding a
role, removing a group, or disabling an account.
_Avoid_: HR update, profile edit

**Evidence**:
Artifacts captured by a Bot to prove what it saw or changed while executing an
Automation Job. Every terminal job outcome should have evidence when the Runtime
can capture it, including no-change outcomes such as already present or already
absent.
_Avoid_: Optional screenshot, raw log only

**Flow Trace**:
An end-to-end view of one access request from origin through intake, Automation
Jobs, Bot execution, Evidence, writeback, and notifications.
_Avoid_: Raw ticket detail, job-only log

**Slack Access Request**:
A pre-ticket access request captured from Slack and waiting for the requester to
confirm the parsed intent before a system-of-record ticket is created.
_Avoid_: Slack incident, Slack ticket

**Slack Access Request Lifecycle**:
The state progression of a Slack Access Request from draft through confirmation
and correlation to ServiceNow and automation results.
MVP statuses are `draft`, `previewed`, `cancelled`, `confirmed`,
`servicenow_created`, `intake_synced`, `job_queued`, `completed`, `escalated`,
and `failed`.
_Avoid_: ServiceNow lifecycle, job lifecycle

**Slack-Origin Correlation**:
The durable link from a Slack Access Request to its ServiceNow Ticket,
Automation Jobs, and Ticket Thread.
_Avoid_: Message-only correlation

**ServiceNow Ticket**:
The system-of-record ticket that represents an access request after confirmation
and is used to drive intake, job creation, writeback, and closure.
_Avoid_: Slack request, draft request

**ServiceNow Handoff**:
The point after Request Confirmation where the platform creates a ServiceNow
Ticket from a Slack Access Request. Automation work starts from the ServiceNow
Ticket path, not directly from Slack.
_Avoid_: Direct Slack-to-job execution

**Automation Job**:
One executable access action for one user, one target application, and one
entitlement or account operation.
_Avoid_: Ticket, incident, Slack request

**Request Confirmation**:
The requester confirms that the platform has understood the requested access
change correctly; it is not business approval to execute access.
_Avoid_: Approval, authorization

**Slack Command**:
The canonical Slack entry point for guided help, structured request intake, and
status queries. The command name is `/aap`.
_Avoid_: `/bot`, many separate slash commands

**Slack Requester**:
A Slack user allowed to create Slack Access Requests that can become ServiceNow
Tickets after Request Confirmation.
_Avoid_: Slack approver, platform admin

**Slack Mention**:
A secondary convenience interface where a user mentions the app in Slack.
Ambiguous mentions should guide the user back to supported commands or
structured request intake.
_Avoid_: Primary command surface

**Slack Live Feed**:
A Slack channel view of milestone updates for all platform-tracked tickets,
regardless of whether they originated in Slack, ServiceNow polling, CLI demo
tools, or another approved source.
_Avoid_: Slack-only feed, raw execution log

**Slack Surface**:
The product communication surface for request intake, guidance, and operational
visibility. It does not approve access, execute jobs directly, or store audit
evidence.
_Avoid_: Demo-only Slack hack, approval engine

**Slack Status Summary**:
A concise Slack response that describes ticket state, job state, bot ownership,
writeback state, evidence counts, and links without exposing raw evidence or
secret values.
_Avoid_: Raw evidence dump, raw ServiceNow payload

**Ticket Thread**:
The Slack thread anchored by a single parent message for one platform-tracked
ticket. Milestone updates are posted as replies while the parent message shows
the latest high-level status.
It is created when a ticket first becomes platform-tracked, including tickets
that later fail parsing.
_Avoid_: One channel message per milestone, raw log thread

**Slack Outbox**:
The durable queue of Slack notifications waiting to be posted or updated in
Slack. Slack delivery is separate from ticket, job, and writeback state changes.
_Avoid_: Inline Slack side effect

**Slack Delivery Failure**:
A failure to post or update Slack after retries. It affects Slack visibility
only and does not change ticket, job, or writeback outcomes.
_Avoid_: Automation failure, ServiceNow failure

**Structured Request Intake**:
The primary Slack intake path where the requester supplies explicit fields for
application, user, action, entitlement, and reason before seeing a confirmation
preview.
_Avoid_: Free-text request parsing, natural-language request parsing

**Slack Excel Intake**:
A secondary Slack intake path where the requester uploads one `.xlsx` or `.csv`
file through `/aap request excel`. The MVP accepts one request row with `app`,
`user`, `action`, `role`, and `reason`, then shows the same Confirmation
Preview as Structured Request Intake.
_Avoid_: Multi-row batch approval, direct Excel-to-job execution

**Business Reason**:
The requester-provided explanation for why the access change is needed. Slack
Access Requests require it so the resulting ServiceNow Ticket has meaningful
context.
_Avoid_: Empty justification

**Deterministic Request Shortcut**:
An optional Slack mention using explicit `key=value` fields that can be parsed
without an LLM. It must still produce a confirmation preview before ticket
creation.
_Avoid_: Natural-language interpretation

**Supported Automation Option**:
An application/action/entitlement combination that the platform is willing to
accept from Slack because a known recipe can execute it.
It should be presented with user-facing Application, Action, and Access labels;
internal recipe keys, runtime types, capabilities, and target bots are routing
metadata.
_Avoid_: Free-form app request, unsupported recipe request, raw recipe picker

**Confirmation Preview**:
The Slack message shown before ticket creation that explains the parsed access
change, the expected automation path, requester/source details, and the explicit
choice to create a ServiceNow Ticket.
_Avoid_: Approval prompt, run-now prompt

## Example Dialogue

Developer: "A user submitted a Slack Access Request. Should we create jobs now?"

Domain expert: "No. First show the expected action and get confirmation. After
confirmation, create the ServiceNow Ticket. Intake can then create the
Automation Job."

Developer: "Should a cancelled Slack request disappear?"

Domain expert: "No. Keep it as a Slack Access Request so there is a clear origin
trail even when no ServiceNow Ticket was created."

Developer: "How do we find the job created from Slack later?"

Domain expert: "Use Slack-Origin Correlation. Copy the Slack Access Request id
into the ServiceNow Ticket text and into job source references."

Developer: "Can confirmed Slack requests create Automation Jobs directly?"

Domain expert: "No. Confirmation performs a ServiceNow Handoff. The ServiceNow
Ticket remains the path into Automation Jobs."

Developer: "Does the confirm button approve access?"

Domain expert: "No. It only confirms the parsed intent. ServiceNow remains the
system-of-record path for the request."

Developer: "Should users type `/bot help`?"

Domain expert: "Use `/aap help` as the canonical command. Mentions can exist,
but they should guide users back to the supported Slack Command."

Developer: "Does every Slack user get to create access requests?"

Domain expert: "No. For MVP, only Slack Requesters configured for the demo can
create requests."

Developer: "Should the Slack channel only show Slack-created requests?"

Domain expert: "No. The Slack Live Feed should show all platform-tracked
tickets with a clear origin label."

Developer: "Is Slack just a demo shortcut?"

Domain expert: "No. Treat Slack Surface as a product channel, while keeping
ServiceNow as the ticket system of record."

Developer: "Can `/aap status` show screenshots?"

Domain expert: "No, not by default. A Slack Status Summary should show evidence
counts and links while the platform remains the evidence system of record."

Developer: "Should every milestone be a new channel message?"

Domain expert: "No. Use one Ticket Thread per ticket and update the parent
message as the high-level status changes."

Developer: "Can a failed Slack post fail the automation?"

Domain expert: "No. Put notifications in the Slack Outbox so Slack delivery can
retry independently."

Developer: "If Slack is down, should ServiceNow writeback wait?"

Domain expert: "No. Slack Delivery Failure is only a visibility issue."

Developer: "Can someone type 'give John payroll'?"

Domain expert: "Not for MVP. Use Structured Request Intake, or a Deterministic
Request Shortcut with explicit fields."

Developer: "Can Slack users request any app?"

Domain expert: "No. Slack should only accept Supported Automation Options and
should explain what is unsupported."

Developer: "What should the confirm button say?"

Domain expert: "Say 'Confirm and create ServiceNow ticket'. Do not call it
approval and do not imply automation runs before the ticket exists."
