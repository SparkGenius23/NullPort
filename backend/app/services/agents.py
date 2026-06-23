from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_token, issue_agent_token
from app.db.base import utcnow
from app.db.models import AutomationAgent
from app.domain.enums import AgentStatus
from app.domain.schemas import AgentHeartbeat, AgentRegister
from app.services.exceptions import ConflictError, UnauthorizedError


DEFAULT_OFFLINE_AFTER_SECONDS = 60


async def register_agent(session: AsyncSession, data: AgentRegister) -> tuple[AutomationAgent, str]:
    existing = await session.execute(select(AutomationAgent).where(AutomationAgent.name == data.name))
    if existing.scalar_one_or_none():
        raise ConflictError(f"agent '{data.name}' already exists")

    token = issue_agent_token()
    agent = AutomationAgent(
        name=data.name,
        hostname=data.hostname,
        os=data.os,
        version=data.version,
        capabilities=sorted(set(data.capabilities)),
        supported_app_keys=sorted(set(data.supported_app_keys)),
        supported_recipe_keys=sorted(set(data.supported_recipe_keys)),
        token_hash=hash_token(token),
        status=AgentStatus.ONLINE.value,
        last_seen_at=utcnow(),
    )
    session.add(agent)
    await session.commit()
    await session.refresh(agent)
    return agent, token


async def ensure_agent_token(session: AsyncSession, data: AgentRegister) -> tuple[AutomationAgent, str]:
    result = await session.execute(select(AutomationAgent).where(AutomationAgent.name == data.name))
    agent = result.scalar_one_or_none()
    token = issue_agent_token()

    if not agent:
        agent = AutomationAgent(
            name=data.name,
            hostname=data.hostname,
            os=data.os,
            version=data.version,
            capabilities=sorted(set(data.capabilities)),
            supported_app_keys=sorted(set(data.supported_app_keys)),
            supported_recipe_keys=sorted(set(data.supported_recipe_keys)),
            token_hash=hash_token(token),
            status=AgentStatus.ONLINE.value,
            last_seen_at=utcnow(),
        )
        session.add(agent)
    else:
        agent.hostname = data.hostname
        agent.os = data.os
        agent.version = data.version
        agent.capabilities = sorted(set(data.capabilities))
        agent.supported_app_keys = sorted(set(data.supported_app_keys))
        agent.supported_recipe_keys = sorted(set(data.supported_recipe_keys))
        agent.token_hash = hash_token(token)
        agent.status = AgentStatus.ONLINE.value
        agent.last_seen_at = utcnow()

    await session.commit()
    await session.refresh(agent)
    return agent, token


async def authenticate_agent(session: AsyncSession, token: str) -> AutomationAgent:
    result = await session.execute(
        select(AutomationAgent).where(AutomationAgent.token_hash == hash_token(token))
    )
    agent = result.scalar_one_or_none()
    if not agent or agent.status == AgentStatus.DISABLED.value:
        raise UnauthorizedError("invalid or disabled agent token")
    return agent


async def heartbeat_agent(
    session: AsyncSession,
    agent: AutomationAgent,
    data: AgentHeartbeat,
) -> AutomationAgent:
    agent.status = data.status.value
    agent.last_seen_at = utcnow()
    if data.capabilities is not None:
        agent.capabilities = sorted(set(data.capabilities))
    if data.supported_app_keys is not None:
        agent.supported_app_keys = sorted(set(data.supported_app_keys))
    if data.supported_recipe_keys is not None:
        agent.supported_recipe_keys = sorted(set(data.supported_recipe_keys))
    await session.commit()
    await session.refresh(agent)
    return agent


async def list_agents(
    session: AsyncSession,
    *,
    offline_after_seconds: int = DEFAULT_OFFLINE_AFTER_SECONDS,
) -> list[dict]:
    result = await session.execute(select(AutomationAgent).order_by(AutomationAgent.name))
    now = utcnow()
    rows: list[dict] = []
    for agent in result.scalars():
        stale_seconds = stale_age_seconds(agent.last_seen_at, now=now)
        rows.append(
            {
                "id": agent.id,
                "name": agent.name,
                "hostname": agent.hostname,
                "os": agent.os,
                "version": agent.version,
                "capabilities": agent.capabilities,
                "supported_app_keys": agent.supported_app_keys,
                "supported_recipe_keys": agent.supported_recipe_keys,
                "status": effective_status(
                    agent.status,
                    stale_seconds=stale_seconds,
                    offline_after_seconds=offline_after_seconds,
                ),
                "last_seen_at": agent.last_seen_at,
                "stale_seconds": stale_seconds,
                "created_at": agent.created_at,
                "updated_at": agent.updated_at,
            }
        )
    return rows


def stale_age_seconds(value: Any, *, now: Any | None = None) -> int:
    if not value:
        return 0
    now = now or utcnow()
    return max(0, int((now - value).total_seconds()))


def effective_status(
    stored_status: str,
    *,
    stale_seconds: int,
    offline_after_seconds: int = DEFAULT_OFFLINE_AFTER_SECONDS,
) -> AgentStatus:
    status = AgentStatus(stored_status)
    if status == AgentStatus.DISABLED:
        return status
    if stale_seconds > offline_after_seconds:
        return AgentStatus.OFFLINE
    return status
