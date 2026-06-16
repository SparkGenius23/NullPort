from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import os
from uuid import uuid4

import anyio
import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.deps import get_session
from app.db.base import Base
from app.main import create_app


TEST_DATABASE_URL = os.environ.get(
    "AAP_TEST_DATABASE_URL",
    "postgresql+asyncpg://access:access@127.0.0.1:5432/access_automation",
)


@asynccontextmanager
async def app_client():
    schema = f"aap_test_{uuid4().hex}"
    engine = create_async_engine(TEST_DATABASE_URL)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async with engine.begin() as conn:
        await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        await conn.execute(text(f'SET search_path TO "{schema}"'))
        await conn.run_sync(Base.metadata.create_all)

    async def override_get_session() -> AsyncIterator:
        async with session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema}"'))
            yield session

    app = create_app()
    app.dependency_overrides[get_session] = override_get_session
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as test_client:
            yield test_client
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await engine.dispose()


def test_agent_claim_complete_and_evidence_flow():
    anyio.run(_agent_claim_complete_and_evidence_flow)


async def _agent_claim_complete_and_evidence_flow():
    async with app_client() as client:
        app_response = await client.post(
            "/api/v1/applications",
            json={
                "app_key": "legacy_desktop_app",
                "display_name": "Legacy Desktop App",
                "runtime_type": "desktop_fla_ui",
                "required_capability": "desktop_fla_ui",
                "active_recipe": "legacy-access-admin@0.1.0",
            },
        )
        assert app_response.status_code == 201

        agent_response = await client.post(
            "/api/v1/agents/register",
            json={
                "name": "win-vm-01",
                "hostname": "win-vm-01",
                "os": "windows",
                "version": "0.1.0",
                "capabilities": ["desktop_fla_ui"],
            },
        )
        assert agent_response.status_code == 201
        token = agent_response.json()["token"]

        job_response = await client.post(
            "/api/v1/jobs",
            json={
                "app_key": "legacy_desktop_app",
                "action": "grant",
                "user_ref": {"employee_id": "E1001"},
                "entitlement_ref": {"role": "Payroll Viewer"},
                "source_type": "manual",
                "approval_ref": "demo",
            },
        )
        assert job_response.status_code == 201
        job_id = job_response.json()["id"]

        claim_response = await client.post(
            "/api/v1/agent/jobs/claim",
            json={"limit": 1},
            headers={"X-Agent-Token": token},
        )
        assert claim_response.status_code == 200
        claimed_jobs = claim_response.json()["jobs"]
        assert [job["id"] for job in claimed_jobs] == [job_id]
        assert claimed_jobs[0]["status"] == "claimed"

        event_response = await client.post(
            f"/api/v1/agent/jobs/{job_id}/events",
            json={"event_type": "started", "message": "desktop recipe started", "payload": {}},
            headers={"X-Agent-Token": token},
        )
        assert event_response.status_code == 201

        evidence_response = await client.post(
            f"/api/v1/agent/jobs/{job_id}/evidence?label=after",
            files={"file": ("after.png", b"fake-png-bytes", "image/png")},
            headers={"X-Agent-Token": token},
        )
        assert evidence_response.status_code == 201
        evidence_id = evidence_response.json()["id"]
        assert evidence_response.json()["sha256"]

        content_response = await client.get(f"/api/v1/jobs/{job_id}/evidence/{evidence_id}/content")
        assert content_response.status_code == 200
        assert content_response.headers["content-type"] == "image/png"
        assert content_response.content == b"fake-png-bytes"

        complete_response = await client.post(
            f"/api/v1/agent/jobs/{job_id}/complete",
            json={
                "status": "succeeded",
                "message": "grant verified",
                "before_state": {"entitlement_present": False},
                "after_state": {"entitlement_present": True},
                "raw": {},
                "evidence_ids": [evidence_id],
            },
            headers={"X-Agent-Token": token},
        )
        assert complete_response.status_code == 200
        assert complete_response.json()["status"] == "succeeded"

        events = (await client.get(f"/api/v1/jobs/{job_id}/events")).json()
        assert [event["event_type"] for event in events] == ["claimed", "started", "completed"]


