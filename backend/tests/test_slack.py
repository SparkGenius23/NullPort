from __future__ import annotations

import io
import os
from uuid import uuid4
from xml.sax.saxutils import escape
import zipfile

import anyio
import respx
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.db.base import Base
from app.db.models import AutomationJob, ServiceNowTicket, ServiceNowTicketEvent, SlackAccessRequest, SlackOutboxItem, SlackTicketThread
from app.domain.enums import SlackOutboxOperation, SlackOutboxStatus
from app.services import slack
from app.workers import slack_socket_worker


TEST_DATABASE_URL = os.environ.get(
    "AAP_TEST_DATABASE_URL",
    "postgresql+asyncpg://access:access@127.0.0.1:5432/access_automation",
)


def test_slack_supported_options_and_preview():
    anyio.run(_slack_supported_options_and_preview)


def test_slack_confirm_creates_servicenow_ticket_and_correlates_job():
    anyio.run(_slack_confirm_creates_servicenow_ticket_and_correlates_job)


def test_slack_confirm_is_idempotent_while_request_is_in_progress():
    anyio.run(_slack_confirm_is_idempotent_while_request_is_in_progress)


def test_slack_outbox_posts_parent_and_updates_thread():
    anyio.run(_slack_outbox_posts_parent_and_updates_thread)


def test_slack_ticket_events_ignore_synced_refreshes():
    anyio.run(_slack_ticket_events_ignore_synced_refreshes)


def test_slack_job_events_only_emit_major_milestones():
    anyio.run(_slack_job_events_only_emit_major_milestones)


def test_slack_access_request_list_reconciles_closed_ticket():
    anyio.run(_slack_access_request_list_reconciles_closed_ticket)


def test_slack_ticket_event_reconciles_closed_access_request():
    anyio.run(_slack_ticket_event_reconciles_closed_access_request)


def test_slack_request_option_modal_hides_routing_internals():
    anyio.run(_slack_request_option_modal_hides_routing_internals)


def test_slack_excel_request_file_creates_preview():
    anyio.run(_slack_excel_request_file_creates_preview)


def test_slack_excel_modal_exposes_file_upload():
    modal = slack_socket_worker.excel_request_modal("C1")
    modal_text = str(modal)

    assert modal["callback_id"] == "aap_excel_request_modal"
    assert "file_input" in modal_text
    assert "app" in modal_text
    assert slack_socket_worker.modal_file_ids(
        {
            "state": {
                "values": {
                    "request_file": {
                        "value": {
                            "files": [{"id": "F123"}],
                        }
                    }
                }
            }
        }
    ) == ["F123"]


async def _slack_supported_options_and_preview():
    async with test_session() as session:
        options = await slack.supported_options(session)
        assert {option["app_key"] for option in options} == {"mainframe_racf_demo", "payroll_management"}
        assert any(option["recipe_key"] == "standard_grant_role" for option in options)
        assert any(option["recipe_key"] == "mf_racf_revoke_user" for option in options)

        request = await slack.create_access_request(
            session,
            context=slack.SlackContext(
                workspace_id="T1",
                channel_id="C1",
                user_id="U1",
                user_name="Bhavesh",
            ),
            fields={
                "app": "payroll_management",
                "employee": "E1007",
                "action": "grant",
                "role": "Payroll Viewer",
                "reason": "demo access",
            },
            settings=Settings(slack_allowed_requester_ids="U1"),
        )

        assert request.status == "previewed"
        assert request.normalized_payload["recipe_key"] == "standard_grant_role"
        assert "Confirm and create ServiceNow ticket" in slack.preview_text(request)
        assert "Recipe:" not in slack.preview_text(request)


