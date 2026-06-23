from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import SessionDep
from app.domain.schemas import FlowTraceRead
from app.services import flow_traces as service


router = APIRouter(prefix="/flow-traces", tags=["flow-traces"])


@router.get("/by-ticket/{number}", response_model=FlowTraceRead)
async def get_flow_trace_by_ticket(number: str, session: SessionDep):
    return await service.trace_by_ticket_number(session, number)


@router.get("/by-job/{job_id}", response_model=FlowTraceRead)
async def get_flow_trace_by_job(job_id: str, session: SessionDep):
    return await service.trace_by_job_id(session, job_id)


@router.get("/by-slack-request/{request_id}", response_model=FlowTraceRead)
async def get_flow_trace_by_slack_request(request_id: str, session: SessionDep):
    return await service.trace_by_slack_request_id(session, request_id)
