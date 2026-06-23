from __future__ import annotations

import io
import json
import os
from uuid import uuid4
from xml.sax.saxutils import escape
import zipfile

import anyio
import respx
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.db.base import Base, utcnow
from app.db.models import AutomationJob, ServiceNowTicket, TargetApplication
from app.services.applications import ensure_payroll_demo_application
from app.services import servicenow


TEST_DATABASE_URL = os.environ.get(
    "AAP_TEST_DATABASE_URL",
    "postgresql+asyncpg://access:access@127.0.0.1:5432/access_automation",
)


def test_servicenow_sync_records_ticket_snapshot():
    anyio.run(_servicenow_sync_records_ticket_snapshot)


def test_servicenow_sync_uses_payroll_request_attachment():
    anyio.run(_servicenow_sync_uses_payroll_request_attachment)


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


def test_ticket_parser_keeps_empty_line_fields_empty():
    payload = servicenow.parse_payroll_ticket(
        "IAM POC | app=payroll_management | employee=E1007 | action=grant | role=Payroll Viewer",
        "\n".join(["email=", "action=grant", "target_bot=payroll-bot-01"]),
    )

    assert payload["email"] == ""
    assert payload["action"] == "grant"
    assert payload["target_bot"] == "payroll-bot-01"


def test_payroll_admin_parser_selects_elevated_recipe():
    payload = servicenow.parse_payroll_ticket(
        "IAM POC | app=payroll_management | employee=E1019 | action=grant | role=Payroll Admin"
    )

    assert payload["recipe_key"] == "elevated_grant_payroll_admin_confirm"


def test_payroll_request_xlsx_parser_extracts_rows():
    content = build_xlsx(
        [
            ["app", "employee", "email", "action", "role", "target_bot"],
            ["payroll_management", "E1019", "e1019@example.com", "grant", "Payroll Admin", "payroll-bot-01"],
        ]
    )

    rows = servicenow.parse_payroll_request_attachment("payroll-request.xlsx", content)
    payload = servicenow.normalize_payroll_request(rows[0][1])

    assert rows[0][0] == 2
    assert payload["employee_id"] == "E1019"
    assert payload["recipe_key"] == "elevated_grant_payroll_admin_confirm"


def test_mainframe_ticket_parser_extracts_structured_fields():
    payload = servicenow.parse_automation_ticket(
        "IAM POC | app=mainframe_racf_demo | mainframe_user=ZZZ1009 | action=grant | group=PAYROLL | target_bot=mainframe-bot-01"
    )

    assert payload == {
        "app_key": "mainframe_racf_demo",
        "employee_id": "ZZZ1009",
        "email": "",
        "action": "grant",
        "role": "PAYROLL",
        "recipe_key": "mf_racf_grant_user",
        "target_bot": "mainframe-bot-01",
    }


def test_mainframe_request_xlsx_parser_extracts_rows():
    content = build_xlsx(
        [
            ["app", "mainframe_user", "action", "group", "target_bot"],
            ["mainframe_racf_demo", "ZZZ1008", "remove", "PAYROLL", "mainframe-bot-01"],
        ]
    )

    rows = servicenow.parse_request_attachment("mainframe-request.xlsx", content)
    payload = servicenow.normalize_mainframe_request(rows[0][1])

    assert rows[0][0] == 2
    assert payload["employee_id"] == "ZZZ1008"
    assert payload["recipe_key"] == "mf_racf_revoke_user"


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
            router.get("https://dev.example.service-now.com/api/now/attachment").respond(json={"result": []})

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
        assert result_repeat["updated"] == 0
        assert result_repeat["queued"] == 0
        assert tickets[0].number == "INC0010001"
        assert tickets[0].sys_id == "abc123"
        assert tickets[0].state == "New"
        assert tickets[0].assignment_group == "IAM Ops"
        assert tickets[0].parsed_payload["requests"][0]["employee_id"] == "E1007"
        assert tickets[0].created_job_ids == [jobs[0].id]
        assert len(jobs) == 1
        assert jobs[0].recipe_key == "standard_grant_role"
        assert [event.event_type for event in events] == [
            "discovered",
            "synced",
            "parsed",
            "job_queued",
            "writeback_pending",
        ]
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await engine.dispose()


