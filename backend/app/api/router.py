from __future__ import annotations

from fastapi import APIRouter

from app.api import agents, applications, health, jobs, servicenow, slack, workers

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(applications.router)
api_router.include_router(agents.router)
api_router.include_router(jobs.router)
api_router.include_router(servicenow.router)
api_router.include_router(slack.router)
api_router.include_router(workers.router)
