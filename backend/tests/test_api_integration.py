from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
import os
from uuid import uuid4

import anyio
import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.deps import get_session
from app.api import servicenow as servicenow_api
from app.db.base import Base, utcnow
from app.db.models import (
    AutomationAgent,
    AutomationJob,
    AutomationJobEvent,
    AutomationResult,
    EvidenceArtifact,
    ServiceNowTicket,
    ServiceNowTicketEvent,
    SlackAccessRequest,
    SlackOutboxItem,
    SlackTicketThread,
    TargetApplication,
)
from app.domain.enums import AgentStatus, EventType, JobStatus, WorkerStatus
from app.main import create_app
from app.services import worker_health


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


def test_agent_retry_success_clears_previous_error():
    anyio.run(_agent_retry_success_clears_previous_error)


def test_targeted_servicenow_sync_endpoint(monkeypatch):
    anyio.run(_targeted_servicenow_sync_endpoint, monkeypatch)


def test_flow_trace_api_correlates_ticket_job_and_slack():
    anyio.run(_flow_trace_api_correlates_ticket_job_and_slack)


async def _flow_trace_api_correlates_ticket_job_and_slack():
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
    try:
        async with session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema}"'))
            target_app = TargetApplication(
                app_key="payroll_management",
                display_name="Payroll Management App",
                runtime_type="desktop_fla_ui",
                required_capability="desktop_fla_ui",
                allowed_actions=["grant", "remove", "disable"],
                active_recipe="standard_grant_role",
                config={},
                enabled=True,
            )
            session.add(target_app)
            await session.flush()

            ticket = ServiceNowTicket(
                number="INC0091001",
                sys_id="sys-flow-1",
                requestor="Slack Requester",
                short_description="IAM POC - grant Payroll Viewer to E1007",
                status="closed",
                writeback_status="complete",
                parsed_payload={"requests": [{"employee_id": "E1007", "action": "grant", "role": "Payroll Viewer"}]},
            )
            session.add(ticket)
            await session.flush()

            job = AutomationJob(
                application_id=target_app.id,
                action="grant",
                user_ref={"employee_id": "E1007"},
                entitlement_ref={"role": "Payroll Viewer"},
                payload={"servicenow": {"recipe_key": "standard_grant_role"}},
                recipe_key="standard_grant_role",
                source_type="servicenow",
                source_ref={"ticket_id": ticket.id, "number": ticket.number, "sys_id": ticket.sys_id},
                requested_by="Slack Requester",
                approval_ref=ticket.number,
                status=JobStatus.SUCCEEDED.value,
                attempts=1,
                max_attempts=3,
                result_summary={"message": "Granted Payroll Viewer to E1007."},
                completed_at=utcnow(),
            )
            session.add(job)
            await session.flush()
            ticket.created_job_ids = [job.id]

            session.add_all(
                [
                    ServiceNowTicketEvent(
                        ticket_id=ticket.id,
                        event_type="job_queued",
                        message="automation job queued for E1007",
                        payload={"job_id": job.id},
                    ),
                    AutomationJobEvent(
                        job_id=job.id,
                        event_type=EventType.STARTED.value,
                        message="started grant Payroll Viewer for E1007",
                        payload={},
                    ),
                    AutomationResult(
                        job_id=job.id,
                        final_status=JobStatus.SUCCEEDED.value,
                        message="Granted Payroll Viewer to E1007.",
                        before_state={"entitlement_present": False},
                        after_state={"entitlement_present": True},
                        raw={},
                        evidence_ids=["evidence-flow-1"],
                    ),
                    EvidenceArtifact(
                        id="evidence-flow-1",
                        job_id=job.id,
                        file_name="E1007_Payroll_Viewer_details-after.png",
                        content_type="image/png",
                        storage_path="/tmp/evidence-flow-1.png",
                        sha256="a" * 64,
                        size_bytes=1234,
                        label="details-after",
                    ),
                    SlackAccessRequest(
                        id="slack-flow-1",
                        status="completed",
                        workspace_id="T123",
                        channel_id="C123",
                        user_id="U123",
                        user_name="requester",
                        normalized_payload={"app_key": "payroll_management", "employee_id": "E1007"},
                        servicenow_number=ticket.number,
                        servicenow_sys_id=ticket.sys_id,
                        created_job_ids=[job.id],
                    ),
                    SlackTicketThread(
                        ticket_number=ticket.number,
                        servicenow_sys_id=ticket.sys_id,
                        origin="slack",
                        channel_id="C123",
                        parent_message_ts="100.1",
                        thread_ts="100.1",
                        latest_status="closed",
                    ),
                    SlackOutboxItem(
                        status="sent",
                        event_source_type="servicenow_ticket",
                        event_source_id=ticket.id,
                        ticket_number=ticket.number,
                        channel_id="C123",
                        operation="post_message",
                        payload={"text": "closed"},
                        attempts=1,
                    ),
                ]
            )
            await session.commit()
            job_id = job.id

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            by_ticket = await client.get("/api/v1/flow-traces/by-ticket/INC0091001")
            by_job = await client.get(f"/api/v1/flow-traces/by-job/{job_id}")
            by_slack = await client.get("/api/v1/flow-traces/by-slack-request/slack-flow-1")

        assert by_ticket.status_code == 200
        assert by_job.status_code == 200
        assert by_slack.status_code == 200
        trace = by_ticket.json()
        assert trace["origin_summary"]["origin"] == "slack"
        assert trace["servicenow_ticket"]["number"] == "INC0091001"
        assert trace["slack_request"]["id"] == "slack-flow-1"
        assert [item["id"] for item in trace["jobs"]] == [job_id]
        assert trace["automation_results"][0]["final_status"] == "succeeded"
        assert trace["evidence"][0]["file_name"] == "E1007_Payroll_Viewer_details-after.png"
        assert "storage_path" not in trace["evidence"][0]
        assert trace["slack_ticket_thread"]["latest_status"] == "closed"
        assert trace["slack_outbox"][0]["operation"] == "post_message"
        assert trace["writeback_outcome"] == {
            "status": "complete",
            "ticket_status": "closed",
            "last_error": "",
        }
        assert {item["source"] for item in trace["timeline"]} >= {
            "servicenow_ticket",
            "automation_job",
            "automation_result",
            "evidence",
            "slack_outbox",
        }
        assert by_job.json()["servicenow_ticket"]["number"] == "INC0091001"
        assert by_slack.json()["jobs"][0]["id"] == job_id
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await engine.dispose()