async def _slack_confirm_creates_servicenow_ticket_and_correlates_job():
    async with test_session() as session:
        settings = Settings(
            servicenow_instance_url="https://dev.example.service-now.com",
            servicenow_username="admin",
            servicenow_password="secret",
            servicenow_table="incident",
            slack_allowed_requester_ids="U1",
        )
        request = await slack.create_access_request(
            session,
            context=slack.SlackContext(workspace_id="T1", channel_id="C1", user_id="U1", user_name="Bhavesh"),
            fields={
                "app": "payroll_management",
                "employee": "E1007",
                "email": "e1007@example.test",
                "action": "grant",
                "role": "Payroll Viewer",
                "reason": "demo access",
            },
            settings=settings,
        )
        record = {
            "number": "INC0090001",
            "sys_id": {"display_value": "slack123", "value": "slack123"},
            "short_description": "IAM POC | app=payroll_management | employee=E1007 | action=grant | role=Payroll Viewer | source=slack",
            "description": "\n".join(
                [
                    "IAM POC Slack automation request.",
                    "source=slack",
                    f"slack_request_id={request.id}",
                    "slack_workspace_id=T1",
                    "slack_channel_id=C1",
                    "slack_user_id=U1",
                    "requested_by=Bhavesh",
                    "app=payroll_management",
                    "employee=E1007",
                    "email=e1007@example.test",
                    "action=grant",
                    "role=Payroll Viewer",
                    "reason=demo access",
                ]
            ),
            "state": {"display_value": "New", "value": "1"},
            "assignment_group": {"display_value": "IAM Ops", "value": "grp1"},
            "opened_by": {"display_value": "Bhavesh", "value": "user1"},
        }

        with respx.mock(assert_all_called=True) as router:
            router.post("https://dev.example.service-now.com/api/now/table/incident").respond(
                json={"result": {"number": "INC0090001", "sys_id": "slack123"}}
            )
            router.get("https://dev.example.service-now.com/api/now/table/incident").respond(json={"result": [record]})
            router.get("https://dev.example.service-now.com/api/now/attachment").respond(json={"result": []})

            confirmed = await slack.confirm_access_request(session, request.id, settings=settings)

        jobs = list((await session.execute(select(AutomationJob))).scalars())
        assert confirmed.servicenow_number == "INC0090001"
        assert confirmed.status == "job_queued"
        assert len(jobs) == 1
        assert jobs[0].source_ref["request_source"] == "slack"
        assert jobs[0].source_ref["slack_request_id"] == request.id


async def _slack_confirm_is_idempotent_while_request_is_in_progress():
    async with test_session() as session:
        settings = Settings(
            servicenow_instance_url="https://dev.example.service-now.com",
            servicenow_username="admin",
            servicenow_password="secret",
            servicenow_table="incident",
            slack_allowed_requester_ids="U1",
        )
        request = await slack.create_access_request(
            session,
            context=slack.SlackContext(workspace_id="T1", channel_id="C1", user_id="U1", user_name="Bhavesh"),
            fields={
                "app": "payroll_management",
                "employee": "E1007",
                "email": "e1007@example.test",
                "action": "grant",
                "role": "Payroll Viewer",
                "reason": "demo access",
            },
            settings=settings,
        )
        request.status = "confirmed"
        request.confirmation_status = "confirmed"
        session.add(request)
        await session.commit()

        with respx.mock(assert_all_called=True):
            confirmed = await slack.confirm_access_request(session, request.id, settings=settings)

        tickets = list((await session.execute(select(ServiceNowTicket))).scalars())
        assert confirmed.id == request.id
        assert confirmed.status == "confirmed"
        assert confirmed.servicenow_number == ""
        assert tickets == []


async def _slack_outbox_posts_parent_and_updates_thread():
    async with test_session() as session:
        thread = SlackTicketThread(
            ticket_number="INC0090002",
            servicenow_sys_id="abc123",
            origin="ServiceNow",
            channel_id="C1",
            latest_status="synced",
        )
        session.add(thread)
        await session.flush()
        await slack.enqueue_outbox(
            session,
            operation=SlackOutboxOperation.POST_PARENT,
            channel_id="C1",
            ticket_number="INC0090002",
            payload={"text": "INC0090002 | ServiceNow | request | synced", "thread_id": thread.id},
        )
        await session.commit()

        sent = await slack.process_outbox_once(session, client=FakeSlackClient(), settings=Settings(slack_bot_token="xoxb-test"))

        items = list((await session.execute(select(SlackOutboxItem))).scalars())
        refreshed_thread = await session.get(SlackTicketThread, thread.id)
        assert sent == 1
        assert items[0].status == SlackOutboxStatus.SENT.value
        assert refreshed_thread is not None
        assert refreshed_thread.parent_message_ts == "123.456"
        assert refreshed_thread.thread_ts == "123.456"