async def _servicenow_sync_uses_payroll_request_attachment():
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
    request_file = build_xlsx(
        [
            ["app", "employee", "email", "action", "role", "target_bot"],
            ["payroll_management", "E1007", "e1007@example.com", "remove", "Payroll Viewer", "payroll-bot-01"],
        ]
    )

    try:
        with respx.mock(assert_all_called=True) as router:
            router.get("https://dev.example.service-now.com/api/now/table/incident").respond(
                json={
                    "result": [
                        {
                            "number": "INC0010010",
                            "sys_id": {"display_value": "att123", "value": "att123"},
                            "short_description": "IAM POC payroll request attached",
                            "description": "See attached payroll request spreadsheet.",
                            "state": {"display_value": "New", "value": "1"},
                            "assignment_group": {"display_value": "IAM Ops", "value": "grp1"},
                            "opened_by": {"display_value": "Bhavesh", "value": "user1"},
                        }
                    ]
                }
            )
            router.get("https://dev.example.service-now.com/api/now/attachment").respond(
                json={
                    "result": [
                        {
                            "sys_id": "file123",
                            "file_name": "payroll-request.xlsx",
                            "content_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            "size_bytes": str(len(request_file)),
                        }
                    ]
                }
            )
            router.get("https://dev.example.service-now.com/api/now/attachment/file123/file").respond(
                content=request_file,
                headers={"content-type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"},
            )

            async with session_factory() as session:
                await session.execute(text(f'SET search_path TO "{schema}"'))
                result = await servicenow.sync_tickets(session, settings)
                tickets = await servicenow.list_tickets(session)
                events = await servicenow.list_ticket_events(session, tickets[0].id)
                jobs = list((await session.execute(select(AutomationJob))).scalars())

        assert result["queued"] == 1
        assert tickets[0].parsed_payload["requests"][0]["source"] == "attachment"
        assert tickets[0].raw["attachments"][0]["file_name"] == "payroll-request.xlsx"
        assert jobs[0].recipe_key == "standard_remove_role"
        assert jobs[0].source_ref["request_source"] == "attachment"
        assert "attachment_parsed" in [event.event_type for event in events]
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await engine.dispose()


def test_malformed_ticket_records_parse_failed_event():
    anyio.run(_malformed_ticket_records_parse_failed_event)


def test_successful_job_writeback_closes_ticket():
    anyio.run(_successful_job_writeback_closes_ticket)


def test_writeback_can_target_single_job():
    anyio.run(_writeback_can_target_single_job)


def test_failed_writeback_can_be_retried_when_requested():
    anyio.run(_failed_writeback_can_be_retried_when_requested)


def test_queue_status_excludes_disabled_application_jobs():
    anyio.run(_queue_status_excludes_disabled_application_jobs)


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
        payload = json.loads(route.calls[0].request.content)
        assert payload["close_code"] == "Resolved by request"
        assert events[-1].event_type == "closed"
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await engine.dispose()


async def _writeback_can_target_single_job():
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
            jobs: list[AutomationJob] = []
            tickets: list[ServiceNowTicket] = []
            for index, sys_id in enumerate(["target123", "other456"], start=1):
                job = AutomationJob(
                    application_id=app.id,
                    action="grant",
                    user_ref={"employee_id": f"E100{index}"},
                    entitlement_ref={"role": "Payroll Viewer"},
                    recipe_key="standard_grant_role",
                    source_type="servicenow",
                    source_ref={"sys_id": sys_id},
                    status="succeeded",
                    result_summary={"message": "grant verified"},
                    completed_at=utcnow(),
                )
                session.add(job)
                await session.flush()
                jobs.append(job)
                ticket = ServiceNowTicket(
                    number=f"INC00100{index}",
                    sys_id=sys_id,
                    table_name="incident",
                    short_description="IAM POC | app=payroll_management | action=grant | role=Payroll Viewer",
                    status="writeback_pending",
                    writeback_status="waiting_for_job",
                    created_job_ids=[job.id],
                )
                tickets.append(ticket)
                session.add(ticket)
            await session.commit()

            with respx.mock(assert_all_called=True) as router:
                route = router.patch("https://dev.example.service-now.com/api/now/table/incident/target123").respond(
                    json={"result": {"number": "INC001001"}}
                )
                writebacks = await servicenow.process_completed_ticket_writebacks(
                    session,
                    settings=settings,
                    job_id=jobs[0].id,
                )
                refreshed_target = await session.get(ServiceNowTicket, tickets[0].id)
                refreshed_other = await session.get(ServiceNowTicket, tickets[1].id)

        assert writebacks == 1
        assert route.called
        assert refreshed_target is not None
        assert refreshed_target.writeback_status == "complete"
        assert refreshed_other is not None
        assert refreshed_other.writeback_status == "waiting_for_job"
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await engine.dispose()