async def _targeted_servicenow_sync_endpoint(monkeypatch):
    async def fake_sync_ticket(session, *, number=None, sys_id=None):
        assert number == "INC0090006"
        assert sys_id is None
        return {
            "ok": True,
            "fetched": 1,
            "created": 0,
            "updated": 1,
            "parsed": 1,
            "queued": 1,
            "writebacks": 0,
            "message": "Synced ServiceNow ticket INC0090006; parsed 1; queued 1.",
        }

    monkeypatch.setattr(servicenow_api.service, "sync_ticket_by_number_or_sys_id", fake_sync_ticket)

    async with app_client() as client:
        response = await client.post("/api/v1/servicenow/tickets/sync?number=INC0090006")

    assert response.status_code == 200
    assert response.json()["queued"] == 1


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


async def _agent_retry_success_clears_previous_error():
    async with app_client() as client:
        app_response = await client.post(
            "/api/v1/applications",
            json={
                "app_key": "payroll_management",
                "display_name": "Payroll Management App",
                "runtime_type": "desktop_fla_ui",
                "required_capability": "desktop_fla_ui",
                "allowed_actions": ["grant", "remove", "disable"],
                "active_recipe": "standard_grant_role",
            },
        )
        assert app_response.status_code == 201

        agent_response = await client.post(
            "/api/v1/agents/register",
            json={
                "name": "payroll-bot-01",
                "hostname": "win-vm-01",
                "os": "windows",
                "version": "0.1.0",
                "capabilities": ["desktop_fla_ui"],
                "supported_app_keys": ["payroll_management"],
                "supported_recipe_keys": ["standard_grant_role"],
            },
        )
        assert agent_response.status_code == 201
        token = agent_response.json()["token"]

        job_response = await client.post(
            "/api/v1/jobs",
            json={
                "app_key": "payroll_management",
                "action": "grant",
                "user_ref": {"employee_id": "E1007"},
                "entitlement_ref": {"role": "Payroll Viewer"},
                "source_type": "servicenow",
                "source_ref": {"number": "INC0092001"},
                "approval_ref": "INC0092001",
                "max_attempts": 3,
            },
        )
        assert job_response.status_code == 201
        job_id = job_response.json()["id"]

        first_claim = await client.post(
            "/api/v1/agent/jobs/claim",
            json={"limit": 1},
            headers={"X-Agent-Token": token},
        )
        assert first_claim.status_code == 200
        assert first_claim.json()["jobs"][0]["id"] == job_id

        failure = await client.post(
            f"/api/v1/agent/jobs/{job_id}/fail",
            json={
                "status": "technical_error",
                "message": "preamble failed once",
                "raw": {},
                "retry_after_seconds": 0,
            },
            headers={"X-Agent-Token": token},
        )
        assert failure.status_code == 200
        assert failure.json()["status"] == "retry_scheduled"
        assert failure.json()["last_error"] == "preamble failed once"

        second_claim = await client.post(
            "/api/v1/agent/jobs/claim",
            json={"limit": 1},
            headers={"X-Agent-Token": token},
        )
        assert second_claim.status_code == 200
        assert second_claim.json()["jobs"][0]["id"] == job_id
        assert second_claim.json()["jobs"][0]["attempts"] == 2

        completion = await client.post(
            f"/api/v1/agent/jobs/{job_id}/complete",
            json={
                "status": "succeeded",
                "message": "grant verified on retry",
                "before_state": {"entitlement_present": False},
                "after_state": {"entitlement_present": True},
                "raw": {},
                "evidence_ids": [],
            },
            headers={"X-Agent-Token": token},
        )
        assert completion.status_code == 200
        assert completion.json()["status"] == "succeeded"
        assert completion.json()["last_error"] == ""


