from __future__ import annotations

from fastapi import APIRouter, Query, status

from app.api.deps import AgentDep, SessionDep
from app.domain.schemas import AgentHeartbeat, AgentRead, AgentRegister, AgentRegisterResponse
from app.services import agents as service

router = APIRouter(tags=["agents"])


@router.post("/agents/register", response_model=AgentRegisterResponse, status_code=status.HTTP_201_CREATED)
async def register_agent(data: AgentRegister, session: SessionDep):
    agent, token = await service.register_agent(session, data)
    return {"agent": agent, "token": token}


@router.post("/agents/ensure-token", response_model=AgentRegisterResponse)
async def ensure_agent_token(data: AgentRegister, session: SessionDep):
    agent, token = await service.ensure_agent_token(session, data)
    return {"agent": agent, "token": token}


@router.get("/agents", response_model=list[AgentRead])
async def list_agents(
    session: SessionDep,
    offline_after_seconds: int = Query(default=service.DEFAULT_OFFLINE_AFTER_SECONDS, ge=10, le=3600),
):
    return await service.list_agents(session, offline_after_seconds=offline_after_seconds)


@router.post("/agent/heartbeat", response_model=AgentRead)
async def heartbeat_agent(data: AgentHeartbeat, session: SessionDep, agent: AgentDep):
    return await service.heartbeat_agent(session, agent, data)