async def _slack_ticket_events_ignore_synced_refreshes():
    async with test_session() as session:
        ticket = ServiceNowTicket(
            number="INC0090003",
            sys_id="sync123",
            table_name="incident",
            short_description="IAM POC payroll request",
            status="closed",
        )
        session.add(ticket)
        await session.flush()
        event = ServiceNowTicketEvent(
            ticket_id=ticket.id,
            event_type="synced",
            message="ticket snapshot refreshed from ServiceNow",
            payload={"state": "Resolved"},
        )
        session.add(event)
        await session.flush()

        await slack.enqueue_ticket_event_milestone(
            session,
            ticket,
            event,
            settings=Settings(slack_bot_token="xoxb-test", slack_live_feed_channel_id="C1"),
        )

        items = list((await session.execute(select(SlackOutboxItem))).scalars())
        threads = list((await session.execute(select(SlackTicketThread))).scalars())
        assert items == []
        assert threads == []


async def _slack_job_events_only_emit_major_milestones():
    async with test_session() as session:
        ticket = ServiceNowTicket(
            number="INC0090005",
            sys_id="job123",
            table_name="incident",
            short_description="IAM POC payroll request",
            status="job_queued",
        )
        session.add(ticket)
        await session.flush()
        job = AutomationJob(
            id=str(uuid4()),
            application_id=str(uuid4()),
            action="grant",
            user_ref={"employee_id": "E1007"},
            entitlement_ref={"role": "Payroll Viewer"},
            recipe_key="standard_grant_role",
            source_type="servicenow",
            source_ref={"number": "INC0090005"},
            approval_ref="INC0090005",
        )

        await slack.enqueue_job_event_milestone(
            session,
            job,
            event_source_id="step-event",
            event_type="step",
            message="search_user",
            settings=Settings(slack_bot_token="xoxb-test", slack_live_feed_channel_id="C1"),
        )
        items = list((await session.execute(select(SlackOutboxItem))).scalars())
        assert items == []

        await slack.enqueue_job_event_milestone(
            session,
            job,
            event_source_id="started-event",
            event_type="started",
            message="started grant for E1007/Payroll Viewer",
            settings=Settings(slack_bot_token="xoxb-test", slack_live_feed_channel_id="C1"),
        )
        items = list((await session.execute(select(SlackOutboxItem).order_by(SlackOutboxItem.created_at))).scalars())
        assert [item.operation for item in items] == [
            SlackOutboxOperation.POST_PARENT.value,
            SlackOutboxOperation.POST_THREAD_REPLY.value,
        ]


async def _slack_access_request_list_reconciles_closed_ticket():
    async with test_session() as session:
        request = SlackAccessRequest(
            status="job_queued",
            workspace_id="T1",
            channel_id="C1",
            user_id="U1",
            user_name="Bhavesh",
            servicenow_number="INC0090004",
            servicenow_sys_id="closed123",
            created_job_ids=["job1"],
            normalized_payload={
                "app_key": "payroll_management",
                "employee_id": "E1007",
                "action": "grant",
                "role": "Payroll Viewer",
            },
        )
        ticket = ServiceNowTicket(
            number="INC0090004",
            sys_id="closed123",
            table_name="incident",
            short_description="IAM POC payroll request",
            status="closed",
            writeback_status="complete",
            created_job_ids=["job1"],
        )
        session.add_all([request, ticket])
        await session.commit()

        rows = await slack.list_access_requests(session)

        assert rows[0].id == request.id
        assert rows[0].status == "completed"


async def _slack_ticket_event_reconciles_closed_access_request():
    async with test_session() as session:
        request = SlackAccessRequest(
            status="job_queued",
            workspace_id="T1",
            channel_id="C1",
            user_id="U1",
            user_name="Bhavesh",
            servicenow_number="INC0090006",
            servicenow_sys_id="closed456",
            created_job_ids=["job1"],
            normalized_payload={
                "app_key": "payroll_management",
                "employee_id": "E1007",
                "action": "grant",
                "role": "Payroll Viewer",
            },
        )
        ticket = ServiceNowTicket(
            number="INC0090006",
            sys_id="closed456",
            table_name="incident",
            short_description="IAM POC payroll request",
            status="closed",
            writeback_status="complete",
            created_job_ids=["job1"],
        )
        session.add_all([request, ticket])
        await session.flush()
        event = ServiceNowTicketEvent(
            ticket_id=ticket.id,
            event_type="closed",
            message="ServiceNow ticket closed",
            payload={"state": "Resolved"},
        )
        session.add(event)
        await session.flush()

        await slack.enqueue_ticket_event_milestone(
            session,
            ticket,
            event,
            settings=Settings(slack_bot_token="", slack_live_feed_channel_id=""),
        )
        await session.commit()

        refreshed = await session.get(SlackAccessRequest, request.id)
        assert refreshed is not None
        assert refreshed.status == "completed"


