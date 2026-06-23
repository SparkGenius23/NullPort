from __future__ import annotations

import csv
from dataclasses import dataclass
import io
import os
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlparse
import xml.etree.ElementTree as ET
import zipfile

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.base import utcnow
from app.db.models import AutomationAgent, AutomationJob, ServiceNowTicket, ServiceNowTicketEvent, TargetApplication
from app.domain.enums import Action, JobStatus, TERMINAL_JOB_STATUSES
from app.domain.schemas import JobCreate
from app.services.applications import MAINFRAME_APP_KEY, PAYROLL_APP_KEY, ensure_mainframe_demo_application, ensure_payroll_demo_application
from app.services.exceptions import ConflictError, NotFoundError, UpstreamError
from app.services.jobs import create_job


FIELD_RE = re.compile(r"(?:^|[|\n\r])[ \t]*([a-zA-Z_]+)[ \t]*=[ \t]*([^|\n\r]*)")
ATTACHMENT_EXTENSIONS = (".csv", ".xlsx")
SUCCESS_WRITEBACK_STATUSES = {
    JobStatus.SUCCEEDED.value,
    JobStatus.ALREADY_PRESENT.value,
    JobStatus.ALREADY_ABSENT.value,
}
CORRELATION_FIELDS = (
    "source",
    "slack_request_id",
    "slack_workspace_id",
    "slack_channel_id",
    "slack_user_id",
    "requested_by",
    "reason",
)


@dataclass(frozen=True)
class ServiceNowRuntimeConfig:
    instance_url: str
    username: str
    password: str
    table: str
    assignment_query: str
    limit: int


async def _enqueue_slack_ticket_event(
    session: AsyncSession,
    ticket: ServiceNowTicket,
    event: ServiceNowTicketEvent,
) -> None:
    try:
        await session.flush()
        from app.services import slack

        await slack.enqueue_ticket_event_milestone(session, ticket, event)
    except Exception:
        # Slack is visibility-only; never fail intake/writeback because Slack failed.
        pass


def get_runtime_config(settings: Settings | None = None) -> ServiceNowRuntimeConfig:
    settings = settings or get_settings()
    load_legacy_env_files()
    instance_url = _setting_or_env(
        settings,
        "servicenow_instance_url",
        "AAP_SERVICENOW_INSTANCE_URL",
        "SN_INSTANCE",
        "SERVICENOW_INSTANCE",
    )
    username = _setting_or_env(
        settings,
        "servicenow_username",
        "AAP_SERVICENOW_USERNAME",
        "SN_USER",
        "SERVICENOW_USER",
    )
    password = _setting_or_env(
        settings,
        "servicenow_password",
        "AAP_SERVICENOW_PASSWORD",
        "SN_PASS",
        "SERVICENOW_PASS",
    )
    table = _setting_or_env(settings, "servicenow_table", "AAP_SERVICENOW_TABLE")
    assignment_query = _setting_or_env(
        settings,
        "servicenow_assignment_query",
        "AAP_SERVICENOW_ASSIGNMENT_QUERY",
    )
    limit = int(
        _setting_or_env(
            settings,
            "servicenow_limit",
            "AAP_SERVICENOW_LIMIT",
        )
    )
    if not instance_url:
        raise ConflictError("AAP_SERVICENOW_INSTANCE_URL is not configured")
    if not username or not password:
        raise ConflictError("ServiceNow username/password are required")

    return ServiceNowRuntimeConfig(
        instance_url=normalize_instance(instance_url),
        username=username,
        password=password,
        table=table,
        assignment_query=assignment_query,
        limit=limit,
    )


