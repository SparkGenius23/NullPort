from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, File, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import select

from app.api.deps import AgentDep, SessionDep
from app.db.models import AutomationJobEvent, EvidenceArtifact
from app.domain.enums import JobStatus
from app.domain.schemas import (
    AgentClaimRequest,
    AgentClaimResponse,
    AutomationResultRead,
    EvidenceArtifactRead,
    JobCompleteRequest,
    JobCreate,
    JobEventCreate,
    JobEventRead,
    JobFailRequest,
    JobRead,
)
from app.services import evidence as evidence_service
from app.services.exceptions import NotFoundError
from app.services import jobs as service

router = APIRouter(tags=["jobs"])


@router.post("/jobs", response_model=JobRead, status_code=status.HTTP_201_CREATED)
async def create_job(data: JobCreate, session: SessionDep):
    return await service.create_job(session, data)


@router.get("/jobs", response_model=list[JobRead])
async def list_jobs(
    session: SessionDep,
    status_filter: JobStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
):
    return await service.list_jobs(session, status=status_filter, limit=limit)


@router.get("/jobs/{job_id}", response_model=JobRead)
async def get_job(job_id: str, session: SessionDep):
    return await service.get_job(session, job_id)


@router.post("/jobs/{job_id}/cancel", response_model=JobRead)
async def cancel_job(job_id: str, session: SessionDep):
    return await service.cancel_job(session, job_id)


@router.get("/jobs/{job_id}/events", response_model=list[JobEventRead])
async def list_job_events(job_id: str, session: SessionDep):
    await service.get_job(session, job_id)
    result = await session.execute(
        select(AutomationJobEvent)
        .where(AutomationJobEvent.job_id == job_id)
        .order_by(AutomationJobEvent.created_at)
    )
    return list(result.scalars())


@router.get("/jobs/{job_id}/evidence", response_model=list[EvidenceArtifactRead])
async def list_job_evidence(job_id: str, session: SessionDep):
    await service.get_job(session, job_id)
    result = await session.execute(
        select(EvidenceArtifact)
        .where(EvidenceArtifact.job_id == job_id)
        .order_by(EvidenceArtifact.created_at)
    )
    return list(result.scalars())


@router.get("/jobs/{job_id}/evidence/{artifact_id}/content")
async def get_job_evidence_content(job_id: str, artifact_id: str, session: SessionDep):
    await service.get_job(session, job_id)
    result = await session.execute(
        select(EvidenceArtifact).where(
            EvidenceArtifact.job_id == job_id,
            EvidenceArtifact.id == artifact_id,
        )
    )
    artifact = result.scalar_one_or_none()
    if artifact is None:
        raise NotFoundError("evidence artifact not found")

    artifact_path = Path(artifact.storage_path)
    if not artifact_path.is_file():
        raise NotFoundError("evidence artifact file not found")

    safe_file_name = artifact_path.name.replace('"', "")
    return FileResponse(
        artifact_path,
        media_type=artifact.content_type,
        headers={"Content-Disposition": f'inline; filename="{safe_file_name}"'},
    )


@router.post("/agent/jobs/claim", response_model=AgentClaimResponse)
async def claim_jobs(data: AgentClaimRequest, session: SessionDep, agent: AgentDep):
    jobs = await service.claim_jobs(
        session,
        agent,
        limit=data.limit,
        lease_seconds=data.lease_seconds,
    )
    return {"jobs": jobs}


@router.post("/agent/jobs/{job_id}/events", response_model=JobEventRead, status_code=status.HTTP_201_CREATED)
async def append_job_event(job_id: str, data: JobEventCreate, session: SessionDep, agent: AgentDep):
    return await service.append_job_event(session, job_id, data, agent=agent)


@router.post("/agent/jobs/{job_id}/evidence", response_model=EvidenceArtifactRead, status_code=status.HTTP_201_CREATED)
async def upload_job_evidence(
    job_id: str,
    session: SessionDep,
    agent: AgentDep,
    file: UploadFile = File(...),
    label: str = Query(default=""),
):
    return await evidence_service.save_evidence_artifact(session, job_id, file, agent=agent, label=label)


@router.post("/agent/jobs/{job_id}/complete", response_model=JobRead)
async def complete_job(job_id: str, data: JobCompleteRequest, session: SessionDep, agent: AgentDep):
    return await service.complete_job(session, job_id, data, agent=agent)


@router.post("/agent/jobs/{job_id}/fail", response_model=JobRead)
async def fail_job(job_id: str, data: JobFailRequest, session: SessionDep, agent: AgentDep):
    return await service.fail_job(session, job_id, data, agent=agent)