async def _slack_request_option_modal_hides_routing_internals():
    async with test_session() as session:
        options = await slack.supported_options(session)
        payroll_viewer = next(option for option in options if option["label"] == "Grant Payroll Viewer")
        request = await slack.create_access_request(
            session,
            context=slack.SlackContext(workspace_id="T1", channel_id="C1", user_id="U1", user_name="Bhavesh"),
            fields={
                "request_option": slack.request_option_value(payroll_viewer),
                "employee": "E1007",
                "reason": "least privilege access for payroll report",
            },
            settings=Settings(slack_allowed_requester_ids="U1"),
        )
        modal = slack_socket_worker.request_modal("C1", options)
        modal_text = str(modal)

        assert request.normalized_payload["app_key"] == "payroll_management"
        assert request.normalized_payload["action"] == "grant"
        assert request.normalized_payload["role"] == "Payroll Viewer"
        assert request.normalized_payload["recipe_key"] == "standard_grant_role"
        assert request.input_payload == {
            "request_option": slack.request_option_value(payroll_viewer),
            "employee": "E1007",
            "reason": "least privilege access for payroll report",
        }
        assert slack.request_option_label(payroll_viewer) == "Payroll Management App - Grant Payroll Viewer"
        assert "target_bot" not in modal_text
        assert "Application key" not in modal_text
        assert "recipe_key" not in modal_text
        assert "Target user" in modal_text
        assert "Business reason" in modal_text


async def _slack_excel_request_file_creates_preview():
    async with test_session() as session:
        content = build_xlsx(
            [
                ["app", "user", "action", "role", "reason"],
                ["Payroll Management App", "E1007", "add", "Payroll Viewer", "Quarterly payroll report"],
            ]
        )
        request = await slack.create_access_request_from_file(
            session,
            context=slack.SlackContext(workspace_id="T1", channel_id="C1", user_id="U1", user_name="Bhavesh"),
            file_name="access-request.xlsx",
            content=content,
            settings=Settings(slack_allowed_requester_ids="U1"),
        )
        payload = slack.build_servicenow_payload(request)

        assert request.status == "previewed"
        assert request.normalized_payload["app_key"] == "payroll_management"
        assert request.normalized_payload["action"] == "grant"
        assert request.normalized_payload["role"] == "Payroll Viewer"
        assert request.normalized_payload["source"] == "slack_excel"
        assert request.input_payload["source_file_name"] == "access-request.xlsx"
        assert request.input_payload["source_row"] == "2"
        assert "source=slack_excel" in payload["description"]
        assert "source_file_name=access-request.xlsx" in payload["description"]
        assert "source_row=2" in payload["description"]


class FakeSlackClient:
    async def call(self, method: str, payload: dict):
        assert method == "chat.postMessage"
        assert payload["channel"] == "C1"
        return {"ok": True, "ts": "123.456"}


class test_session:
    def __init__(self) -> None:
        self.schema = f"aap_test_{uuid4().hex}"
        self.engine = create_async_engine(TEST_DATABASE_URL)
        self.session_factory = async_sessionmaker(self.engine, expire_on_commit=False)
        self.session = None

    async def __aenter__(self):
        async with self.engine.begin() as conn:
            await conn.execute(text(f'CREATE SCHEMA "{self.schema}"'))
            await conn.execute(text(f'SET search_path TO "{self.schema}"'))
            await conn.run_sync(Base.metadata.create_all)
        self.session = self.session_factory()
        await self.session.execute(text(f'SET search_path TO "{self.schema}"'))
        return self.session

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if self.session:
            await self.session.close()
        async with self.engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{self.schema}" CASCADE'))
        await self.engine.dispose()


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
