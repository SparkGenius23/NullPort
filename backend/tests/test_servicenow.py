from __future__ import annotations

import os
from uuid import uuid4

import anyio
import respx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.db.base import Base
from app.services import servicenow


TEST_DATABASE_URL = os.environ.get(
    "AAP_TEST_DATABASE_URL",
    "postgresql+asyncpg://access:access@127.0.0.1:5432/access_automation",
)


def test_servicenow_sync_records_ticket_snapshot():
    anyio.run(_servicenow_sync_records_ticket_snapshot)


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
                            "short_description": "IAM POC - grant access",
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
                tickets = await servicenow.list_tickets(session)
                events = await servicenow.list_ticket_events(session, tickets[0].id)

        assert result["fetched"] == 1
        assert result["created"] == 1
        assert tickets[0].number == "INC0010001"
        assert tickets[0].sys_id == "abc123"
        assert tickets[0].state == "New"
        assert tickets[0].assignment_group == "IAM Ops"
        assert [event.event_type for event in events] == ["discovered", "synced"]
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await engine.dispose()
