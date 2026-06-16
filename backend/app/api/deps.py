from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AutomationAgent
from app.db.session import get_session
from app.services.agents import authenticate_agent


SessionDep = Annotated[AsyncSession, Depends(get_session)]


async def current_agent(
    session: SessionDep,
    token: Annotated[str, Header(alias="X-Agent-Token")],
) -> AutomationAgent:
    return await authenticate_agent(session, token)


AgentDep = Annotated[AutomationAgent, Depends(current_agent)]

