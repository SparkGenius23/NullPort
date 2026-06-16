from __future__ import annotations

import os
from uuid import uuid4

import anyio
import respx
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.db.base import Base, utcnow
from app.db.models import AutomationJob, ServiceNowTicket
from app.services.applications import ensure_payroll_demo_application
from app.services import servicenow


TEST_DATABASE_URL = os.environ.get(
    "AAP_TEST_DATABASE_URL",
    "postgresql+asyncpg://access:access@127.0.0.1:5432/access_automation",
)


def test_servicenow_sync_records_ticket_snapshot():
    anyio.run(_servicenow_sync_records_ticket_snapshot)


def test_payroll_ticket_parser_extracts_structured_fields():
    payload = servicenow.parse_payroll_ticket(
        "IAM POC | app=payroll_management | employee=E1007 | email=e1007@example.com | action=grant | role=Payroll Viewer"
    )

    assert payload == {
        "app_key": "payroll_management",
        "employee_id": "E1007",
        "email": "e1007@example.com",
        "action": "grant",
        "role": "Payroll Viewer",
        "recipe_key": "standard_grant_role",
        "target_bot": "",
    }


def test_payroll_admin_parser_selects_elevated_recipe():
    payload = servicenow.parse_payroll_ticket(
        "IAM POC | app=payroll_management | employee=E1019 | action=grant | role=Payroll Admin"
    )

    assert payload["recipe_key"] == "elevated_grant_payroll_admin_confirm"


def test_runtime_config_reads_environment_after_settings_are_constructed(monkeypatch):
    env_names = [
        "AAP_SERVICENOW_INSTANCE_URL",
        "AAP_SERVICENOW_USERNAME",
        "AAP_SERVICENOW_PASSWORD",
        "AAP_SERVICENOW_TABLE",
        "AAP_SERVICENOW_ASSIGNMENT_QUERY",
        "AAP_SERVICENOW_LIMIT",
        "SN_INSTANCE",
        "SN_USER",
        "SN_PASS",
    ]
    for env_name in env_names:
        monkeypatch.delenv(env_name, raising=False)

    settings = Settings(database_url="postgresql+asyncpg://unused:unused@localhost/unused")

    monkeypatch.setenv("AAP_SERVICENOW_INSTANCE_URL", "dev.example.service-now.com")
    monkeypatch.setenv("AAP_SERVICENOW_USERNAME", "admin")
    monkeypatch.setenv("AAP_SERVICENOW_PASSWORD", "secret")
    monkeypatch.setenv("AAP_SERVICENOW_TABLE", "sc_req_item")
    monkeypatch.setenv("AAP_SERVICENOW_ASSIGNMENT_QUERY", "active=true")
    monkeypatch.setenv("AAP_SERVICENOW_LIMIT", "7")

    cfg = servicenow.get_runtime_config(settings)

    assert cfg.instance_url == "https://dev.example.service-now.com"
    assert cfg.username == "admin"
    assert cfg.password == "secret"
    assert cfg.table == "sc_req_item"
    assert cfg.assignment_query == "active=true"
    assert cfg.limit == 7


async def _servicenow_sync_records_ticket_snapshot():
    schema = f"aap_test_{uuid4().hex}"
    engine = create_async_engine(TEST_DATABASE_URL)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        await conn.execute(text(f'SET search_path TO "{schema}"'))
        await conn.run_sync(Base.metadata.create_all)

    settings = Settings(
        database_url="postgresql+asyncpg://unused:unused@localhost/unused",
        servicenow_instance_url="https://dev.example.service-now.com",
        servicenow_username="admin",
        servicenow_password="secret",
        servicenow_table="incident",
        servicenow_assignment_query="short_descriptionLIKEIAM POC",
    )

    try:
        with respx.mock(assert_all_called=True) as router:
            router.get("https://dev.example.service-now.com/api/now/table/incident").respond(
                json={
                    "result": [
                        {
                            "number": "INC0010001",
                            "sys_id": {"display_value": "abc123", "value": "abc123"},
                            "short_description": "IAM POC | app=payroll_management | employee=E1007 | email=e1007@example.com | action=grant | role=Payroll Viewer",
                            "description": "Demo payroll request",
                            "state": {"display_value": "New", "value": "1"},
                            "assignment_group": {"display_value": "IAM Ops", "value": "grp1"},
                            "opened_by": {"display_value": "Bhavesh", "value": "user1"},
                        }
                    ]
                }
            )

            async with session_factory() as session:
                await session.execute(text(f'SET search_path TO "{schema}"'))
                result = await servicenow.sync_tickets(session, settings)
                result_repeat = await servicenow.sync_tickets(session, settings)
                tickets = await servicenow.list_tickets(session)
                events = await servicenow.list_ticket_events(session, tickets[0].id)
                jobs = list((await session.execute(select(AutomationJob))).scalars())

        assert result["fetched"] == 1
        assert result["created"] == 1
        assert result["queued"] == 1
        assert result_repeat["queued"] == 0
        assert tickets[0].number == "INC0010001"
        assert tickets[0].sys_id == "abc123"
        assert tickets[0].state == "New"
        assert tickets[0].assignment_group == "IAM Ops"
        assert tickets[0].parsed_payload["employee_id"] == "E1007"
        assert tickets[0].created_job_ids == [jobs[0].id]
        assert len(jobs) == 1
        assert jobs[0].recipe_key == "standard_grant_role"
        assert [event.event_type for event in events] == [
            "discovered",
            "synced",
            "parsed",
            "job_queued",
            "writeback_pending",
            "synced",
        ]
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await engine.dispose()