def test_remove_technical_error_escalates_without_retry():
    anyio.run(_remove_technical_error_escalates_without_retry)


def test_bot_claim_filters_supported_apps_and_recipes():
    anyio.run(_bot_claim_filters_supported_apps_and_recipes)


async def _bot_claim_filters_supported_apps_and_recipes():
    async with app_client() as client:
        for app_key, display_name in [
            ("payroll_management", "Payroll Management App"),
            ("expense_management", "Expense Management App"),
        ]:
            response = await client.post(
                "/api/v1/applications",
                json={
                    "app_key": app_key,
                    "display_name": display_name,
                    "runtime_type": "desktop_fla_ui",
                    "required_capability": "desktop_fla_ui",
                    "active_recipe": "standard_grant_role",
                },
            )
            assert response.status_code == 201

        token = (
            await client.post(
                "/api/v1/agents/register",
                json={
                    "name": "payroll-bot-01",
                    "hostname": "win-vm-01",
                    "os": "windows",
                    "capabilities": ["desktop_fla_ui"],
                    "supported_app_keys": ["payroll_management"],
                    "supported_recipe_keys": ["standard_grant_role"],
                },
            )
        ).json()["token"]

        payroll_job = (
            await client.post(
                "/api/v1/jobs",
                json={
                    "app_key": "payroll_management",
                    "action": "grant",
                    "user_ref": {"employee_id": "E1007"},
                    "entitlement_ref": {"role": "Payroll Viewer"},
                    "recipe_key": "standard_grant_role",
                },
            )
        ).json()
        expense_job = (
            await client.post(
                "/api/v1/jobs",
                json={
                    "app_key": "expense_management",
                    "action": "grant",
                    "user_ref": {"employee_id": "E1007"},
                    "entitlement_ref": {"role": "Expense Viewer"},
                    "recipe_key": "standard_grant_role",
                },
            )
        ).json()

        claim_response = await client.post(
            "/api/v1/agent/jobs/claim",
            json={"limit": 10},
            headers={"X-Agent-Token": token},
        )
        assert claim_response.status_code == 200
        claimed_jobs = claim_response.json()["jobs"]
        assert [job["id"] for job in claimed_jobs] == [payroll_job["id"]]
        assert claimed_jobs[0]["id"] != expense_job["id"]


async def _remove_technical_error_escalates_without_retry():
    async with app_client() as client:
        await client.post(
            "/api/v1/applications",
            json={
                "app_key": "legacy_desktop_app",
                "display_name": "Legacy Desktop App",
                "runtime_type": "desktop_fla_ui",
                "required_capability": "desktop_fla_ui",
            },
        )
        token = (
            await client.post(
                "/api/v1/agents/register",
                json={
                    "name": "win-vm-01",
                    "hostname": "win-vm-01",
                    "os": "windows",
                    "capabilities": ["desktop_fla_ui"],
                },
            )
        ).json()["token"]
        job_id = (
            await client.post(
                "/api/v1/jobs",
                json={
                    "app_key": "legacy_desktop_app",
                    "action": "remove",
                    "user_ref": {"employee_id": "E1001"},
                    "entitlement_ref": {"role": "Payroll Viewer"},
                },
            )
        ).json()["id"]
        await client.post("/api/v1/agent/jobs/claim", json={"limit": 1}, headers={"X-Agent-Token": token})

        failed = await client.post(
            f"/api/v1/agent/jobs/{job_id}/fail",
            json={"status": "technical_error", "message": "window disappeared", "raw": {}},
            headers={"X-Agent-Token": token},
        )
        assert failed.status_code == 200
        assert failed.json()["status"] == "escalated"
        assert failed.json()["completed_at"] is not None