def connection_summary(settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    load_legacy_env_files()
    instance_url = _setting_or_env(
        settings,
        "servicenow_instance_url",
        "AAP_SERVICENOW_INSTANCE_URL",
        "SN_INSTANCE",
        "SERVICENOW_INSTANCE",
    )
    username = _setting_or_env(
        settings,
        "servicenow_username",
        "AAP_SERVICENOW_USERNAME",
        "SN_USER",
        "SERVICENOW_USER",
    )
    password = _setting_or_env(
        settings,
        "servicenow_password",
        "AAP_SERVICENOW_PASSWORD",
        "SN_PASS",
        "SERVICENOW_PASS",
    )
    table = _setting_or_env(settings, "servicenow_table", "AAP_SERVICENOW_TABLE")
    assignment_query = _setting_or_env(
        settings,
        "servicenow_assignment_query",
        "AAP_SERVICENOW_ASSIGNMENT_QUERY",
    )
    limit = int(
        _setting_or_env(
            settings,
            "servicenow_limit",
            "AAP_SERVICENOW_LIMIT",
        )
    )
    return {
        "configured": bool(
            instance_url
            and username
            and password
        ),
        "instance_url": normalize_instance(instance_url) if instance_url else "",
        "table": table,
        "assignment_query": assignment_query,
        "limit": limit,
        "username_configured": bool(username),
    }


async def test_connection(settings: Settings | None = None) -> dict[str, Any]:
    cfg = get_runtime_config(settings)
    records = await _fetch_records(cfg, limit=1)
    return {
        "ok": True,
        "message": f"Connected to {cfg.instance_url}; table {cfg.table} returned {len(records)} record(s).",
        "records_seen": len(records),
    }


async def sync_tickets(session: AsyncSession, settings: Settings | None = None) -> dict[str, Any]:
    cfg = get_runtime_config(settings)
    records = await _fetch_records(cfg, limit=cfg.limit)
    created = 0
    updated = 0

    for record in records:
        change = await upsert_ticket_snapshot(session, cfg, record)
        if change == "created":
            created += 1
        elif change == "updated":
            updated += 1

    await session.commit()
    parsed, queued = await process_ticket_queue(session, cfg=cfg)
    return {
        "ok": True,
        "fetched": len(records),
        "created": created,
        "updated": updated,
        "parsed": parsed,
        "queued": queued,
        "writebacks": 0,
        "message": (
            f"Fetched {len(records)} ServiceNow ticket(s); "
            f"parsed {parsed}; queued {queued}; writeback worker will update ServiceNow separately."
        ),
    }


async def upsert_ticket_snapshot(session: AsyncSession, cfg: ServiceNowRuntimeConfig, record: dict[str, Any]) -> str:
    number = _field(record, "number")
    if not number:
        return "skipped"
    sys_id = _field(record, "sys_id")

    result = await session.execute(select(ServiceNowTicket).where(ServiceNowTicket.number == number))
    ticket = result.scalar_one_or_none()
    new_values = {
        "sys_id": sys_id or (ticket.sys_id if ticket is not None else ""),
        "table_name": cfg.table,
        "requestor": _field(record, "requested_for") or _field(record, "opened_by"),
        "short_description": _field(record, "short_description"),
        "description": _field(record, "description"),
        "state": _field(record, "state"),
        "assignment_group": _field(record, "assignment_group"),
    }
    if ticket is None:
        change = "created"
        ticket = ServiceNowTicket(number=number, sys_id=sys_id, table_name=cfg.table)
        session.add(ticket)
        await session.flush()
        discovered_event = ServiceNowTicketEvent(
            ticket_id=ticket.id,
            event_type="discovered",
            message="ticket discovered from ServiceNow polling",
            payload={"source": "servicenow"},
        )
        session.add(discovered_event)
    else:
        material_changes = {
            field: {"before": getattr(ticket, field), "after": value}
            for field, value in new_values.items()
            if getattr(ticket, field) != value
        }
        change = "updated" if material_changes else "unchanged"

    ticket.sys_id = new_values["sys_id"] or ticket.sys_id
    ticket.table_name = new_values["table_name"]
    ticket.requestor = new_values["requestor"]
    ticket.short_description = new_values["short_description"]
    ticket.description = new_values["description"]
    ticket.state = new_values["state"]
    ticket.assignment_group = new_values["assignment_group"]
    ticket.raw = record
    if ticket.status not in {"job_queued", "writeback_pending", "closed", "escalated"}:
        ticket.status = "synced"
    ticket.last_seen_at = utcnow()

    if change == "unchanged":
        return change

    synced_event = ServiceNowTicketEvent(
        ticket_id=ticket.id,
        event_type="synced",
        message="ticket snapshot refreshed from ServiceNow",
        payload={
            "state": ticket.state,
            "assignment_group": ticket.assignment_group,
            "short_description": ticket.short_description,
            "description": ticket.description,
            "changed_fields": material_changes if change == "updated" else {},
        },
    )
    session.add(synced_event)
    await _enqueue_slack_ticket_event(session, ticket, synced_event)
    return change


async def sync_ticket_by_number_or_sys_id(
    session: AsyncSession,
    *,
    number: str | None = None,
    sys_id: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    if not number and not sys_id:
        raise ConflictError("number or sys_id is required")

    cfg = get_runtime_config(settings)
    if sys_id:
        records = await _fetch_records_by_query(cfg, f"sys_id={sys_id}", limit=1)
    else:
        records = await _fetch_records_by_query(cfg, f"number={number}", limit=1)

    if not records:
        raise NotFoundError("ServiceNow ticket not found")

    await upsert_ticket_snapshot(session, cfg, records[0])
    await session.commit()
    parsed, queued = await process_ticket_queue(session, cfg=cfg, limit=1, number=number, sys_id=sys_id)
    return {
        "ok": True,
        "fetched": len(records),
        "created": 0,
        "updated": 1,
        "parsed": parsed,
        "queued": queued,
        "writebacks": 0,
        "message": f"Synced ServiceNow ticket {number or sys_id}; parsed {parsed}; queued {queued}.",
    }


async def list_tickets(session: AsyncSession, limit: int = 100) -> list[ServiceNowTicket]:
    result = await session.execute(
        select(ServiceNowTicket).order_by(ServiceNowTicket.created_at.desc()).limit(limit)
    )
    return list(result.scalars())


async def get_ticket(session: AsyncSession, ticket_id: str) -> ServiceNowTicket:
    ticket = await session.get(ServiceNowTicket, ticket_id)
    if not ticket:
        raise NotFoundError(f"ServiceNow ticket '{ticket_id}' not found")
    return ticket


async def list_ticket_events(session: AsyncSession, ticket_id: str) -> list[ServiceNowTicketEvent]:
    await get_ticket(session, ticket_id)
    result = await session.execute(
        select(ServiceNowTicketEvent)
        .where(ServiceNowTicketEvent.ticket_id == ticket_id)
        .order_by(ServiceNowTicketEvent.created_at)
    )
    return list(result.scalars())


async def process_ticket_queue(
    session: AsyncSession,
    *,
    cfg: ServiceNowRuntimeConfig | None = None,
    settings: Settings | None = None,
    limit: int = 100,
    number: str | None = None,
    sys_id: str | None = None,
) -> tuple[int, int]:
    await ensure_payroll_demo_application(session)
    await ensure_mainframe_demo_application(session)
    skipped_statuses = ["job_queued", "writeback_pending", "closed", "escalated"]
    if not number and not sys_id:
        skipped_statuses.append("parse_failed")
    stmt = select(ServiceNowTicket).where(ServiceNowTicket.status.not_in(skipped_statuses))
    if number:
        stmt = stmt.where(ServiceNowTicket.number == number)
    if sys_id:
        stmt = stmt.where(ServiceNowTicket.sys_id == sys_id)
    result = await session.execute(
        stmt.order_by(ServiceNowTicket.created_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    tickets = list(result.scalars())
    parsed = 0
    queued = 0

    for ticket in tickets:
        if ticket.created_job_ids:
            continue

        existing_job = await find_existing_job_for_ticket(session, ticket)
        if existing_job:
            ticket.created_job_ids = [existing_job.id]
            ticket.status = "job_queued"
            ticket.writeback_status = "waiting_for_job"
            session.add(
                ServiceNowTicketEvent(
                    ticket_id=ticket.id,
                    event_type="job_queued",
                    message="existing job linked to ticket",
                    payload={"job_id": existing_job.id},
                )
            )
            queued += 1
            continue

        try:
            payloads = await parse_ticket_requests(session, ticket, cfg=cfg, settings=settings)
        except TicketParseError as exc:
            ticket.status = "parse_failed"
            ticket.last_error = str(exc)
            event = ServiceNowTicketEvent(
                ticket_id=ticket.id,
                event_type="parse_failed",
                message=str(exc),
                payload={
                    "short_description": ticket.short_description,
                    "description": ticket.description,
                },
            )
            session.add(event)
            await _enqueue_slack_ticket_event(session, ticket, event)
            continue

        parsed += len(payloads)
        ticket.parsed_payload = {"requests": payloads, "request_count": len(payloads)}
        ticket.last_error = ""
        event = ServiceNowTicketEvent(
            ticket_id=ticket.id,
            event_type="parsed",
            message=f"{len(payloads)} automation request(s) parsed",
            payload={"requests": payloads},
        )
        session.add(event)
        await _enqueue_slack_ticket_event(session, ticket, event)

        created_job_ids: list[str] = []
        for payload in payloads:
            target_agent_id = await resolve_target_agent_id(session, payload.get("target_bot", ""))
            source_ref = {
                "ticket_id": ticket.id,
                "number": ticket.number,
                "sys_id": ticket.sys_id,
                "table": ticket.table_name,
            }
            if payload.get("source"):
                source_ref["request_source"] = payload["source"]
            for field in CORRELATION_FIELDS:
                if payload.get(field):
                    source_ref[field] = payload[field]
            job = await create_job(
                session,
                JobCreate(
                    app_key=payload["app_key"],
                    action=Action(payload["action"]),
                    user_ref={
                        "employee_id": payload["employee_id"],
                        "email": payload.get("email", ""),
                    },
                    entitlement_ref={"role": payload.get("role", "")},
                    payload={"servicenow": payload},
                    recipe_key=payload["recipe_key"],
                    source_type="servicenow",
                    source_ref=source_ref,
                    requested_by=ticket.requestor,
                    approval_ref=ticket.number,
                    priority=10,
                    target_agent_id=target_agent_id,
                ),
                commit=False,
            )
            created_job_ids.append(job.id)
            event = ServiceNowTicketEvent(
                ticket_id=ticket.id,
                event_type="job_queued",
                message=f"automation job queued for {payload['employee_id']}",
                payload={"job_id": job.id, "recipe_key": job.recipe_key, "request": payload},
            )
            session.add(event)
            await _enqueue_slack_ticket_event(session, ticket, event)

        ticket.created_job_ids = created_job_ids
        ticket.status = "job_queued"
        ticket.writeback_status = "waiting_for_job"
        event = ServiceNowTicketEvent(
            ticket_id=ticket.id,
            event_type="writeback_pending",
            message="ServiceNow writeback will run after bot completion",
            payload={"job_ids": created_job_ids},
        )
        session.add(event)
        await _enqueue_slack_ticket_event(session, ticket, event)
        queued += len(created_job_ids)

    await session.commit()
    return parsed, queued


async def process_completed_ticket_writebacks(
    session: AsyncSession,
    *,
    settings: Settings | None = None,
    cfg: ServiceNowRuntimeConfig | None = None,
    limit: int = 100,
    ticket_id: str | None = None,
    number: str | None = None,
    job_id: str | None = None,
    include_failed: bool = False,
) -> int:
    cfg = cfg or get_runtime_config(settings)
    eligible_statuses = ["job_queued", "writeback_pending"]
    if include_failed:
        eligible_statuses.append("writeback_failed")
    conditions = [
        ServiceNowTicket.status.in_(eligible_statuses),
        ServiceNowTicket.writeback_status != "complete",
    ]
    if ticket_id:
        conditions.append(ServiceNowTicket.id == ticket_id)
    if number:
        conditions.append(ServiceNowTicket.number == number)
    result = await session.execute(
        select(ServiceNowTicket)
        .where(*conditions)
        .order_by(ServiceNowTicket.updated_at)
        .limit(limit)
    )
    writebacks = 0
    for ticket in result.scalars():
        job_ids = [created_job_id for created_job_id in ticket.created_job_ids if isinstance(created_job_id, str)]
        if job_id and job_id not in job_ids:
            continue
        if not job_ids:
            continue
        jobs_result = await session.execute(select(AutomationJob).where(AutomationJob.id.in_(job_ids)))
        jobs = list(jobs_result.scalars())
        if len(jobs) != len(job_ids):
            continue
        statuses = {job.status for job in jobs}
        if any(JobStatus(status) not in TERMINAL_JOB_STATUSES for status in statuses):
            continue

        if ticket.writeback_status != "queued":
            ticket.writeback_status = "queued"
            session.add(
                ServiceNowTicketEvent(
                    ticket_id=ticket.id,
                    event_type="writeback_queued",
                    message="terminal bot result queued for ServiceNow writeback",
                    payload={"job_ids": job_ids, "statuses": sorted(statuses)},
                )
            )

        success = statuses.issubset(SUCCESS_WRITEBACK_STATUSES)
        payload = build_writeback_payload(ticket, jobs, success=success)
        ticket.writeback_status = "in_progress"
        session.add(
            ServiceNowTicketEvent(
                ticket_id=ticket.id,
                event_type="writeback_started",
                message="sending ServiceNow work note and state update",
                payload={"job_ids": job_ids},
            )
        )
        try:
            await _patch_record(cfg, ticket.table_name, ticket.sys_id, payload)
        except UpstreamError as exc:
            ticket.status = "writeback_failed"
            ticket.writeback_status = "failed"
            ticket.last_error = str(exc)
            event = ServiceNowTicketEvent(
                ticket_id=ticket.id,
                event_type="writeback_failed",
                message=str(exc),
                payload={"job_ids": job_ids},
            )
            session.add(event)
            await _enqueue_slack_ticket_event(session, ticket, event)
            continue

        ticket.status = "closed" if success else "escalated"
        ticket.writeback_status = "complete" if success else "escalated"
        ticket.last_error = "" if success else summarize_jobs(jobs)
        event_type = "closed" if success else "escalated"
        event = ServiceNowTicketEvent(
            ticket_id=ticket.id,
            event_type=event_type,
            message="ServiceNow ticket closed" if success else "ServiceNow ticket left open for human review",
            payload={
                "job_ids": job_ids,
                "statuses": sorted(statuses),
                "writeback": payload,
            },
        )
        session.add(event)
        await _enqueue_slack_ticket_event(session, ticket, event)
        writebacks += 1

    await session.commit()
    return writebacks


async def run_writeback_queue(
    session: AsyncSession,
    *,
    settings: Settings | None = None,
    limit: int = 100,
    ticket_id: str | None = None,
    number: str | None = None,
    job_id: str | None = None,
    include_failed: bool = False,
) -> dict[str, Any]:
    writebacks = await process_completed_ticket_writebacks(
        session,
        settings=settings,
        limit=limit,
        ticket_id=ticket_id,
        number=number,
        job_id=job_id,
        include_failed=include_failed,
    )
    return {
        "ok": True,
        "fetched": 0,
        "created": 0,
        "updated": 0,
        "parsed": 0,
        "queued": 0,
        "writebacks": writebacks,
        "message": f"Processed {writebacks} ServiceNow writeback(s).",
    }


async def queue_status(session: AsyncSession, settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    ticket_rows = await session.execute(
        select(ServiceNowTicket.status, func.count(ServiceNowTicket.id)).group_by(ServiceNowTicket.status)
    )
    writeback_rows = await session.execute(
        select(ServiceNowTicket.writeback_status, func.count(ServiceNowTicket.id)).group_by(ServiceNowTicket.writeback_status)
    )
    job_rows = await session.execute(
        select(AutomationJob.status, func.count(AutomationJob.id))
        .join(TargetApplication, TargetApplication.id == AutomationJob.application_id)
        .where(TargetApplication.enabled.is_(True))
        .group_by(AutomationJob.status)
    )
    service_now_queue = {status: count for status, count in ticket_rows.all()}
    return {
        "poll_interval_seconds": settings.service_now_worker_poll_seconds,
        "service_now_intake_queue": service_now_queue,
        "service_now_queue": service_now_queue,
        "service_now_writeback_queue": {status: count for status, count in writeback_rows.all()},
        "bot_job_queue": {status: count for status, count in job_rows.all()},
    }


class TicketParseError(ValueError):
    pass


def parse_payroll_ticket(short_description: str, description: str = "") -> dict[str, str]:
    payload = parse_automation_ticket(short_description, description)
    if payload["app_key"] != PAYROLL_APP_KEY:
        raise TicketParseError(f"unsupported app '{payload['app_key']}'")
    return payload


def parse_automation_ticket(short_description: str, description: str = "") -> dict[str, str]:
    text = "\n".join(part for part in [short_description, description] if part)
    fields = {key.strip().lower(): value.strip() for key, value in FIELD_RE.findall(text)}
    if not fields:
        raise TicketParseError("ticket does not contain structured IAM POC fields")

    return normalize_automation_request(fields)


def normalize_payroll_request(fields: dict[str, Any]) -> dict[str, str]:
    payload = normalize_automation_request(fields)
    if payload["app_key"] != PAYROLL_APP_KEY:
        raise TicketParseError(f"unsupported app '{payload['app_key']}'")
    return payload


def normalize_automation_request(fields: dict[str, Any]) -> dict[str, str]:
    normalized = {normalize_header(str(key)): str(value or "").strip() for key, value in fields.items()}
    app_key = normalized.get("app") or normalized.get("app_key") or normalized.get("application")
    employee_id = (
        normalized.get("employee")
        or normalized.get("employee_id")
        or normalized.get("mainframe_user")
        or normalized.get("racf_user")
        or normalized.get("user")
        or normalized.get("username")
    )
    action_value = (normalized.get("action") or "").lower()
    role = normalized.get("role") or normalized.get("entitlement") or normalized.get("group") or ""
    email = normalized.get("email") or ""
    target_bot = normalized.get("target_bot") or normalized.get("bot") or ""

    missing = [
        label
        for label, value in {
            "app": app_key,
            "employee": employee_id,
            "action": action_value,
        }.items()
        if not value
    ]
    if missing:
        raise TicketParseError(f"ticket missing required field(s): {', '.join(missing)}")
    if app_key not in {PAYROLL_APP_KEY, MAINFRAME_APP_KEY}:
        raise TicketParseError(f"unsupported app '{app_key}'")
    try:
        action = Action(action_value)
    except ValueError as exc:
        raise TicketParseError(f"unsupported action '{action_value}'") from exc
    if action in {Action.GRANT, Action.REMOVE} and not role:
        raise TicketParseError("ticket missing required field(s): role")

    recipe_key = recipe_key_for_request(str(app_key), action, role)
    payload = {
        "app_key": str(app_key),
        "employee_id": employee_id,
        "email": email,
        "action": action.value,
        "role": role,
        "recipe_key": recipe_key,
        "target_bot": target_bot,
    }
    for field in CORRELATION_FIELDS:
        if normalized.get(field):
            payload[field] = normalized[field]
    return payload


def normalize_mainframe_request(fields: dict[str, Any]) -> dict[str, str]:
    payload = normalize_automation_request(fields)
    if payload["app_key"] != MAINFRAME_APP_KEY:
        raise TicketParseError(f"unsupported app '{payload['app_key']}'")
    return payload


async def parse_ticket_requests(
    session: AsyncSession,
    ticket: ServiceNowTicket,
    *,
    cfg: ServiceNowRuntimeConfig | None = None,
    settings: Settings | None = None,
) -> list[dict[str, str]]:
    attachment_payloads: list[dict[str, str]] = []
    if cfg is not None or settings is not None:
        try:
            attachment_payloads = await parse_attachment_requests(session, ticket, cfg=cfg, settings=settings)
        except UpstreamError as exc:
            session.add(
                ServiceNowTicketEvent(
                    ticket_id=ticket.id,
                    event_type="attachment_fetch_failed",
                    message=str(exc),
                    payload={"sys_id": ticket.sys_id},
                )
            )
    if attachment_payloads:
        return attachment_payloads
    payload = parse_automation_ticket(ticket.short_description, ticket.description)
    payload.setdefault("source", "ticket_text")
    return [payload]


async def parse_attachment_requests(
    session: AsyncSession,
    ticket: ServiceNowTicket,
    *,
    cfg: ServiceNowRuntimeConfig | None = None,
    settings: Settings | None = None,
) -> list[dict[str, str]]:
    if not ticket.sys_id:
        return []
    cfg = cfg or get_runtime_config(settings)
    attachments = await _fetch_attachments(cfg, ticket.table_name, ticket.sys_id)
    supported = [
        attachment
        for attachment in attachments
        if str(attachment.get("file_name", "")).lower().endswith(ATTACHMENT_EXTENSIONS)
    ]
    if attachments:
        raw = dict(ticket.raw or {})
        raw["attachments"] = attachments
        ticket.raw = raw
        session.add(
            ServiceNowTicketEvent(
                ticket_id=ticket.id,
                event_type="attachments_discovered",
                message=f"{len(attachments)} ServiceNow attachment(s) found",
                payload={"attachments": attachments},
            )
        )
    if not supported:
        return []

    payloads: list[dict[str, str]] = []
    failures: list[dict[str, str]] = []
    for attachment in supported:
        file_name = str(attachment.get("file_name", "request"))
        sys_id = str(attachment.get("sys_id", ""))
        try:
            content = await _download_attachment(cfg, sys_id)
            rows = parse_request_attachment(file_name, content)
            for row_number, row in rows:
                payload = normalize_automation_request(row)
                payload["source"] = "attachment"
                payload["attachment_sys_id"] = sys_id
                payload["attachment_file_name"] = file_name
                payload["attachment_row"] = str(row_number)
                payloads.append(payload)
        except (TicketParseError, UpstreamError, zipfile.BadZipFile, ET.ParseError, UnicodeDecodeError) as exc:
            failures.append({"file_name": file_name, "sys_id": sys_id, "error": str(exc)})

    if payloads:
        session.add(
            ServiceNowTicketEvent(
                ticket_id=ticket.id,
                event_type="attachment_parsed",
                message=f"{len(payloads)} payroll request(s) parsed from attachment",
                payload={"requests": payloads, "failures": failures},
            )
        )
        return payloads

    if failures:
        session.add(
            ServiceNowTicketEvent(
                ticket_id=ticket.id,
                event_type="attachment_parse_failed",
                message="no usable payroll request rows found in attachments",
                payload={"failures": failures},
            )
        )
    return []


def parse_payroll_request_attachment(file_name: str, content: bytes) -> list[tuple[int, dict[str, str]]]:
    return parse_request_attachment(file_name, content)


def parse_request_attachment(file_name: str, content: bytes) -> list[tuple[int, dict[str, str]]]:
    lower_name = file_name.lower()
    if lower_name.endswith(".csv"):
        return parse_payroll_request_csv(content)
    if lower_name.endswith(".xlsx"):
        return parse_payroll_request_xlsx(content)
    raise TicketParseError(f"unsupported attachment type for {file_name}")


def parse_payroll_request_csv(content: bytes) -> list[tuple[int, dict[str, str]]]:
    text = content.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise TicketParseError("payroll request attachment has no header row")
    rows: list[tuple[int, dict[str, str]]] = []
    for index, row in enumerate(reader, start=2):
        if not row or not any(str(value or "").strip() for value in row.values()):
            continue
        rows.append((index, {normalize_header(str(key)): str(value or "").strip() for key, value in row.items() if key}))
    if not rows:
        raise TicketParseError("payroll request attachment has no data rows")
    return rows


def parse_payroll_request_xlsx(content: bytes) -> list[tuple[int, dict[str, str]]]:
    with zipfile.ZipFile(io.BytesIO(content)) as workbook:
        shared_strings = read_xlsx_shared_strings(workbook)
        sheet_name = "xl/worksheets/sheet1.xml"
        if sheet_name not in workbook.namelist():
            raise TicketParseError("payroll request workbook does not contain sheet1")
        sheet = ET.fromstring(workbook.read(sheet_name))
    namespace = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    matrix: list[tuple[int, list[str]]] = []
    for row in sheet.findall(".//x:sheetData/x:row", namespace):
        row_number = int(row.attrib.get("r", len(matrix) + 1))
        values: dict[int, str] = {}
        for cell in row.findall("x:c", namespace):
            cell_ref = cell.attrib.get("r", "")
            col_index = xlsx_column_index(cell_ref)
            values[col_index] = read_xlsx_cell(cell, shared_strings, namespace)
        if values:
            max_col = max(values)
            matrix.append((row_number, [values.get(index, "") for index in range(max_col + 1)]))
    if not matrix:
        raise TicketParseError("payroll request workbook has no rows")

    headers = [normalize_header(value) for value in matrix[0][1]]
    rows: list[tuple[int, dict[str, str]]] = []
    for row_number, values in matrix[1:]:
        if not any(value.strip() for value in values):
            continue
        row = {
            headers[index]: values[index].strip()
            for index in range(min(len(headers), len(values)))
            if headers[index]
        }
        rows.append((row_number, row))
    if not rows:
        raise TicketParseError("payroll request workbook has no data rows")
    return rows


def read_xlsx_shared_strings(workbook: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in workbook.namelist():
        return []
    namespace = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    root = ET.fromstring(workbook.read("xl/sharedStrings.xml"))
    strings: list[str] = []
    for item in root.findall("x:si", namespace):
        strings.append("".join(text.text or "" for text in item.findall(".//x:t", namespace)))
    return strings


def read_xlsx_cell(cell: ET.Element, shared_strings: list[str], namespace: dict[str, str]) -> str:
    if cell.attrib.get("t") == "inlineStr":
        return "".join(text.text or "" for text in cell.findall(".//x:t", namespace))
    value = cell.find("x:v", namespace)
    if value is None or value.text is None:
        return ""
    if cell.attrib.get("t") == "s":
        index = int(value.text)
        return shared_strings[index] if index < len(shared_strings) else ""
    return value.text


def xlsx_column_index(cell_ref: str) -> int:
    letters = "".join(ch for ch in cell_ref if ch.isalpha())
    index = 0
    for letter in letters:
        index = index * 26 + (ord(letter.upper()) - ord("A") + 1)
    return max(index - 1, 0)


def normalize_header(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")


def recipe_key_for_request(app_key: str | Action, action: Action | str, role: str | None = None) -> str:
    if isinstance(app_key, Action):
        # Backwards-compatible call shape: recipe_key_for_request(action, role).
        role = str(action)
        action = app_key
        app_key = PAYROLL_APP_KEY

    action = Action(str(action))
    role = role or ""
    if app_key == MAINFRAME_APP_KEY:
        if action == Action.GRANT:
            return "mf_racf_grant_user"
        if action == Action.REMOVE:
            return "mf_racf_revoke_user"
        raise TicketParseError(f"unsupported action '{action.value}' for app '{app_key}'")
    if action == Action.GRANT and role.lower() == "payroll admin":
        return "elevated_grant_payroll_admin_confirm"
    if action == Action.GRANT:
        return "standard_grant_role"
    if action == Action.REMOVE:
        return "standard_remove_role"
    return "disable_account_confirm"


async def resolve_target_agent_id(session: AsyncSession, target_bot: str) -> str | None:
    if not target_bot:
        return None
    result = await session.execute(select(AutomationAgent).where(AutomationAgent.name == target_bot))
    agent = result.scalar_one_or_none()
    return agent.id if agent else None


async def find_existing_job_for_ticket(session: AsyncSession, ticket: ServiceNowTicket) -> AutomationJob | None:
    result = await session.execute(
        select(AutomationJob)
        .where(AutomationJob.source_type == "servicenow")
        .order_by(AutomationJob.created_at.desc())
        .limit(500)
    )
    for job in result.scalars():
        source_ref = job.source_ref or {}
        if source_ref.get("ticket_id") == ticket.id or (
            ticket.sys_id and source_ref.get("sys_id") == ticket.sys_id
        ):
            return job
    return None


def build_writeback_payload(ticket: ServiceNowTicket, jobs: list[AutomationJob], *, success: bool) -> dict[str, str]:
    summary = summarize_jobs(jobs)
    note = (
        f"IAM POC automation completed for {ticket.number}.\n{summary}"
        if success
        else f"IAM POC automation needs review for {ticket.number}.\n{summary}"
    )
    payload = {"work_notes": note}
    if success:
        payload.update(
            {
                "state": "6",
                "close_code": "Resolved by request",
                "close_notes": note,
            }
        )
    return payload


def summarize_jobs(jobs: list[AutomationJob]) -> str:
    lines = []
    for job in jobs:
        employee = job.user_ref.get("employee_id", "")
        role = job.entitlement_ref.get("role", "")
        message = (job.result_summary or {}).get("message") or job.last_error or ""
        lines.append(f"- {job.action} {role or 'account'} for {employee}: {job.status}. {message}".strip())
    return "\n".join(lines)


async def _fetch_records(cfg: ServiceNowRuntimeConfig, *, limit: int) -> list[dict[str, Any]]:
    url = f"{cfg.instance_url}/api/now/table/{cfg.table}"
    params = {
        "sysparm_query": cfg.assignment_query,
        "sysparm_limit": str(limit),
        "sysparm_display_value": "all",
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        try:
            response = await client.get(url, params=params, auth=(cfg.username, cfg.password))
            response.raise_for_status()
            body = response.json()
        except httpx.TimeoutException as exc:
            raise UpstreamError("ServiceNow request timed out. Check the instance URL, network path, and PDI state.") from exc
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            reason = exc.response.reason_phrase
            raise UpstreamError(f"ServiceNow returned HTTP {status} {reason}. Check credentials, table, and assignment query.") from exc
        except httpx.RequestError as exc:
            raise UpstreamError(f"ServiceNow request failed: {exc.__class__.__name__}. Check network connectivity and instance URL.") from exc
        except ValueError as exc:
            raise UpstreamError("ServiceNow returned a response that was not valid JSON.") from exc
    result = body.get("result", [])
    if not isinstance(result, list):
        raise ConflictError("ServiceNow table API returned an unexpected response")
    return [row for row in result if isinstance(row, dict)]


async def _fetch_records_by_query(cfg: ServiceNowRuntimeConfig, query: str, *, limit: int) -> list[dict[str, Any]]:
    scoped = f"{query}^ORDERBYDESCsys_created_on" if "ORDERBY" not in query else query
    url = f"{cfg.instance_url}/api/now/table/{cfg.table}"
    params = {
        "sysparm_query": scoped,
        "sysparm_limit": str(limit),
        "sysparm_display_value": "all",
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        try:
            response = await client.get(url, params=params, auth=(cfg.username, cfg.password))
            response.raise_for_status()
            body = response.json()
        except httpx.TimeoutException as exc:
            raise UpstreamError("ServiceNow targeted request timed out.") from exc
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            reason = exc.response.reason_phrase
            raise UpstreamError(f"ServiceNow targeted request returned HTTP {status} {reason}.") from exc
        except httpx.RequestError as exc:
            raise UpstreamError(f"ServiceNow targeted request failed: {exc.__class__.__name__}.") from exc
        except ValueError as exc:
            raise UpstreamError("ServiceNow targeted request returned a response that was not valid JSON.") from exc
    result = body.get("result", [])
    if not isinstance(result, list):
        raise ConflictError("ServiceNow table API returned an unexpected response")
    return [row for row in result if isinstance(row, dict)]


async def create_incident_record(
    payload: dict[str, Any],
    *,
    settings: Settings | None = None,
) -> dict[str, Any]:
    cfg = get_runtime_config(settings)
    url = f"{cfg.instance_url}/api/now/table/{cfg.table}"
    async with httpx.AsyncClient(timeout=30.0) as client:
        try:
            response = await client.post(url, json=payload, auth=(cfg.username, cfg.password))
            response.raise_for_status()
            body = response.json() if response.content else {}
        except httpx.TimeoutException as exc:
            raise UpstreamError("ServiceNow ticket creation timed out.") from exc
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            reason = exc.response.reason_phrase
            raise UpstreamError(f"ServiceNow ticket creation returned HTTP {status} {reason}.") from exc
        except httpx.RequestError as exc:
            raise UpstreamError(f"ServiceNow ticket creation failed: {exc.__class__.__name__}.") from exc
        except ValueError as exc:
            raise UpstreamError("ServiceNow ticket creation returned a response that was not valid JSON.") from exc
    result = body.get("result", body)
    if not isinstance(result, dict):
        raise ConflictError("ServiceNow create API returned an unexpected response")
    return result


async def _patch_record(cfg: ServiceNowRuntimeConfig, table: str, sys_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    url = f"{cfg.instance_url}/api/now/table/{table}/{sys_id}"
    async with httpx.AsyncClient(timeout=30.0) as client:
        try:
            response = await client.patch(url, json=payload, auth=(cfg.username, cfg.password))
            response.raise_for_status()
            body = response.json() if response.content else {}
        except httpx.TimeoutException as exc:
            raise UpstreamError("ServiceNow writeback timed out.") from exc
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            reason = exc.response.reason_phrase
            detail = service_now_error_detail(exc.response)
            suffix = f": {detail}" if detail else "."
            raise UpstreamError(f"ServiceNow writeback returned HTTP {status} {reason}{suffix}") from exc
        except httpx.RequestError as exc:
            raise UpstreamError(f"ServiceNow writeback failed: {exc.__class__.__name__}.") from exc
        except ValueError as exc:
            raise UpstreamError("ServiceNow writeback returned a response that was not valid JSON.") from exc
    return body


def service_now_error_detail(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        detail = response.text.strip()
    else:
        error = body.get("error") if isinstance(body, dict) else None
        if isinstance(error, dict):
            detail = str(error.get("detail") or error.get("message") or "").strip()
        else:
            detail = str(body).strip()
    return re.sub(r"\s+", " ", detail)[:500]


async def _fetch_attachments(cfg: ServiceNowRuntimeConfig, table: str, sys_id: str) -> list[dict[str, Any]]:
    url = f"{cfg.instance_url}/api/now/attachment"
    params = {
        "table_name": table,
        "table_sys_id": sys_id,
        "sysparm_limit": "10",
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        try:
            response = await client.get(url, params=params, auth=(cfg.username, cfg.password))
            response.raise_for_status()
            body = response.json()
        except httpx.TimeoutException as exc:
            raise UpstreamError("ServiceNow attachment lookup timed out.") from exc
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            reason = exc.response.reason_phrase
            raise UpstreamError(f"ServiceNow attachment lookup returned HTTP {status} {reason}.") from exc
        except httpx.RequestError as exc:
            raise UpstreamError(f"ServiceNow attachment lookup failed: {exc.__class__.__name__}.") from exc
        except ValueError as exc:
            raise UpstreamError("ServiceNow attachment lookup returned a response that was not valid JSON.") from exc
    result = body.get("result", [])
    if not isinstance(result, list):
        raise ConflictError("ServiceNow attachment API returned an unexpected response")
    return [row for row in result if isinstance(row, dict)]


async def _download_attachment(cfg: ServiceNowRuntimeConfig, attachment_sys_id: str) -> bytes:
    url = f"{cfg.instance_url}/api/now/attachment/{attachment_sys_id}/file"
    async with httpx.AsyncClient(timeout=30.0) as client:
        try:
            response = await client.get(url, auth=(cfg.username, cfg.password))
            response.raise_for_status()
        except httpx.TimeoutException as exc:
            raise UpstreamError("ServiceNow attachment download timed out.") from exc
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            reason = exc.response.reason_phrase
            raise UpstreamError(f"ServiceNow attachment download returned HTTP {status} {reason}.") from exc
        except httpx.RequestError as exc:
            raise UpstreamError(f"ServiceNow attachment download failed: {exc.__class__.__name__}.") from exc
    return bytes(response.content)


def _field(record: dict[str, Any], name: str) -> str:
    value = record.get(name, "")
    if isinstance(value, dict):
        return str(value.get("display_value") or value.get("value") or "")
    return str(value or "")


def normalize_instance(value: str) -> str:
    value = value.strip().rstrip("/")
    if not value:
        return ""
    if not value.startswith(("http://", "https://")):
        value = f"https://{value}"
    parsed = urlparse(value)
    if not parsed.netloc:
        raise ConflictError(f"invalid ServiceNow instance URL: {value!r}")
    return value


def _setting_or_env(settings: Settings, field_name: str, *env_names: str) -> str:
    value = getattr(settings, field_name)
    if field_name in settings.model_fields_set and value not in ("", None):
        return str(value)
    for env_name in env_names:
        env_value = os.environ.get(env_name)
        if env_value not in ("", None):
            return env_value
    return str(value or "")


def load_legacy_env_files() -> None:
    candidates: list[Path] = []
    for base in (Path.cwd().resolve(), Path(__file__).resolve()):
        candidates.append(base / ".env" if base.is_dir() else base.parent / ".env")
        candidates.extend(parent / ".env" for parent in base.parents[:6])
    seen: set[Path] = set()
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved in seen or not resolved.exists():
            continue
        seen.add(resolved)
        for raw_line in resolved.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[len("export "):].strip()
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            if key:
                os.environ.setdefault(key, parse_env_value(value))


def parse_env_value(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    return value
