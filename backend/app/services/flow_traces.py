from __future__ import annotations

from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    AutomationJob,
    AutomationJobEvent,
    AutomationResult,
    EvidenceArtifact,
    ServiceNowTicket,
    ServiceNowTicketEvent,
    SlackAccessRequest,
    SlackOutboxItem,
    SlackTicketThread,
)
from app.services.exceptions import NotFoundError


async def trace_by_ticket_number(session: AsyncSession, number: str) -> dict[str, Any]:
    ticket = await _ticket_by_number(session, number)
    if ticket is None:
        raise NotFoundError(f"ServiceNow ticket '{number}' not found")
    slack_request = await _slack_request_for_ticket(session, ticket)
    jobs = await _jobs_for_ticket(session, ticket)
    return await _build_trace(session, ticket=ticket, jobs=jobs, slack_request=slack_request)


async def trace_by_job_id(session: AsyncSession, job_id: str) -> dict[str, Any]:
    job = await session.get(AutomationJob, job_id)
    if job is None:
        raise NotFoundError(f"automation job '{job_id}' not found")
    ticket = await _ticket_for_job(session, job)
    slack_request = await _slack_request_for_job(session, job, ticket)
    jobs = await _jobs_for_ticket(session, ticket) if ticket else []
    jobs = _merge_jobs(jobs, [job])
    return await _build_trace(session, ticket=ticket, jobs=jobs, slack_request=slack_request)


async def trace_by_slack_request_id(session: AsyncSession, request_id: str) -> dict[str, Any]:
    slack_request = await session.get(SlackAccessRequest, request_id)
    if slack_request is None:
        raise NotFoundError(f"Slack access request '{request_id}' not found")
    ticket = await _ticket_for_slack_request(session, slack_request)
    jobs = await _jobs_for_ticket(session, ticket) if ticket else []
    if slack_request.created_job_ids:
        jobs = _merge_jobs(jobs, await _jobs_by_ids(session, slack_request.created_job_ids))
    return await _build_trace(session, ticket=ticket, jobs=jobs, slack_request=slack_request)


async def _build_trace(
    session: AsyncSession,
    *,
    ticket: ServiceNowTicket | None,
    jobs: list[AutomationJob],
    slack_request: SlackAccessRequest | None,
) -> dict[str, Any]:
    ticket_events = await _ticket_events(session, ticket.id) if ticket else []
    job_ids = [job.id for job in jobs]
    job_events = await _job_events(session, job_ids)
    automation_results = await _automation_results(session, job_ids)
    evidence = await _evidence(session, job_ids)
    slack_ticket_thread = await _slack_ticket_thread(session, ticket) if ticket else None
    slack_outbox = await _slack_outbox(session, ticket=ticket, slack_request=slack_request)
    return {
        "origin_summary": _origin_summary(ticket=ticket, jobs=jobs, slack_request=slack_request),
        "slack_request": slack_request,
        "servicenow_ticket": ticket,
        "ticket_events": ticket_events,
        "jobs": jobs,
        "job_events": job_events,
        "automation_results": automation_results,
        "evidence": evidence,
        "slack_ticket_thread": slack_ticket_thread,
        "slack_outbox": slack_outbox,
        "writeback_outcome": _writeback_outcome(ticket),
        "timeline": _timeline(ticket_events, job_events, automation_results, evidence, slack_outbox),
    }


async def _ticket_by_number(session: AsyncSession, number: str) -> ServiceNowTicket | None:
    result = await session.execute(select(ServiceNowTicket).where(ServiceNowTicket.number == number))
    return result.scalar_one_or_none()


async def _ticket_for_job(session: AsyncSession, job: AutomationJob) -> ServiceNowTicket | None:
    source_ref = job.source_ref or {}
    ticket_id = str(source_ref.get("ticket_id") or "")
    if ticket_id:
        ticket = await session.get(ServiceNowTicket, ticket_id)
        if ticket is not None:
            return ticket

    number = str(source_ref.get("number") or job.approval_ref or "")
    if number:
        ticket = await _ticket_by_number(session, number)
        if ticket is not None:
            return ticket

    sys_id = str(source_ref.get("sys_id") or "")
    if sys_id:
        result = await session.execute(select(ServiceNowTicket).where(ServiceNowTicket.sys_id == sys_id))
        return result.scalar_one_or_none()
    return None


async def _ticket_for_slack_request(
    session: AsyncSession,
    slack_request: SlackAccessRequest,
) -> ServiceNowTicket | None:
    if slack_request.servicenow_number:
        ticket = await _ticket_by_number(session, slack_request.servicenow_number)
        if ticket is not None:
            return ticket
    if slack_request.servicenow_sys_id:
        result = await session.execute(
            select(ServiceNowTicket).where(ServiceNowTicket.sys_id == slack_request.servicenow_sys_id)
        )
        return result.scalar_one_or_none()
    return None


