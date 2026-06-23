from __future__ import annotations

from datetime import timedelta

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.db.base import utcnow
from app.db.models import (
    AutomationAgent,
    AutomationJob,
    AutomationJobEvent,
    AutomationResult,
    TargetApplication,
)
from app.domain.enums import Action, EventType, JobStatus, TERMINAL_JOB_STATUSES
from app.domain.schemas import JobCompleteRequest, JobCreate, JobEventCreate, JobFailRequest
from app.services.applications import (
    MAINFRAME_APP_KEY,
    PAYROLL_APP_KEY,
    ensure_action_allowed,
    get_application,
    get_application_by_key,
)
from app.services.exceptions import ConflictError, ForbiddenError, NotFoundError


CLAIMABLE_STATUSES = {
    JobStatus.QUEUED.value,
    JobStatus.RETRY_SCHEDULED.value,
}


async def _enqueue_slack_job_event(
    session: AsyncSession,
    job: AutomationJob,
    event: AutomationJobEvent,
) -> None:
    try:
        await session.flush()
        from app.services import slack

        await slack.enqueue_job_event_milestone(
            session,
            job,
            event_source_id=event.id,
            event_type=event.event_type,
            message=event.message,
        )
    except Exception:
        # Slack is visibility-only; never fail job state changes because Slack failed.
        pass


async def create_job(session: AsyncSession, data: JobCreate, *, commit: bool = True) -> AutomationJob:
    if not data.application_id and not data.app_key:
        raise ConflictError("application_id or app_key is required")

    app = (
        await get_application(session, data.application_id)
        if data.application_id
        else await get_application_by_key(session, data.app_key or "")
    )
    ensure_action_allowed(app, data.action)

    recipe_key = data.recipe_key or resolve_recipe_key(app, data.action, data.entitlement_ref)

    job = AutomationJob(
        application_id=app.id,
        action=data.action.value,
        user_ref=data.user_ref,
        entitlement_ref=data.entitlement_ref,
        payload=data.payload,
        recipe_key=recipe_key,
        source_type=data.source_type,
        source_ref=data.source_ref,
        requested_by=data.requested_by,
        approval_ref=data.approval_ref,
        priority=data.priority,
        max_attempts=data.max_attempts,
        target_agent_id=data.target_agent_id,
        status=JobStatus.QUEUED.value,
        available_at=utcnow(),
    )
    session.add(job)
    if commit:
        await session.commit()
        await session.refresh(job)
    else:
        await session.flush()
    return job


async def list_jobs(
    session: AsyncSession,
    *,
    status: JobStatus | None = None,
    limit: int = 100,
) -> list[AutomationJob]:
    stmt = select(AutomationJob).order_by(AutomationJob.created_at.desc()).limit(limit)
    if status:
        stmt = stmt.where(AutomationJob.status == status.value)
    result = await session.execute(stmt)
    return list(result.scalars())


async def get_job(session: AsyncSession, job_id: str) -> AutomationJob:
    job = await session.get(AutomationJob, job_id)
    if not job:
        raise NotFoundError(f"job '{job_id}' not found")
    return job


async def cancel_job(session: AsyncSession, job_id: str) -> AutomationJob:
    job = await get_job(session, job_id)
    if JobStatus(job.status) in TERMINAL_JOB_STATUSES:
        return job
    job.status = JobStatus.CANCELLED.value
    job.claimed_by_agent_id = None
    job.claimed_until = None
    job.completed_at = utcnow()
    session.add(AutomationJobEvent(job_id=job.id, event_type=EventType.CANCELLED.value, message="job cancelled"))
    await session.commit()
    await session.refresh(job)
    return job


