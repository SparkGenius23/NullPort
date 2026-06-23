from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
import logging
import shlex
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.base import utcnow
from app.db.models import (
    AutomationJob,
    EvidenceArtifact,
    ServiceNowTicket,
    ServiceNowTicketEvent,
    SlackAccessRequest,
    SlackOutboxItem,
    SlackTicketThread,
    TargetApplication,
)
from app.domain.enums import Action, EventType, SlackAccessRequestStatus, SlackOutboxOperation, SlackOutboxStatus
from app.services import servicenow
from app.services.applications import ensure_mainframe_demo_application, ensure_payroll_demo_application
from app.services.exceptions import ConflictError, ForbiddenError, NotFoundError, UpstreamError


LOGGER = logging.getLogger(__name__)
REQUEST_SOURCE = "slack"
SLACK_JOB_MILESTONE_EVENT_TYPES = {
    EventType.CLAIMED.value,
    EventType.STARTED.value,
    EventType.WARNING.value,
    EventType.ERROR.value,
    EventType.COMPLETED.value,
    EventType.FAILED.value,
    EventType.CANCELLED.value,
}
DEFAULT_LIMIT = 25
TRANSIENT_SLACK_ERRORS = {"ratelimited", "internal_error", "fatal_error", "request_timeout", "service_unavailable"}
EXCEL_REQUEST_COLUMNS = ["app", "user", "action", "role", "reason"]
OPTIONAL_EXCEL_REQUEST_COLUMNS = ["email", "target_bot"]
APP_ALIASES = {
    "payroll": "payroll_management",
    "payroll management": "payroll_management",
    "payroll management app": "payroll_management",
    "payroll_management": "payroll_management",
    "mainframe": "mainframe_racf_demo",
    "mainframe racf": "mainframe_racf_demo",
    "mainframe racf demo": "mainframe_racf_demo",
    "mainframe_racf_demo": "mainframe_racf_demo",
}
ACTION_ALIASES = {
    "add": Action.GRANT.value,
    "grant": Action.GRANT.value,
    "remove": Action.REMOVE.value,
    "revoke": Action.REMOVE.value,
    "disable": Action.DISABLE.value,
}


@dataclass(frozen=True)
class SlackContext:
    workspace_id: str = ""
    channel_id: str = ""
    channel_name: str = ""
    user_id: str = ""
    user_name: str = ""
    message_ts: str = ""
    thread_ts: str = ""