async def _slack_request_for_ticket(
    session: AsyncSession,
    ticket: ServiceNowTicket,
) -> SlackAccessRequest | None:
    result = await session.execute(
        select(SlackAccessRequest)
        .where(
            or_(
                SlackAccessRequest.servicenow_number == ticket.number,
                SlackAccessRequest.servicenow_sys_id == ticket.sys_id,
            )
        )
        .order_by(SlackAccessRequest.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def _slack_request_for_job(
    session: AsyncSession,
    job: AutomationJob,
    ticket: ServiceNowTicket | None,
) -> SlackAccessRequest | None:
    if ticket is not None:
        slack_request = await _slack_request_for_ticket(session, ticket)
        if slack_request is not None:
            return slack_request

    result = await session.execute(select(SlackAccessRequest).order_by(SlackAccessRequest.created_at.desc()))
    for request in result.scalars():
        if job.id in (request.created_job_ids or []):
            return request
    return None


async def _jobs_for_ticket(session: AsyncSession, ticket: ServiceNowTicket | None) -> list[AutomationJob]:
    if ticket is None or not ticket.created_job_ids:
        return []
    return await _jobs_by_ids(session, ticket.created_job_ids)


async def _jobs_by_ids(session: AsyncSession, job_ids: list[str]) -> list[AutomationJob]:
    if not job_ids:
        return []
    result = await session.execute(
        select(AutomationJob)
        .where(AutomationJob.id.in_(job_ids))
        .order_by(AutomationJob.created_at)
    )
    jobs_by_id = {job.id: job for job in result.scalars()}
    return [jobs_by_id[job_id] for job_id in job_ids if job_id in jobs_by_id]


async def _ticket_events(session: AsyncSession, ticket_id: str) -> list[ServiceNowTicketEvent]:
    result = await session.execute(
        select(ServiceNowTicketEvent)
        .where(ServiceNowTicketEvent.ticket_id == ticket_id)
        .order_by(ServiceNowTicketEvent.created_at)
    )
    return list(result.scalars())


async def _job_events(session: AsyncSession, job_ids: list[str]) -> list[AutomationJobEvent]:
    if not job_ids:
        return []
    result = await session.execute(
        select(AutomationJobEvent)
        .where(AutomationJobEvent.job_id.in_(job_ids))
        .order_by(AutomationJobEvent.created_at)
    )
    return list(result.scalars())


async def _automation_results(session: AsyncSession, job_ids: list[str]) -> list[AutomationResult]:
    if not job_ids:
        return []
    result = await session.execute(
        select(AutomationResult)
        .where(AutomationResult.job_id.in_(job_ids))
        .order_by(AutomationResult.created_at)
    )
    return list(result.scalars())


async def _evidence(session: AsyncSession, job_ids: list[str]) -> list[EvidenceArtifact]:
    if not job_ids:
        return []
    result = await session.execute(
        select(EvidenceArtifact)
        .where(EvidenceArtifact.job_id.in_(job_ids))
        .order_by(EvidenceArtifact.created_at)
    )
    return list(result.scalars())


async def _slack_ticket_thread(
    session: AsyncSession,
    ticket: ServiceNowTicket,
) -> SlackTicketThread | None:
    result = await session.execute(
        select(SlackTicketThread)
        .where(
            or_(
                SlackTicketThread.ticket_number == ticket.number,
                SlackTicketThread.servicenow_sys_id == ticket.sys_id,
            )
        )
        .order_by(SlackTicketThread.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def _slack_outbox(
    session: AsyncSession,
    *,
    ticket: ServiceNowTicket | None,
    slack_request: SlackAccessRequest | None,
) -> list[SlackOutboxItem]:
    conditions = []
    if ticket is not None:
        conditions.append(SlackOutboxItem.ticket_number == ticket.number)
    if slack_request is not None:
        conditions.append(SlackOutboxItem.event_source_id == slack_request.id)
    if not conditions:
        return []
    result = await session.execute(
        select(SlackOutboxItem)
        .where(or_(*conditions))
        .order_by(SlackOutboxItem.created_at)
    )
    return list(result.scalars())


def _merge_jobs(first: list[AutomationJob], second: list[AutomationJob]) -> list[AutomationJob]:
    jobs: dict[str, AutomationJob] = {}
    for job in [*first, *second]:
        jobs[job.id] = job
    return sorted(jobs.values(), key=lambda item: item.created_at)


def _origin_summary(
    *,
    ticket: ServiceNowTicket | None,
    jobs: list[AutomationJob],
    slack_request: SlackAccessRequest | None,
) -> dict[str, Any]:
    origin = "slack" if slack_request else "servicenow" if ticket else "job"
    return {
        "origin": origin,
        "slack_request_id": slack_request.id if slack_request else "",
        "ticket_number": ticket.number if ticket else "",
        "ticket_status": ticket.status if ticket else "",
        "writeback_status": ticket.writeback_status if ticket else "",
        "job_ids": [job.id for job in jobs],
        "job_statuses": {job.id: job.status for job in jobs},
    }


def _writeback_outcome(ticket: ServiceNowTicket | None) -> dict[str, Any]:
    if ticket is None:
        return {}
    return {
        "status": ticket.writeback_status,
        "ticket_status": ticket.status,
        "last_error": ticket.last_error,
    }


def _timeline(
    ticket_events: list[ServiceNowTicketEvent],
    job_events: list[AutomationJobEvent],
    automation_results: list[AutomationResult],
    evidence: list[EvidenceArtifact],
    slack_outbox: list[SlackOutboxItem],
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for event in ticket_events:
        items.append(_timeline_item("servicenow_ticket", event.event_type, event.message, event.id, event.created_at))
    for event in job_events:
        items.append(_timeline_item("automation_job", event.event_type, event.message, event.id, event.created_at))
    for result in automation_results:
        items.append(_timeline_item("automation_result", result.final_status, result.message, result.id, result.created_at))
    for artifact in evidence:
        items.append(_timeline_item("evidence", artifact.label or "evidence", artifact.file_name, artifact.id, artifact.created_at))
    for item in slack_outbox:
        message = item.last_error or item.operation or item.status
        items.append(_timeline_item("slack_outbox", item.status, message, item.id, item.created_at))
    return sorted(items, key=lambda item: item["created_at"])


def _timeline_item(
    source: str,
    event_type: str,
    message: str,
    ref_id: str,
    created_at: Any,
) -> dict[str, Any]:
    return {
        "source": source,
        "event_type": event_type,
        "message": message,
        "ref_id": ref_id,
        "created_at": created_at,
    }