async def claim_jobs(
    session: AsyncSession,
    agent: AutomationAgent,
    *,
    limit: int = 1,
    lease_seconds: int | None = None,
) -> list[AutomationJob]:
    now = utcnow()
    limit = 1
    lease = timedelta(seconds=lease_seconds or get_settings().default_job_lease_seconds)
    capabilities = set(agent.capabilities or [])
    if not capabilities:
        return []

    active_result = await session.execute(
        select(AutomationJob.id).where(
            AutomationJob.claimed_by_agent_id == agent.id,
            AutomationJob.status.in_([JobStatus.CLAIMED.value, JobStatus.RUNNING.value]),
            AutomationJob.claimed_until.is_not(None),
            AutomationJob.claimed_until >= now,
        )
    )
    if active_result.first() is not None:
        return []

    claimable = or_(
        AutomationJob.status.in_(CLAIMABLE_STATUSES),
        and_(
            AutomationJob.status.in_([JobStatus.CLAIMED.value, JobStatus.RUNNING.value]),
            AutomationJob.claimed_until.is_not(None),
            AutomationJob.claimed_until < now,
        ),
    )
    stmt = (
        select(AutomationJob)
        .join(TargetApplication, TargetApplication.id == AutomationJob.application_id)
        .where(
            claimable,
            AutomationJob.available_at <= now,
            TargetApplication.enabled.is_(True),
            TargetApplication.required_capability.in_(capabilities),
            or_(AutomationJob.target_agent_id.is_(None), AutomationJob.target_agent_id == agent.id),
        )
        .options(selectinload(AutomationJob.application))
        .order_by(AutomationJob.priority.desc(), AutomationJob.created_at)
        .limit(max(limit * 10, 50))
        .with_for_update(skip_locked=True)
    )
    result = await session.execute(stmt)
    jobs = [
        job
        for job in result.scalars()
        if agent_supports_job(agent, job, job.application)
    ][:limit]

    for job in jobs:
        job.status = JobStatus.CLAIMED.value
        job.claimed_by_agent_id = agent.id
        job.claimed_until = now + lease
        job.attempts += 1
        event = AutomationJobEvent(
            job_id=job.id,
            agent_id=agent.id,
            event_type=EventType.CLAIMED.value,
            message=f"claimed by {agent.name}",
            payload={"lease_seconds": int(lease.total_seconds()), "attempt": job.attempts},
        )
        session.add(event)
        await _enqueue_slack_job_event(session, job, event)

    await session.commit()
    for job in jobs:
        await session.refresh(job)
    return jobs


async def append_job_event(
    session: AsyncSession,
    job_id: str,
    event: JobEventCreate,
    *,
    agent: AutomationAgent | None = None,
) -> AutomationJobEvent:
    job = await get_job(session, job_id)
    if agent:
        ensure_agent_owns_job(agent, job)
    if event.event_type == EventType.STARTED:
        job.status = JobStatus.RUNNING.value
    row = AutomationJobEvent(
        job_id=job.id,
        agent_id=agent.id if agent else None,
        event_type=event.event_type.value,
        message=event.message,
        payload=event.payload,
    )
    session.add(row)
    await _enqueue_slack_job_event(session, job, row)
    await session.commit()
    await session.refresh(row)
    return row


async def complete_job(
    session: AsyncSession,
    job_id: str,
    data: JobCompleteRequest,
    *,
    agent: AutomationAgent,
) -> AutomationJob:
    job = await get_job(session, job_id)
    ensure_agent_owns_job(agent, job)

    status = data.status
    if status not in {
        JobStatus.SUCCEEDED,
        JobStatus.ALREADY_PRESENT,
        JobStatus.ALREADY_ABSENT,
        JobStatus.BLOCKED,
        JobStatus.ESCALATED,
        JobStatus.BUSINESS_ERROR,
    }:
        raise ConflictError(f"status '{status.value}' is not valid for job completion")

    job.status = status.value
    job.claimed_by_agent_id = None
    job.claimed_until = None
    job.completed_at = utcnow()
    job.last_error = ""
    job.result_summary = {
        "message": data.message,
        "before_state": data.before_state,
        "after_state": data.after_state,
        "evidence_ids": data.evidence_ids,
    }
    session.add(
        AutomationResult(
            job_id=job.id,
            final_status=status.value,
            message=data.message,
            before_state=data.before_state,
            after_state=data.after_state,
            raw=data.raw,
            evidence_ids=data.evidence_ids,
        )
    )
    event = AutomationJobEvent(
        job_id=job.id,
        agent_id=agent.id,
        event_type=EventType.COMPLETED.value,
        message=data.message,
        payload={"status": status.value, "evidence_ids": data.evidence_ids},
    )
    session.add(event)
    await _enqueue_slack_job_event(session, job, event)
    await session.commit()
    await session.refresh(job)
    return job