class SlackWebApiClient:
    def __init__(self, token: str) -> None:
        self.token = token

    async def call(self, method: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not self.token:
            raise UpstreamError("AAP_SLACK_BOT_TOKEN is not configured")
        url = f"https://slack.com/api/{method}"
        headers = {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json; charset=utf-8"}
        async with httpx.AsyncClient(timeout=30.0) as client:
            try:
                response = await client.post(url, json=payload, headers=headers)
                response.raise_for_status()
                body = response.json()
            except httpx.TimeoutException as exc:
                raise UpstreamError("Slack API request timed out") from exc
            except httpx.HTTPStatusError as exc:
                retry_after = exc.response.headers.get("retry-after", "")
                message = f"Slack API returned HTTP {exc.response.status_code}"
                if retry_after:
                    message = f"{message}; retry_after={retry_after}"
                raise UpstreamError(message) from exc
            except httpx.RequestError as exc:
                raise UpstreamError(f"Slack API request failed: {exc.__class__.__name__}") from exc
            except ValueError as exc:
                raise UpstreamError("Slack API returned non-JSON response") from exc
        if not body.get("ok"):
            raise UpstreamError(f"Slack API error: {body.get('error', 'unknown_error')}")
        return body


def configured(settings: Settings | None = None) -> bool:
    settings = settings or get_settings()
    return bool(settings.slack_bot_token and settings.slack_live_feed_channel_id)


def allowed_requester_ids(settings: Settings | None = None) -> set[str]:
    settings = settings or get_settings()
    return {item.strip() for item in settings.slack_allowed_requester_ids.split(",") if item.strip()}


def ensure_requester_allowed(user_id: str, settings: Settings | None = None) -> None:
    allowed = allowed_requester_ids(settings)
    if allowed and user_id not in allowed:
        raise ForbiddenError("Slack user is not allowed to create access requests")


async def status_summary(session: AsyncSession, settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    outbox_rows = await session.execute(
        select(SlackOutboxItem.status, func.count(SlackOutboxItem.id)).group_by(SlackOutboxItem.status)
    )
    request_rows = await session.execute(
        select(SlackAccessRequest.status, func.count(SlackAccessRequest.id)).group_by(SlackAccessRequest.status)
    )
    return {
        "enabled": settings.slack_enabled,
        "configured": configured(settings),
        "live_feed_channel_id": settings.slack_live_feed_channel_id,
        "outbox_counts": {status: count for status, count in outbox_rows.all()},
        "access_request_counts": {status: count for status, count in request_rows.all()},
    }


async def list_access_requests(session: AsyncSession, limit: int = DEFAULT_LIMIT) -> list[SlackAccessRequest]:
    result = await session.execute(select(SlackAccessRequest).order_by(SlackAccessRequest.updated_at.desc()).limit(limit))
    rows = list(result.scalars())
    changed = False
    for row in rows:
        changed = await refresh_access_request_from_ticket(session, row) or changed
    if changed:
        await session.commit()
    return rows


async def list_outbox_items(
    session: AsyncSession,
    *,
    status: SlackOutboxStatus | None = None,
    limit: int = DEFAULT_LIMIT,
) -> list[SlackOutboxItem]:
    stmt = select(SlackOutboxItem).order_by(SlackOutboxItem.created_at.desc()).limit(limit)
    if status:
        stmt = stmt.where(SlackOutboxItem.status == status.value)
    result = await session.execute(stmt)
    return list(result.scalars())


async def list_ticket_threads(session: AsyncSession, limit: int = DEFAULT_LIMIT) -> list[SlackTicketThread]:
    result = await session.execute(select(SlackTicketThread).order_by(SlackTicketThread.updated_at.desc()).limit(limit))
    return list(result.scalars())


async def supported_options(session: AsyncSession) -> list[dict[str, Any]]:
    await ensure_payroll_demo_application(session)
    await ensure_mainframe_demo_application(session)
    result = await session.execute(select(TargetApplication).order_by(TargetApplication.app_key))
    options: list[dict[str, Any]] = []
    for app in result.scalars():
        config = app.config or {}
        if not config.get("slack_requestable"):
            continue
        for option in config.get("request_options", []):
            if not isinstance(option, dict):
                continue
            options.append(
                {
                    "app_key": app.app_key,
                    "app_name": app.display_name,
                    "action": str(option.get("action", "")),
                    "entitlement": str(option.get("entitlement", "")),
                    "entitlement_type": str(option.get("entitlement_type", "role")),
                    "recipe_key": str(option.get("recipe_key", app.active_recipe)),
                    "label": str(option.get("label", "")),
                }
            )
    return options


def request_option_value(option: dict[str, Any]) -> str:
    entitlement = str(option.get("entitlement", ""))
    return "|".join([str(option.get("app_key", "")), str(option.get("action", "")), entitlement])


def request_option_label(option: dict[str, Any]) -> str:
    label = str(option.get("label") or "").strip()
    app_name = str(option.get("app_name") or option.get("app_key") or "").strip()
    if label and app_name:
        return f"{app_name} - {label}"
    return label or app_name or request_option_value(option)


async def expand_request_option_fields(session: AsyncSession, fields: dict[str, Any]) -> dict[str, Any]:
    option_value = str(fields.get("request_option") or fields.get("option") or fields.get("access") or "").strip()
    if not option_value:
        return fields

    options = await supported_options(session)
    option = next((item for item in options if request_option_value(item) == option_value), None)
    if option is None:
        raise ConflictError("unsupported Slack request option")

    expanded = dict(fields)
    expanded["app"] = option["app_key"]
    expanded["action"] = option["action"]
    entitlement = str(option.get("entitlement") or "")
    entitlement_type = str(option.get("entitlement_type") or "role")
    if entitlement:
        expanded[entitlement_type if entitlement_type in {"role", "group"} else "entitlement"] = entitlement
        expanded["entitlement"] = entitlement
    else:
        expanded.pop("role", None)
        expanded.pop("group", None)
        expanded.pop("entitlement", None)
    return expanded


async def help_text() -> str:
    return "\n".join(
        [
            "*Access Automation Platform commands*",
            "`/aap help` - show this help",
            "`/aap options` - list supported apps/actions",
            "`/aap request` - open the structured request form",
            "`/aap request excel` - upload a simple `.xlsx` or `.csv` request file",
            "`/aap status INC0010022` - show ticket/job/writeback summary",
            "`/aap tickets` - show recent platform-tracked tickets",
            "",
            excel_template_text(),
            "",
            "Mention shortcut: `@access-bot request app=payroll_management employee=E1007 action=grant role=\"Payroll Viewer\"`",
            "Natural-language requests are not parsed in the MVP.",
        ]
    )


async def options_text(session: AsyncSession) -> str:
    options = await supported_options(session)
    if not options:
        return "No Slack-requestable automation options are configured."
    lines = ["*Supported automation options*"]
    current_app = ""
    for option in options:
        if option["app_key"] != current_app:
            current_app = option["app_key"]
            lines.append(f"\n*{option['app_name']}* (`{option['app_key']}`)")
        entitlement = option["entitlement"] or "account"
        lines.append(f"- `{option['action']}` {entitlement} -> `{option['recipe_key']}`")
    return "\n".join(lines)


async def tickets_text(session: AsyncSession, limit: int = 10) -> str:
    result = await session.execute(select(ServiceNowTicket).order_by(ServiceNowTicket.updated_at.desc()).limit(limit))
    tickets = list(result.scalars())
    if not tickets:
        return "No platform-tracked ServiceNow tickets found."
    lines = ["*Recent platform-tracked tickets*"]
    for ticket in tickets:
        origin = detect_ticket_origin(ticket)
        lines.append(
            f"- `{ticket.number}` | {origin} | ticket `{ticket.status}` | writeback `{ticket.writeback_status}`"
        )
    return "\n".join(lines)


async def status_text(session: AsyncSession, ticket_number: str) -> str:
    ticket = await get_ticket_by_number(session, ticket_number)
    jobs = await jobs_for_ticket(session, ticket)
    evidence_count = 0
    evidence_labels: list[str] = []
    for job in jobs:
        evidence_result = await session.execute(select(EvidenceArtifact).where(EvidenceArtifact.job_id == job.id))
        for artifact in evidence_result.scalars():
            evidence_count += 1
            if artifact.label:
                evidence_labels.append(artifact.label)
    origin = detect_ticket_origin(ticket)
    job_lines = [
        f"- `{job.id[:8]}` `{job.status}` `{job.recipe_key}` claimed_by=`{job.claimed_by_agent_id or '-'}`"
        for job in jobs
    ] or ["- no automation jobs queued yet"]
    return "\n".join(
        [
            f"*{ticket.number}* ({origin})",
            f"ServiceNow state: `{ticket.state or '-'}`",
            f"Platform ticket status: `{ticket.status}`",
            f"Writeback status: `{ticket.writeback_status}`",
            f"Requested by: {ticket.requestor or '-'}",
            "Jobs:",
            *job_lines,
            f"Evidence: {evidence_count} artifact(s){' - ' + ', '.join(sorted(set(evidence_labels))) if evidence_labels else ''}",
            f"Last error: {ticket.last_error or '-'}",
        ]
    )


def parse_key_value_text(text: str) -> dict[str, str]:
    parts = shlex.split(text)
    if parts and parts[0].lower() == "request":
        parts = parts[1:]
    fields: dict[str, str] = {}
    for part in parts:
        if "=" not in part:
            raise ConflictError("Slack mention shortcut must use key=value fields")
        key, value = part.split("=", 1)
        key = key.strip().lower()
        if not key:
            raise ConflictError("Slack mention shortcut contains an empty field name")
        fields[key] = value.strip()
    if not fields:
        raise ConflictError("Slack mention shortcut did not contain any key=value fields")
    return fields


async def create_access_request(
    session: AsyncSession,
    *,
    context: SlackContext,
    fields: dict[str, Any],
    settings: Settings | None = None,
) -> SlackAccessRequest:
    ensure_requester_allowed(context.user_id, settings)
    normalized = await normalize_and_validate_request(session, fields)
    preview = await build_preview_payload(session, normalized, context, fields)
    row = SlackAccessRequest(
        status=SlackAccessRequestStatus.PREVIEWED.value,
        workspace_id=context.workspace_id,
        channel_id=context.channel_id,
        channel_name=context.channel_name,
        user_id=context.user_id,
        user_name=context.user_name,
        message_ts=context.message_ts,
        thread_ts=context.thread_ts,
        input_payload={key: str(value) for key, value in fields.items()},
        normalized_payload=normalized,
        preview_payload=preview,
        confirmation_status="previewed",
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


async def create_access_request_from_file(
    session: AsyncSession,
    *,
    context: SlackContext,
    file_name: str,
    content: bytes,
    overrides: dict[str, Any] | None = None,
    settings: Settings | None = None,
) -> SlackAccessRequest:
    fields = parse_excel_access_request(file_name, content)
    fields.update({key: value for key, value in (overrides or {}).items() if str(value or "").strip()})
    fields["source"] = "slack_excel"
    fields["source_file_name"] = file_name
    return await create_access_request(session, context=context, fields=fields, settings=settings)


def parse_excel_access_request(file_name: str, content: bytes) -> dict[str, str]:
    try:
        rows = servicenow.parse_request_attachment(file_name, content)
    except servicenow.TicketParseError as exc:
        raise ConflictError(f"Slack Excel request file could not be parsed: {exc}") from exc
    if len(rows) != 1:
        raise ConflictError("Slack Excel intake supports exactly one request row per file in this release")
    row_number, fields = rows[0]
    parsed = normalize_slack_request_fields(fields)
    parsed["source_row"] = str(row_number)
    return parsed


def normalize_slack_request_fields(fields: dict[str, Any]) -> dict[str, Any]:
    normalized = {str(key).strip().lower(): value for key, value in fields.items() if str(key).strip()}
    app_value = str(
        normalized.get("app")
        or normalized.get("app_key")
        or normalized.get("application")
        or ""
    ).strip()
    if app_value:
        normalized["app"] = APP_ALIASES.get(normalize_alias(app_value), app_value)

    action_value = str(normalized.get("action") or "").strip()
    if action_value:
        normalized["action"] = ACTION_ALIASES.get(normalize_alias(action_value), action_value.lower())

    if normalized.get("user") and not normalized.get("employee"):
        normalized["employee"] = normalized["user"]
    if normalized.get("role") and normalize_alias(str(normalized["role"])) == "account" and normalized.get("action") == Action.DISABLE.value:
        normalized["role"] = ""
    return normalized


def normalize_alias(value: str) -> str:
    return " ".join(value.strip().lower().replace("_", " ").replace("-", " ").split())


def excel_template_text() -> str:
    required = ", ".join(f"`{column}`" for column in EXCEL_REQUEST_COLUMNS)
    optional = ", ".join(f"`{column}`" for column in OPTIONAL_EXCEL_REQUEST_COLUMNS)
    return (
        f"Excel columns: {required}. Optional: {optional}. "
        "Use one request row per file. For disable, set `action=disable` and leave `role` blank or `account`."
    )


async def download_private_file(url: str, *, settings: Settings | None = None) -> bytes:
    settings = settings or get_settings()
    if not settings.slack_bot_token:
        raise UpstreamError("AAP_SLACK_BOT_TOKEN is not configured")
    if not url.startswith("https://"):
        raise ConflictError("Slack file download URL is invalid")
    headers = {"Authorization": f"Bearer {settings.slack_bot_token}"}
    async with httpx.AsyncClient(timeout=30.0) as client:
        try:
            response = await client.get(url, headers=headers)
            response.raise_for_status()
        except httpx.TimeoutException as exc:
            raise UpstreamError("Slack file download timed out") from exc
        except httpx.HTTPStatusError as exc:
            raise UpstreamError(f"Slack file download returned HTTP {exc.response.status_code}") from exc
        except httpx.RequestError as exc:
            raise UpstreamError(f"Slack file download failed: {exc.__class__.__name__}") from exc
    return response.content


async def confirm_access_request(
    session: AsyncSession,
    request_id: str,
    *,
    settings: Settings | None = None,
) -> SlackAccessRequest:
    result = await session.execute(
        select(SlackAccessRequest).where(SlackAccessRequest.id == request_id).with_for_update()
    )
    row = result.scalar_one_or_none()
    if not row:
        raise NotFoundError(f"Slack access request '{request_id}' not found")
    if row.status in {
        SlackAccessRequestStatus.CONFIRMED.value,
        SlackAccessRequestStatus.SERVICENOW_CREATED.value,
        SlackAccessRequestStatus.INTAKE_SYNCED.value,
        SlackAccessRequestStatus.JOB_QUEUED.value,
        SlackAccessRequestStatus.COMPLETED.value,
        SlackAccessRequestStatus.ESCALATED.value,
    }:
        return row
    if row.status == SlackAccessRequestStatus.CANCELLED.value:
        raise ConflictError("cancelled Slack access request cannot be confirmed")

    row.status = SlackAccessRequestStatus.CONFIRMED.value
    row.confirmation_status = "confirmed"
    session.add(row)
    await session.commit()

    payload = build_servicenow_payload(row)
    try:
        created = await servicenow.create_incident_record(payload, settings=settings)
        number = servicenow._field(created, "number")  # noqa: SLF001 - local ServiceNow adapter helper.
        sys_id = servicenow._field(created, "sys_id")  # noqa: SLF001 - local ServiceNow adapter helper.
        row.servicenow_number = number
        row.servicenow_sys_id = sys_id
        row.status = SlackAccessRequestStatus.SERVICENOW_CREATED.value
        row.last_error = ""
        session.add(row)
        await session.commit()
    except Exception as exc:
        row.status = SlackAccessRequestStatus.FAILED.value
        row.last_error = str(exc)
        session.add(row)
        await session.commit()
        raise

    try:
        sync_result = await servicenow.sync_ticket_by_number_or_sys_id(
            session,
            number=row.servicenow_number or None,
            sys_id=row.servicenow_sys_id or None,
            settings=settings,
        )
        await refresh_access_request_from_ticket(session, row)
        preview = dict(row.preview_payload or {})
        preview["targeted_intake"] = sync_result
        row.preview_payload = preview
        session.add(row)
        await session.commit()
    except Exception as exc:
        row.last_error = f"targeted intake failed; normal polling will retry: {exc}"
        session.add(row)
        await session.commit()
    await session.refresh(row)
    return row


async def cancel_access_request(session: AsyncSession, request_id: str) -> SlackAccessRequest:
    row = await get_access_request(session, request_id)
    if row.servicenow_number:
        raise ConflictError("Slack access request already has a ServiceNow ticket")
    row.status = SlackAccessRequestStatus.CANCELLED.value
    row.confirmation_status = "cancelled"
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


async def get_access_request(session: AsyncSession, request_id: str) -> SlackAccessRequest:
    row = await session.get(SlackAccessRequest, request_id)
    if not row:
        raise NotFoundError(f"Slack access request '{request_id}' not found")
    return row


async def normalize_and_validate_request(session: AsyncSession, fields: dict[str, Any]) -> dict[str, Any]:
    fields = normalize_slack_request_fields(fields)
    fields = await expand_request_option_fields(session, fields)
    normalized = servicenow.normalize_automation_request(fields)
    reason = str(fields.get("reason") or fields.get("business_reason") or "").strip()
    if not reason:
        raise ConflictError("business reason is required")
    normalized["reason"] = reason
    options = await supported_options(session)
    action = normalized["action"]
    role = normalized.get("role", "")
    app_key = normalized["app_key"]
    for option in options:
        if option["app_key"] != app_key or option["action"] != action:
            continue
        if action == Action.DISABLE.value or str(option["entitlement"]).lower() == role.lower():
            normalized["recipe_key"] = option["recipe_key"]
            normalized["entitlement_type"] = option["entitlement_type"]
            normalized["option_label"] = option["label"]
            return normalized
    raise ConflictError(f"unsupported Slack automation option: app={app_key} action={action} entitlement={role or 'account'}")


async def build_preview_payload(
    session: AsyncSession,
    normalized: dict[str, Any],
    context: SlackContext,
    original_fields: dict[str, Any],
) -> dict[str, Any]:
    result = await session.execute(select(TargetApplication).where(TargetApplication.app_key == normalized["app_key"]))
    app = result.scalar_one_or_none()
    app_name = app.display_name if app else normalized["app_key"]
    expected = [
        "Create ServiceNow ticket",
        "Run ServiceNow intake",
        "Queue one automation job",
        f"Bot performs {normalized['action']} for {normalized.get('role') or 'account'}",
        "Upload evidence",
        "Write back final ServiceNow state",
    ]
    return {
        "title": "Confirm and create ServiceNow ticket",
        "application": app_name,
        "app_key": normalized["app_key"],
        "target_user": normalized["employee_id"],
        "action": normalized["action"],
        "entitlement": normalized.get("role", ""),
        "entitlement_type": normalized.get("entitlement_type", "role"),
        "recipe_key": normalized["recipe_key"],
        "expected_automation": expected,
        "requester": {"slack_user_id": context.user_id, "slack_user_name": context.user_name},
        "source": {
            "workspace_id": context.workspace_id,
            "channel_id": context.channel_id,
            "channel_name": context.channel_name,
            "message_ts": context.message_ts,
            "thread_ts": context.thread_ts,
        },
        "business_reason": normalized.get("reason", ""),
        "raw_input": {key: str(value) for key, value in original_fields.items()},
    }


def preview_text(row: SlackAccessRequest) -> str:
    preview = row.preview_payload or {}
    lines = [
        "*Confirm access automation request*",
        f"Application: {preview.get('application', '-')}",
        f"Target user: `{preview.get('target_user', '-')}`",
        f"Action: `{preview.get('action', '-')}`",
        f"Entitlement: `{preview.get('entitlement') or 'account'}`",
        f"Business reason: {preview.get('business_reason', '-')}",
        "",
        "Expected automation:",
    ]
    lines.extend(f"- {step}" for step in preview.get("expected_automation", []))
    lines.append("")
    lines.append('Use "Confirm and create ServiceNow ticket" to continue. This is not access approval.')
    return "\n".join(lines)


def build_servicenow_payload(row: SlackAccessRequest) -> dict[str, Any]:
    normalized = row.normalized_payload or {}
    source = str(normalized.get("source") or REQUEST_SOURCE)
    description = "\n".join(
        [
            "IAM POC Slack automation request.",
            f"source={source}",
            f"slack_request_id={row.id}",
            f"slack_workspace_id={row.workspace_id}",
            f"slack_channel_id={row.channel_id}",
            f"slack_user_id={row.user_id}",
            f"requested_by={row.user_name or row.user_id}",
            f"app={normalized.get('app_key', '')}",
            f"employee={normalized.get('employee_id', '')}",
            f"email={normalized.get('email', '')}",
            f"action={normalized.get('action', '')}",
            f"role={normalized.get('role', '')}",
            f"reason={normalized.get('reason', '')}",
            f"target_bot={normalized.get('target_bot', '')}",
            f"source_file_name={row.input_payload.get('source_file_name', '') if row.input_payload else ''}",
            f"source_row={row.input_payload.get('source_row', '') if row.input_payload else ''}",
        ]
    )
    short_description = (
        "IAM POC | "
        f"app={normalized.get('app_key', '')} | "
        f"employee={normalized.get('employee_id', '')} | "
        f"action={normalized.get('action', '')} | "
        f"role={normalized.get('role', '')} | "
        f"source={source}"
    )
    return {
        "short_description": short_description,
        "description": description,
        "category": "inquiry",
        "impact": "3",
        "urgency": "3",
        "work_notes": f"Created from Slack access request {row.id}.",
    }


async def refresh_access_request_from_ticket(session: AsyncSession, row: SlackAccessRequest) -> bool:
    if not row.servicenow_number and not row.servicenow_sys_id:
        return False
    stmt = select(ServiceNowTicket)
    if row.servicenow_number:
        stmt = stmt.where(ServiceNowTicket.number == row.servicenow_number)
    else:
        stmt = stmt.where(ServiceNowTicket.sys_id == row.servicenow_sys_id)
    ticket = (await session.execute(stmt)).scalar_one_or_none()
    if not ticket:
        return False
    previous_status = row.status
    previous_job_ids = list(row.created_job_ids or [])
    row.created_job_ids = ticket.created_job_ids
    if ticket.created_job_ids:
        row.status = SlackAccessRequestStatus.JOB_QUEUED.value
    elif ticket.status in {"synced", "parsed"}:
        row.status = SlackAccessRequestStatus.INTAKE_SYNCED.value
    if ticket.status == "closed":
        row.status = SlackAccessRequestStatus.COMPLETED.value
    if ticket.status == "escalated":
        row.status = SlackAccessRequestStatus.ESCALATED.value
    return previous_status != row.status or previous_job_ids != list(row.created_job_ids or [])


async def refresh_access_requests_for_ticket(session: AsyncSession, ticket: ServiceNowTicket) -> bool:
    result = await session.execute(
        select(SlackAccessRequest).where(
            (SlackAccessRequest.servicenow_number == ticket.number)
            | (SlackAccessRequest.servicenow_sys_id == ticket.sys_id)
        )
    )
    changed = False
    for row in result.scalars():
        changed = await refresh_access_request_from_ticket(session, row) or changed
    return changed


async def get_ticket_by_number(session: AsyncSession, ticket_number: str) -> ServiceNowTicket:
    result = await session.execute(select(ServiceNowTicket).where(ServiceNowTicket.number == ticket_number))
    ticket = result.scalar_one_or_none()
    if not ticket:
        raise NotFoundError(f"ServiceNow ticket '{ticket_number}' not found")
    return ticket


async def jobs_for_ticket(session: AsyncSession, ticket: ServiceNowTicket) -> list[AutomationJob]:
    job_ids = [job_id for job_id in ticket.created_job_ids if isinstance(job_id, str)]
    if not job_ids:
        return []
    result = await session.execute(select(AutomationJob).where(AutomationJob.id.in_(job_ids)).order_by(AutomationJob.created_at))
    return list(result.scalars())


def detect_ticket_origin(ticket: ServiceNowTicket) -> str:
    parsed = ticket.parsed_payload or {}
    requests = parsed.get("requests") if isinstance(parsed, dict) else None
    if isinstance(requests, list):
        for request in requests:
            if isinstance(request, dict) and request.get("source") == REQUEST_SOURCE:
                return "Slack"
    raw_text = f"{ticket.short_description}\n{ticket.description}".lower()
    if "source=slack" in raw_text or "slack_request_id=" in raw_text:
        return "Slack"
    if "iam poc" in raw_text:
        return "ServiceNow"
    return "ServiceNow"


async def ensure_ticket_thread(
    session: AsyncSession,
    ticket: ServiceNowTicket,
    *,
    settings: Settings | None = None,
) -> SlackTicketThread | None:
    settings = settings or get_settings()
    if not settings.slack_enabled or not settings.slack_live_feed_channel_id:
        return None
    result = await session.execute(select(SlackTicketThread).where(SlackTicketThread.ticket_number == ticket.number))
    thread = result.scalar_one_or_none()
    if thread:
        return thread
    thread = SlackTicketThread(
        ticket_number=ticket.number,
        servicenow_sys_id=ticket.sys_id,
        origin=detect_ticket_origin(ticket),
        channel_id=settings.slack_live_feed_channel_id,
        latest_status=ticket.status,
    )
    session.add(thread)
    await session.flush()
    await enqueue_outbox(
        session,
        operation=SlackOutboxOperation.POST_PARENT,
        channel_id=thread.channel_id,
        ticket_number=ticket.number,
        event_source_type="servicenow_ticket",
        event_source_id=ticket.id,
        payload={"text": parent_message_text(ticket, thread.origin), "thread_id": thread.id},
    )
    return thread


async def enqueue_ticket_event_milestone(
    session: AsyncSession,
    ticket: ServiceNowTicket,
    event: ServiceNowTicketEvent,
    *,
    settings: Settings | None = None,
) -> None:
    await refresh_access_requests_for_ticket(session, ticket)
    if event.event_type == "synced":
        return
    try:
        thread = await ensure_ticket_thread(session, ticket, settings=settings)
        if not thread:
            return
        thread.latest_status = ticket.status
        thread.servicenow_sys_id = ticket.sys_id
        session.add(thread)
        text = ticket_event_text(ticket, event)
        await enqueue_outbox(
            session,
            operation=SlackOutboxOperation.POST_THREAD_REPLY,
            channel_id=thread.channel_id,
            ticket_number=ticket.number,
            parent_message_ts=thread.parent_message_ts,
            thread_ts=thread.thread_ts or thread.parent_message_ts,
            event_source_type="servicenow_ticket_event",
            event_source_id=event.id,
            payload={"text": text, "thread_id": thread.id},
        )
        await enqueue_outbox(
            session,
            operation=SlackOutboxOperation.UPDATE_PARENT,
            channel_id=thread.channel_id,
            ticket_number=ticket.number,
            parent_message_ts=thread.parent_message_ts,
            thread_ts=thread.thread_ts,
            event_source_type="servicenow_ticket",
            event_source_id=ticket.id,
            payload={"text": parent_message_text(ticket, thread.origin), "thread_id": thread.id},
        )
    except Exception:
        LOGGER.exception("failed to enqueue Slack ticket milestone")


async def enqueue_job_event_milestone(
    session: AsyncSession,
    job: AutomationJob,
    *,
    event_source_id: str,
    event_type: str,
    message: str,
    settings: Settings | None = None,
) -> None:
    if event_type not in SLACK_JOB_MILESTONE_EVENT_TYPES:
        return
    try:
        source_ref = job.source_ref or {}
        number = source_ref.get("number")
        if not number:
            return
        result = await session.execute(select(ServiceNowTicket).where(ServiceNowTicket.number == str(number)))
        ticket = result.scalar_one_or_none()
        if not ticket:
            return
        thread = await ensure_ticket_thread(session, ticket, settings=settings)
        if not thread:
            return
        await enqueue_outbox(
            session,
            operation=SlackOutboxOperation.POST_THREAD_REPLY,
            channel_id=thread.channel_id,
            ticket_number=ticket.number,
            parent_message_ts=thread.parent_message_ts,
            thread_ts=thread.thread_ts or thread.parent_message_ts,
            event_source_type="automation_job_event",
            event_source_id=event_source_id,
            payload={
                "text": f"`{event_type}` job `{job.id[:8]}` `{job.recipe_key}`: {message or job.status}",
                "thread_id": thread.id,
            },
        )
    except Exception:
        LOGGER.exception("failed to enqueue Slack job milestone")


async def enqueue_outbox(
    session: AsyncSession,
    *,
    operation: SlackOutboxOperation,
    channel_id: str,
    payload: dict[str, Any],
    ticket_number: str = "",
    parent_message_ts: str = "",
    thread_ts: str = "",
    event_source_type: str = "",
    event_source_id: str = "",
) -> SlackOutboxItem:
    item = SlackOutboxItem(
        status=SlackOutboxStatus.PENDING.value,
        event_source_type=event_source_type,
        event_source_id=event_source_id,
        ticket_number=ticket_number,
        channel_id=channel_id,
        parent_message_ts=parent_message_ts,
        thread_ts=thread_ts,
        operation=operation.value,
        payload=payload,
        attempts=0,
    )
    session.add(item)
    await session.flush()
    return item


async def process_outbox_once(
    session: AsyncSession,
    *,
    client: SlackWebApiClient | None = None,
    settings: Settings | None = None,
    limit: int = 25,
) -> int:
    settings = settings or get_settings()
    client = client or SlackWebApiClient(settings.slack_bot_token)
    now = utcnow()
    result = await session.execute(
        select(SlackOutboxItem)
        .where(
            SlackOutboxItem.status.in_([SlackOutboxStatus.PENDING.value, SlackOutboxStatus.RETRY_SCHEDULED.value]),
            (SlackOutboxItem.next_attempt_at.is_(None)) | (SlackOutboxItem.next_attempt_at <= now),
        )
        .order_by(SlackOutboxItem.created_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    items = list(result.scalars())
    sent = 0
    for item in items:
        item.status = SlackOutboxStatus.SENDING.value
        item.attempts += 1
        session.add(item)
        await session.flush()
        try:
            response = await deliver_outbox_item(session, item, client)
        except Exception as exc:
            await mark_outbox_failure(session, item, exc, settings=settings)
            continue
        item.status = SlackOutboxStatus.SENT.value
        item.sent_at = utcnow()
        item.last_error = ""
        if response:
            payload = dict(item.payload or {})
            payload["slack_response"] = response
            item.payload = payload
        session.add(item)
        sent += 1
    await session.commit()
    return sent


async def deliver_outbox_item(
    session: AsyncSession,
    item: SlackOutboxItem,
    client: SlackWebApiClient,
) -> dict[str, Any]:
    payload = item.payload or {}
    text = str(payload.get("text", ""))
    if item.operation == SlackOutboxOperation.POST_PARENT.value:
        response = await client.call("chat.postMessage", {"channel": item.channel_id, "text": text})
        ts = str(response.get("ts", ""))
        item.parent_message_ts = ts
        item.thread_ts = ts
        await update_thread_after_parent_post(session, item, ts)
        return response
    if item.operation == SlackOutboxOperation.POST_THREAD_REPLY.value:
        thread_ts = item.thread_ts or await resolve_thread_ts(session, item)
        response = await client.call("chat.postMessage", {"channel": item.channel_id, "text": text, "thread_ts": thread_ts})
        return response
    if item.operation == SlackOutboxOperation.UPDATE_PARENT.value:
        parent_ts = item.parent_message_ts or await resolve_parent_ts(session, item)
        if not parent_ts:
            raise ConflictError("Slack parent message timestamp is not available yet")
        response = await client.call("chat.update", {"channel": item.channel_id, "ts": parent_ts, "text": text})
        return response
    if item.operation == SlackOutboxOperation.EPHEMERAL_RESPONSE.value:
        response = await client.call(
            "chat.postEphemeral",
            {"channel": item.channel_id, "user": payload.get("user"), "text": text},
        )
        return response
    raise ConflictError(f"unsupported Slack outbox operation '{item.operation}'")


async def mark_outbox_failure(
    session: AsyncSession,
    item: SlackOutboxItem,
    exc: Exception,
    *,
    settings: Settings,
) -> None:
    message = str(exc)
    item.last_error = message
    retry_after = parse_retry_after(message)
    if item.attempts >= settings.slack_outbox_max_attempts:
        item.status = SlackOutboxStatus.FAILED.value
        item.next_attempt_at = None
    else:
        item.status = SlackOutboxStatus.RETRY_SCHEDULED.value
        delay = retry_after or min(60 * item.attempts, 300)
        item.next_attempt_at = utcnow() + timedelta(seconds=delay)
    session.add(item)


def parse_retry_after(message: str) -> int | None:
    marker = "retry_after="
    if marker not in message:
        return None
    value = message.split(marker, 1)[1].split()[0].strip(";,.")
    try:
        return int(value)
    except ValueError:
        return None


async def update_thread_after_parent_post(session: AsyncSession, item: SlackOutboxItem, ts: str) -> None:
    thread_id = (item.payload or {}).get("thread_id")
    if not thread_id:
        return
    thread = await session.get(SlackTicketThread, str(thread_id))
    if not thread:
        return
    thread.parent_message_ts = ts
    thread.thread_ts = ts
    session.add(thread)


async def resolve_thread_ts(session: AsyncSession, item: SlackOutboxItem) -> str:
    if item.thread_ts:
        return item.thread_ts
    thread_id = (item.payload or {}).get("thread_id")
    if thread_id:
        thread = await session.get(SlackTicketThread, str(thread_id))
        if thread and (thread.thread_ts or thread.parent_message_ts):
            return thread.thread_ts or thread.parent_message_ts
    if item.ticket_number:
        result = await session.execute(select(SlackTicketThread).where(SlackTicketThread.ticket_number == item.ticket_number))
        thread = result.scalar_one_or_none()
        if thread and (thread.thread_ts or thread.parent_message_ts):
            return thread.thread_ts or thread.parent_message_ts
    raise ConflictError("Slack thread timestamp is not available yet")


async def resolve_parent_ts(session: AsyncSession, item: SlackOutboxItem) -> str:
    if item.parent_message_ts:
        return item.parent_message_ts
    thread_id = (item.payload or {}).get("thread_id")
    if thread_id:
        thread = await session.get(SlackTicketThread, str(thread_id))
        if thread and thread.parent_message_ts:
            return thread.parent_message_ts
    if item.ticket_number:
        result = await session.execute(select(SlackTicketThread).where(SlackTicketThread.ticket_number == item.ticket_number))
        thread = result.scalar_one_or_none()
        if thread and thread.parent_message_ts:
            return thread.parent_message_ts
    return ""


def parent_message_text(ticket: ServiceNowTicket, origin: str) -> str:
    summary = summarize_ticket_request(ticket)
    return f"`{ticket.number}` | {origin} | {summary} | `{ticket.status}`"


def summarize_ticket_request(ticket: ServiceNowTicket) -> str:
    parsed = ticket.parsed_payload or {}
    requests = parsed.get("requests") if isinstance(parsed, dict) else None
    if isinstance(requests, list) and requests:
        request = requests[0]
        if isinstance(request, dict):
            role = request.get("role") or "account"
            return f"{request.get('app_key', 'app')} {request.get('action', 'action')} {role} for {request.get('employee_id', 'user')}"
    return ticket.short_description[:120] if ticket.short_description else "request"


def ticket_event_text(ticket: ServiceNowTicket, event: ServiceNowTicketEvent) -> str:
    if event.event_type == "parse_failed":
        return f"`{ticket.number}` parse failed: {event.message}"
    if event.event_type == "job_queued":
        job_id = (event.payload or {}).get("job_id", "")
        return f"`{ticket.number}` job queued `{str(job_id)[:8]}`"
    if event.event_type in {"closed", "escalated", "writeback_failed"}:
        return f"`{ticket.number}` {event.event_type}: {event.message}"
    return f"`{ticket.number}` {event.event_type}: {event.message}"
