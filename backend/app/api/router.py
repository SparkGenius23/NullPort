from __future__ import annotations

from fastapi import APIRouter

from app.api import agents, applications, flow_traces, health, jobs, servicenow, slack, workers

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(applications.router)
api_router.include_router(agents.router)
api_router.include_router(jobs.router)
api_router.include_router(flow_traces.router)
api_router.include_router(servicenow.router)
api_router.include_router(slack.router)
api_router.include_router(workers.router)
