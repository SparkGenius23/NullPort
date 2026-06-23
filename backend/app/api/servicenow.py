from __future__ import annotations

from fastapi import APIRouter, Query

from app.api.deps import SessionDep
from app.domain.schemas import (
    ServiceNowConnectionRead,
    ServiceNowSyncResult,
    ServiceNowTestResult,
    ServiceNowTicketEventRead,
    ServiceNowTicketRead,
    ServiceNowWorkerStatusRead,
)
from app.services import servicenow as service

router = APIRouter(prefix="/servicenow", tags=["servicenow"])


@router.get("/connection", response_model=ServiceNowConnectionRead)
async def get_connection():
    return service.connection_summary()


@router.get("/worker/status", response_model=ServiceNowWorkerStatusRead)
async def worker_status(session: SessionDep):
    return await service.queue_status(session)


@router.post("/connection/test", response_model=ServiceNowTestResult)
async def test_connection():
    return await service.test_connection()


@router.post("/intake/sync", response_model=ServiceNowSyncResult)
async def sync_intake(session: SessionDep):
    return await service.sync_tickets(session)


@router.post("/sync", response_model=ServiceNowSyncResult)
async def sync_tickets(session: SessionDep):
    return await service.sync_tickets(session)


@router.post("/tickets/sync", response_model=ServiceNowSyncResult)
async def sync_ticket(
    session: SessionDep,
    number: str | None = Query(default=None),
    sys_id: str | None = Query(default=None),
):
    return await service.sync_ticket_by_number_or_sys_id(session, number=number, sys_id=sys_id)


@router.post("/writeback/run", response_model=ServiceNowSyncResult)
async def run_writeback(
    session: SessionDep,
    ticket_id: str | None = Query(default=None),
    number: str | None = Query(default=None),
    job_id: str | None = Query(default=None),
    retry_failed: bool = Query(default=True),
    limit: int = Query(default=100, ge=1, le=500),
):
    return await service.run_writeback_queue(
        session,
        ticket_id=ticket_id,
        number=number,
        job_id=job_id,
        include_failed=retry_failed,
        limit=limit,
    )


@router.get("/tickets", response_model=list[ServiceNowTicketRead])
async def list_tickets(session: SessionDep, limit: int = Query(default=100, ge=1, le=500)):
    return await service.list_tickets(session, limit=limit)


@router.get("/tickets/{ticket_id}/events", response_model=list[ServiceNowTicketEventRead])
async def list_ticket_events(ticket_id: str, session: SessionDep):
    return await service.list_ticket_events(session, ticket_id)
