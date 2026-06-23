from __future__ import annotations

from fastapi import APIRouter, Query

from app.api.deps import SessionDep
from app.domain.enums import SlackOutboxStatus
from app.domain.schemas import (
    SlackAccessRequestRead,
    SlackOutboxItemRead,
    SlackStatusRead,
    SlackTicketThreadRead,
)
from app.services import slack as service


router = APIRouter(prefix="/slack", tags=["slack"])


@router.get("/status", response_model=SlackStatusRead)
async def get_slack_status(session: SessionDep):
    return await service.status_summary(session)


@router.get("/access-requests", response_model=list[SlackAccessRequestRead])
async def list_slack_access_requests(session: SessionDep, limit: int = Query(default=25, ge=1, le=200)):
    return await service.list_access_requests(session, limit=limit)


@router.get("/outbox", response_model=list[SlackOutboxItemRead])
async def list_slack_outbox(
    session: SessionDep,
    status: SlackOutboxStatus | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=200),
):
    return await service.list_outbox_items(session, status=status, limit=limit)


@router.get("/ticket-threads", response_model=list[SlackTicketThreadRead])
async def list_slack_ticket_threads(session: SessionDep, limit: int = Query(default=25, ge=1, le=200)):
    return await service.list_ticket_threads(session, limit=limit)
