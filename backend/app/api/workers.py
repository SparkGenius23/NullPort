from __future__ import annotations

from fastapi import APIRouter, Query

from app.api.deps import SessionDep
from app.domain.schemas import WorkerHealthRead
from app.services import worker_health


router = APIRouter(prefix="/workers", tags=["workers"])


@router.get("", response_model=list[WorkerHealthRead])
async def list_workers(
    session: SessionDep,
    offline_after_seconds: int = Query(default=worker_health.DEFAULT_OFFLINE_AFTER_SECONDS, ge=10, le=3600),
):
    return await worker_health.list_worker_health(session, offline_after_seconds=offline_after_seconds)