async def fail_job(
    session: AsyncSession,
    job_id: str,
    data: JobFailRequest,
    *,
    agent: AutomationAgent,
) -> AutomationJob:
    job = await get_job(session, job_id)
    ensure_agent_owns_job(agent, job)

    status = data.status
    if status not in {JobStatus.TECHNICAL_ERROR, JobStatus.BUSINESS_ERROR, JobStatus.ESCALATED, JobStatus.BLOCKED}:
        raise ConflictError(f"status '{status.value}' is not valid for job failure")

    final_status = status
    retry_scheduled = False
    if status == JobStatus.TECHNICAL_ERROR and Action(job.action) == Action.GRANT and job.attempts < job.max_attempts:
        final_status = JobStatus.RETRY_SCHEDULED
        retry_scheduled = True
        job.available_at = utcnow() + timedelta(seconds=data.retry_after_seconds)
    elif status == JobStatus.TECHNICAL_ERROR and Action(job.action) == Action.REMOVE:
        final_status = JobStatus.ESCALATED

    job.status = final_status.value
    job.claimed_by_agent_id = None
    job.claimed_until = None
    job.last_error = data.message
    if not retry_scheduled:
        job.completed_at = utcnow()
        session.add(
            AutomationResult(
                job_id=job.id,
                final_status=final_status.value,
                message=data.message,
                raw=data.raw,
            )
        )
    event = AutomationJobEvent(
        job_id=job.id,
        agent_id=agent.id,
        event_type=EventType.FAILED.value,
        message=data.message,
        payload={
            "reported_status": status.value,
            "stored_status": final_status.value,
            "retry_scheduled": retry_scheduled,
        },
    )
    session.add(event)
    await _enqueue_slack_job_event(session, job, event)
    await session.commit()
    await session.refresh(job)
    return job


def ensure_agent_owns_job(agent: AutomationAgent, job: AutomationJob) -> None:
    if job.claimed_by_agent_id != agent.id:
        raise ForbiddenError(f"agent '{agent.id}' does not own job '{job.id}'")


def resolve_recipe_key(app: TargetApplication, action: Action, entitlement_ref: dict) -> str:
    role = str(entitlement_ref.get("role", ""))
    if app.app_key == PAYROLL_APP_KEY:
        if action == Action.GRANT and role.lower() == "payroll admin":
            return "elevated_grant_payroll_admin_confirm"
        if action == Action.GRANT:
            return "standard_grant_role"
        if action == Action.REMOVE:
            return "standard_remove_role"
        if action == Action.DISABLE:
            return "disable_account_confirm"
    if app.app_key == MAINFRAME_APP_KEY:
        if action == Action.GRANT:
            return "mf_racf_grant_user"
        if action == Action.REMOVE:
            return "mf_racf_revoke_user"
    return app.active_recipe or "default"


def agent_supports_job(agent: AutomationAgent, job: AutomationJob, app: TargetApplication) -> bool:
    if app.required_capability not in set(agent.capabilities or []):
        return False

    supported_apps = set(agent.supported_app_keys or [])
    if supported_apps and "*" not in supported_apps and app.app_key not in supported_apps:
        return False

    supported_recipes = set(agent.supported_recipe_keys or [])
    if supported_recipes and "*" not in supported_recipes:
        app_wildcard = f"{app.app_key}:*"
        if job.recipe_key not in supported_recipes and app_wildcard not in supported_recipes:
            return False

    return True