def test_worker_health_api_marks_stale_workers_offline():
    anyio.run(_worker_health_api_marks_stale_workers_offline)


def test_agent_api_marks_stale_agents_offline():
    anyio.run(_agent_api_marks_stale_agents_offline)


async def _agent_api_marks_stale_agents_offline():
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
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/api/v1/agents/register",
                json={
                    "name": "old-mainframe-smoke",
                    "hostname": "linux-mainframe-demo",
                    "os": "linux",
                    "version": "0.1.0-smoke",
                    "capabilities": ["mainframe_3270"],
                    "supported_app_keys": ["mainframe_racf_demo"],
                    "supported_recipe_keys": ["mf_racf_grant_user"],
                },
            )
            assert response.status_code == 201
            agent_id = response.json()["agent"]["id"]

        async with session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema}"'))
            row = await session.get(AutomationAgent, agent_id)
            assert row is not None
            row.status = AgentStatus.ONLINE.value
            row.last_seen_at = utcnow() - timedelta(seconds=120)
            await session.commit()

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            agents_response = await client.get("/api/v1/agents?offline_after_seconds=30")

        assert agents_response.status_code == 200
        agents = agents_response.json()
        assert len(agents) == 1
        assert agents[0]["name"] == "old-mainframe-smoke"
        assert agents[0]["status"] == "offline"
        assert agents[0]["stale_seconds"] >= 120
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await engine.dispose()


async def _worker_health_api_marks_stale_workers_offline():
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
    try:
        async with session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema}"'))
            worker = await worker_health.record_heartbeat(
                session,
                worker_name="servicenow-intake-worker",
                worker_type="servicenow_intake",
                status=WorkerStatus.IDLE,
                poll_seconds=10,
                last_result={"fetched": 0, "queued": 0},
                mark_completed=True,
            )
            worker.last_heartbeat_at = utcnow() - timedelta(seconds=120)
            await session.commit()

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/api/v1/workers?offline_after_seconds=30")

        assert response.status_code == 200
        workers = response.json()
        assert len(workers) == 1
        assert workers[0]["worker_name"] == "servicenow-intake-worker"
        assert workers[0]["status"] == "offline"
        assert workers[0]["last_result"] == {"fetched": 0, "queued": 0}
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await engine.dispose()


def test_remove_technical_error_escalates_without_retry():
    anyio.run(_remove_technical_error_escalates_without_retry)


def test_agent_ensure_token_rotates_existing_bot():
    anyio.run(_agent_ensure_token_rotates_existing_bot)


def test_bot_claim_filters_supported_apps_and_recipes():
    anyio.run(_bot_claim_filters_supported_apps_and_recipes)


def test_mainframe_bot_claims_mainframe_recipe_only():
    anyio.run(_mainframe_bot_claims_mainframe_recipe_only)


def test_agent_with_active_job_does_not_claim_another_job():
    anyio.run(_agent_with_active_job_does_not_claim_another_job)