async def _failed_writeback_can_be_retried_when_requested():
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
                source_ref={"sys_id": "retry123"},
                status="succeeded",
                result_summary={"message": "grant verified"},
                completed_at=utcnow(),
            )
            session.add(job)
            await session.flush()
            ticket = ServiceNowTicket(
                number="INC0010099",
                sys_id="retry123",
                table_name="incident",
                short_description="IAM POC | app=payroll_management | employee=E1007 | action=grant | role=Payroll Viewer",
                status="writeback_failed",
                writeback_status="failed",
                last_error="ServiceNow writeback returned HTTP 403 Forbidden.",
                created_job_ids=[job.id],
            )
            session.add(ticket)
            await session.commit()

            with respx.mock(assert_all_called=True) as router:
                route = router.patch("https://dev.example.service-now.com/api/now/table/incident/retry123").respond(
                    json={"result": {"number": "INC0010099"}}
                )
                writebacks = await servicenow.process_completed_ticket_writebacks(
                    session,
                    settings=settings,
                    include_failed=True,
                )
                refreshed = await session.get(ServiceNowTicket, ticket.id)

        assert writebacks == 1
        assert route.called
        assert refreshed is not None
        assert refreshed.status == "closed"
        assert refreshed.writeback_status == "complete"
        assert refreshed.last_error == ""
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await engine.dispose()


async def _queue_status_excludes_disabled_application_jobs():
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
            active_app = TargetApplication(
                app_key="active_payroll",
                display_name="Active Payroll",
                runtime_type="desktop_fla_ui",
                required_capability="desktop_fla_ui",
                allowed_actions=["grant"],
                active_recipe="standard_grant_role",
                enabled=True,
            )
            disabled_app = TargetApplication(
                app_key="legacy_desktop_app",
                display_name="Legacy Desktop App",
                runtime_type="desktop_fla_ui",
                required_capability="desktop_fla_ui",
                allowed_actions=["grant"],
                active_recipe="default",
                enabled=False,
            )
            session.add_all([active_app, disabled_app])
            await session.flush()
            session.add_all(
                [
                    AutomationJob(
                        application_id=active_app.id,
                        action="grant",
                        user_ref={"employee_id": "E1007"},
                        entitlement_ref={"role": "Payroll Viewer"},
                        recipe_key="standard_grant_role",
                        status="queued",
                    ),
                    AutomationJob(
                        application_id=disabled_app.id,
                        action="grant",
                        user_ref={"employee_id": "E2002"},
                        entitlement_ref={"role": "Finance Auditor"},
                        recipe_key="default",
                        status="queued",
                    ),
                ]
            )
            await session.commit()

            status = await servicenow.queue_status(session)

        assert status["bot_job_queue"] == {"queued": 1}
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await engine.dispose()


def build_xlsx(rows: list[list[str]]) -> bytes:
    sheet_rows: list[str] = []
    for row_index, row in enumerate(rows, start=1):
        cells: list[str] = []
        for col_index, value in enumerate(row, start=1):
            cell_ref = f"{xlsx_col(col_index)}{row_index}"
            cells.append(f'<c r="{cell_ref}" t="inlineStr"><is><t>{escape(value)}</t></is></c>')
        sheet_rows.append(f'<row r="{row_index}">{"".join(cells)}</row>')

    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(sheet_rows)}</sheetData>'
        "</worksheet>"
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="Requests" sheetId="1" r:id="rId1"/></sheets>'
        "</workbook>"
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/>'
        "</Relationships>"
    )
    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        "</Types>"
    )
    package_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/>'
        "</Relationships>"
    )

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as workbook:
        workbook.writestr("[Content_Types].xml", content_types_xml)
        workbook.writestr("_rels/.rels", package_rels_xml)
        workbook.writestr("xl/workbook.xml", workbook_xml)
        workbook.writestr("xl/_rels/workbook.xml.rels", rels_xml)
        workbook.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buffer.getvalue()


def xlsx_col(index: int) -> str:
    result = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        result = chr(ord("A") + remainder) + result
    return result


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
            parsed_repeat, queued_repeat = await servicenow.process_ticket_queue(session)
            targeted_parsed, targeted_queued = await servicenow.process_ticket_queue(session, number="INC0010002")
            events = await servicenow.list_ticket_events(session, ticket.id)
            jobs = list((await session.execute(select(AutomationJob))).scalars())

        assert parsed == 0
        assert queued == 0
        assert parsed_repeat == 0
        assert queued_repeat == 0
        assert targeted_parsed == 0
        assert targeted_queued == 0
        assert jobs == []
        assert [event.event_type for event in events] == ["parse_failed", "parse_failed"]
        assert events[0].message == "ticket missing required field(s): role"
        assert events[1].message == "ticket missing required field(s): role"
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await engine.dispose()