def test_malformed_ticket_records_parse_failed_event():
    anyio.run(_malformed_ticket_records_parse_failed_event)


def test_successful_job_writeback_closes_ticket():
    anyio.run(_successful_job_writeback_closes_ticket)


async def _successful_job_writeback_closes_ticket():
    schema = f"aap_test_{uuid4().hex}"
    engine = create_async_engine(TEST_DATABASE_URL)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        await conn.execute(text(f'SET search_path TO "{schema}"'))
        await conn.run_sync(Base.metadata.create_all)

    settings = Settings(
        database_url="postgresql+asyncpg://unused:unused@localhost/unused",
        servicenow_instance_url="https://dev.example.service-now.com",
        servicenow_username="admin",
        servicenow_password="secret",
        servicenow_table="incident",
    )

    try:
        async with session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema}"'))
            app = await ensure_payroll_demo_application(session)
            job = AutomationJob(
                application_id=app.id,
                action="grant",
                user_ref={"employee_id": "E1007"},
                entitlement_ref={"role": "Payroll Viewer"},
                recipe_key="standard_grant_role",
                source_type="servicenow",
                source_ref={"sys_id": "ghi789"},
                status="succeeded",
                result_summary={"message": "grant verified"},
                completed_at=utcnow(),
            )
            session.add(job)
            await session.flush()
            ticket = ServiceNowTicket(
                number="INC0010003",
                sys_id="ghi789",
                table_name="incident",
                short_description="IAM POC | app=payroll_management | employee=E1007 | action=grant | role=Payroll Viewer",
                status="writeback_pending",
                writeback_status="waiting_for_job",
                created_job_ids=[job.id],
            )
            session.add(ticket)
            await session.commit()

            with respx.mock(assert_all_called=True) as router:
                route = router.patch("https://dev.example.service-now.com/api/now/table/incident/ghi789").respond(
                    json={"result": {"number": "INC0010003"}}
                )
                writebacks = await servicenow.process_completed_ticket_writebacks(session, settings=settings)
                events = await servicenow.list_ticket_events(session, ticket.id)

        assert writebacks == 1
        assert route.calls[0].request.content
        assert events[-1].event_type == "closed"
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await engine.dispose()


async def _malformed_ticket_records_parse_failed_event():
    schema = f"aap_test_{uuid4().hex}"
    engine = create_async_engine(TEST_DATABASE_URL)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        await conn.execute(text(f'SET search_path TO "{schema}"'))
        await conn.run_sync(Base.metadata.create_all)

    try:
        async with session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema}"'))
            ticket = ServiceNowTicket(
                number="INC0010002",
                sys_id="def456",
                short_description="IAM POC | app=payroll_management | employee=E1007 | action=grant",
                status="synced",
            )
            session.add(ticket)
            await session.commit()

            parsed, queued = await servicenow.process_ticket_queue(session)
            events = await servicenow.list_ticket_events(session, ticket.id)
            jobs = list((await session.execute(select(AutomationJob))).scalars())

        assert parsed == 0
        assert queued == 0
        assert jobs == []
        assert [event.event_type for event in events] == ["parse_failed"]
        assert events[0].message == "ticket missing required field(s): role"
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await engine.dispose()