async def _agent_ensure_token_rotates_existing_bot():
    async with app_client() as client:
        payload = {
            "name": "payroll-bot-01",
            "hostname": "win-vm-01",
            "os": "windows",
            "version": "0.1.0",
            "capabilities": ["desktop_fla_ui"],
            "supported_app_keys": ["payroll_management"],
            "supported_recipe_keys": ["standard_grant_role"],
        }
        first_response = await client.post("/api/v1/agents/ensure-token", json=payload)
        assert first_response.status_code == 200
        first_token = first_response.json()["token"]

        heartbeat = await client.post(
            "/api/v1/agent/heartbeat",
            json={"status": "online"},
            headers={"X-Agent-Token": first_token},
        )
        assert heartbeat.status_code == 200

        second_response = await client.post(
            "/api/v1/agents/ensure-token",
            json=payload | {"supported_recipe_keys": ["standard_grant_role", "standard_remove_role"]},
        )
        assert second_response.status_code == 200
        second_body = second_response.json()
        second_token = second_body["token"]
        assert second_token != first_token
        assert second_body["agent"]["supported_recipe_keys"] == ["standard_grant_role", "standard_remove_role"]

        old_heartbeat = await client.post(
            "/api/v1/agent/heartbeat",
            json={"status": "online"},
            headers={"X-Agent-Token": first_token},
        )
        assert old_heartbeat.status_code == 401

        new_heartbeat = await client.post(
            "/api/v1/agent/heartbeat",
            json={"status": "online"},
            headers={"X-Agent-Token": second_token},
        )
        assert new_heartbeat.status_code == 200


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


async def _mainframe_bot_claims_mainframe_recipe_only():
    async with app_client() as client:
        for app in [
            {
                "app_key": "mainframe_racf_demo",
                "display_name": "Mainframe RACF Demo",
                "runtime_type": "mainframe_3270",
                "required_capability": "mainframe_3270",
                "active_recipe": "mf_racf_grant_user",
            },
            {
                "app_key": "payroll_management",
                "display_name": "Payroll Management App",
                "runtime_type": "desktop_fla_ui",
                "required_capability": "desktop_fla_ui",
                "active_recipe": "standard_grant_role",
            },
        ]:
            response = await client.post("/api/v1/applications", json=app)
            assert response.status_code == 201

        token = (
            await client.post(
                "/api/v1/agents/register",
                json={
                    "name": "mainframe-bot-01",
                    "hostname": "linux-bot-01",
                    "os": "linux",
                    "capabilities": ["mainframe_3270"],
                    "supported_app_keys": ["mainframe_racf_demo"],
                    "supported_recipe_keys": ["mf_racf_grant_user", "mf_racf_revoke_user"],
                },
            )
        ).json()["token"]

        mainframe_job = (
            await client.post(
                "/api/v1/jobs",
                json={
                    "app_key": "mainframe_racf_demo",
                    "action": "grant",
                    "user_ref": {"employee_id": "ZZZ1009"},
                    "entitlement_ref": {"role": "PAYROLL"},
                    "recipe_key": "mf_racf_grant_user",
                },
            )
        ).json()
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

        claim_response = await client.post(
            "/api/v1/agent/jobs/claim",
            json={"limit": 10},
            headers={"X-Agent-Token": token},
        )
        assert claim_response.status_code == 200
        claimed_jobs = claim_response.json()["jobs"]
        assert [job["id"] for job in claimed_jobs] == [mainframe_job["id"]]
        assert claimed_jobs[0]["id"] != payroll_job["id"]


async def _agent_with_active_job_does_not_claim_another_job():
    async with app_client() as client:
        response = await client.post(
            "/api/v1/applications",
            json={
                "app_key": "payroll_management",
                "display_name": "Payroll Management App",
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

        for employee_id in ["E1007", "E1008"]:
            response = await client.post(
                "/api/v1/jobs",
                json={
                    "app_key": "payroll_management",
                    "action": "grant",
                    "user_ref": {"employee_id": employee_id},
                    "entitlement_ref": {"role": "Payroll Viewer"},
                    "recipe_key": "standard_grant_role",
                },
            )
            assert response.status_code == 201

        first_claim = await client.post(
            "/api/v1/agent/jobs/claim",
            json={"limit": 10},
            headers={"X-Agent-Token": token},
        )
        assert first_claim.status_code == 200
        assert len(first_claim.json()["jobs"]) == 1

        second_claim = await client.post(
            "/api/v1/agent/jobs/claim",
            json={"limit": 10},
            headers={"X-Agent-Token": token},
        )
        assert second_claim.status_code == 200
        assert second_claim.json()["jobs"] == []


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
