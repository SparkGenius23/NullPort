from __future__ import annotations

import argparse
import asyncio
from contextlib import suppress
import logging
from typing import Any

from app.core.config import get_settings
from app.db.session import AsyncSessionLocal
from app.domain.enums import WorkerStatus
from app.services import slack
from app.services import worker_health


LOGGER = logging.getLogger(__name__)
DEFAULT_WORKER_NAME = "slack-socket-worker"
WORKER_TYPE = "slack_socket"


def build_preview_blocks(request: Any) -> list[dict[str, Any]]:
    text = slack.preview_text(request)
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": text}},
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Confirm and create ServiceNow ticket"},
                    "style": "primary",
                    "action_id": "aap_confirm_request",
                    "value": request.id,
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Cancel"},
                    "style": "danger",
                    "action_id": "aap_cancel_request",
                    "value": request.id,
                },
            ],
        },
    ]


def confirm_progress_text(request_id: str) -> str:
    return (
        f"Creating ServiceNow ticket for Slack access request `{request_id}`. "
        "The request was accepted; please do not submit it again."
    )


def confirm_result_text(request: Any) -> str:
    ticket_ref = request.servicenow_number or request.servicenow_sys_id
    if ticket_ref:
        return (
            f"ServiceNow ticket `{ticket_ref}` is tracking Slack access request `{request.id}`. "
            f"Status: `{request.status}`."
        )
    if request.status == "confirmed":
        return (
            f"Slack access request `{request.id}` is already confirmed and ServiceNow ticket creation is in progress."
        )
    return f"Slack access request `{request.id}` status: `{request.status}`."


def friendly_slack_error(exc: Exception) -> str:
    message = str(exc)
    if "files:read" in message:
        return (
            "Slack upload intake needs the Bot Token Scope `files:read`. "
            "Add that scope in the Slack app OAuth settings, reinstall the app to the workspace, "
            "restart the Slack socket worker, then retry `/aap request excel`."
        )
    return f"Request failed: {message}"


def request_modal(trigger_channel_id: str, options: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "type": "modal",
        "callback_id": "aap_request_modal",
        "private_metadata": trigger_channel_id,
        "title": {"type": "plain_text", "text": "Access request"},
        "submit": {"type": "plain_text", "text": "Preview"},
        "close": {"type": "plain_text", "text": "Cancel"},
        "blocks": [
            request_option_block(options),
            input_block("employee", "Target user", "E1007 or ZZZ1009"),
            input_block("reason", "Business reason", "Demo access request"),
        ],
    }


def excel_request_modal(trigger_channel_id: str) -> dict[str, Any]:
    return {
        "type": "modal",
        "callback_id": "aap_excel_request_modal",
        "private_metadata": trigger_channel_id,
        "title": {"type": "plain_text", "text": "Excel request"},
        "submit": {"type": "plain_text", "text": "Preview"},
        "close": {"type": "plain_text", "text": "Cancel"},
        "blocks": [
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": slack.excel_template_text()},
            },
            {
                "type": "input",
                "block_id": "request_file",
                "label": {"type": "plain_text", "text": "Request file"},
                "element": {
                    "type": "file_input",
                    "action_id": "value",
                    "filetypes": ["xlsx", "csv"],
                    "max_files": 1,
                },
            },
            input_block("reason", "Business reason", "Least privilege access for payroll report", optional=True),
        ],
    }


def request_option_block(options: list[dict[str, Any]]) -> dict[str, Any]:
    slack_options = [
        {
            "text": {"type": "plain_text", "text": slack.request_option_label(option)[:75]},
            "value": slack.request_option_value(option)[:75],
        }
        for option in options
    ]
    return {
        "type": "input",
        "block_id": "request_option",
        "label": {"type": "plain_text", "text": "Access"},
        "element": {
            "type": "static_select",
            "action_id": "value",
            "placeholder": {"type": "plain_text", "text": "Choose supported access"},
            "options": slack_options,
        },
    }


def input_block(block_id: str, label: str, placeholder: str, *, optional: bool = False) -> dict[str, Any]:
    return {
        "type": "input",
        "block_id": block_id,
        "optional": optional,
        "label": {"type": "plain_text", "text": label},
        "element": {
            "type": "plain_text_input",
            "action_id": "value",
            "placeholder": {"type": "plain_text", "text": placeholder},
        },
    }


def modal_values(view: dict[str, Any]) -> dict[str, str]:
    values = view.get("state", {}).get("values", {})
    fields: dict[str, str] = {}
    for block_id, actions in values.items():
        action = actions.get("value", {})
        selected = action.get("selected_option") or {}
        fields[block_id] = str(selected.get("value") or action.get("value") or "").strip()
    return {key: value for key, value in fields.items() if value}


def modal_file_ids(view: dict[str, Any]) -> list[str]:
    values = view.get("state", {}).get("values", {})
    file_ids: list[str] = []
    for actions in values.values():
        for action in actions.values():
            files = action.get("files") or action.get("selected_files") or []
            if isinstance(files, list):
                for item in files:
                    if isinstance(item, dict) and item.get("id"):
                        file_ids.append(str(item["id"]))
                    elif isinstance(item, str):
                        file_ids.append(item)
            file_obj = action.get("file")
            if isinstance(file_obj, dict) and file_obj.get("id"):
                file_ids.append(str(file_obj["id"]))
            if isinstance(action.get("value"), str) and action["value"].startswith("F"):
                file_ids.append(str(action["value"]))
    return file_ids


def slack_context_from_body(body: dict[str, Any], *, channel_id: str | None = None) -> slack.SlackContext:
    channel = body.get("channel") or {}
    user = body.get("user") or {}
    return slack.SlackContext(
        workspace_id=str(body.get("team_id") or (body.get("team") or {}).get("id") or ""),
        channel_id=str(channel_id or channel.get("id") or body.get("channel_id") or ""),
        channel_name=str(channel.get("name") or ""),
        user_id=str(user.get("id") or body.get("user_id") or ""),
        user_name=str(user.get("username") or user.get("name") or body.get("user_name") or ""),
        message_ts=str(body.get("message_ts") or body.get("trigger_id") or ""),
        thread_ts=str(body.get("thread_ts") or ""),
    )


async def record_health(
    *,
    worker_name: str,
    status: WorkerStatus,
    poll_seconds: int,
    last_error: str | None = "",
    last_result: dict | None = None,
    mark_started: bool = False,
    mark_completed: bool = False,
) -> None:
    async with AsyncSessionLocal() as session:
        await worker_health.record_heartbeat(
            session,
            worker_name=worker_name,
            worker_type=WORKER_TYPE,
            status=status,
            poll_seconds=poll_seconds,
            last_error=last_error,
            last_result=last_result,
            mark_started=mark_started,
            mark_completed=mark_completed,
        )


def configuration_status() -> tuple[WorkerStatus | None, str]:
    settings = get_settings()
    if not settings.slack_enabled:
        return WorkerStatus.DISABLED, "AAP_SLACK_ENABLED is false"
    if not settings.slack_bot_token:
        return WorkerStatus.MISSING_CONFIG, "AAP_SLACK_BOT_TOKEN is not configured"
    if not settings.slack_app_token:
        return WorkerStatus.MISSING_CONFIG, "AAP_SLACK_APP_TOKEN is not configured"
    return None, ""


async def report_forever(*, worker_name: str, status: WorkerStatus, poll_seconds: int, message: str) -> None:
    while True:
        await record_health(
            worker_name=worker_name,
            status=status,
            poll_seconds=poll_seconds,
            last_error=message if status in {WorkerStatus.MISSING_CONFIG, WorkerStatus.FAILED} else "",
            last_result={"next_poll_seconds": poll_seconds},
        )
        if status == WorkerStatus.MISSING_CONFIG:
            LOGGER.warning("Slack Socket Mode worker missing config: %s", message)
        elif status == WorkerStatus.FAILED:
            LOGGER.error("Slack Socket Mode worker failed: %s", message)
        await asyncio.sleep(poll_seconds)


async def socket_health_loop(*, worker_name: str, poll_seconds: int) -> None:
    while True:
        await record_health(
            worker_name=worker_name,
            status=WorkerStatus.ONLINE,
            poll_seconds=poll_seconds,
            last_error="",
            last_result={"socket_mode": "listening"},
        )
        await asyncio.sleep(poll_seconds)


async def run_socket_mode() -> None:
    settings = get_settings()
    worker_name = worker_health.configured_worker_name(DEFAULT_WORKER_NAME)
    interval = max(10, settings.slack_outbox_poll_seconds)
    await record_health(worker_name=worker_name, status=WorkerStatus.STARTING, poll_seconds=interval)

    config_status, config_message = configuration_status()
    if config_status:
        await report_forever(worker_name=worker_name, status=config_status, poll_seconds=interval, message=config_message)
        return

    try:
        from slack_bolt.async_app import AsyncApp
        from slack_bolt.adapter.socket_mode.async_handler import AsyncSocketModeHandler
    except ImportError as exc:
        await report_forever(
            worker_name=worker_name,
            status=WorkerStatus.FAILED,
            poll_seconds=interval,
            message=f"Install Slack Socket Mode worker dependencies: {exc}",
        )
        return

    app = AsyncApp(token=settings.slack_bot_token, signing_secret=settings.slack_signing_secret or None)

    @app.command("/aap")
    async def handle_aap_command(ack, body, respond, client):
        await ack()
        text = str(body.get("text") or "").strip()
        parts = text.split(maxsplit=1)
        command = parts[0].lower() if parts else "help"
        argument = parts[1] if len(parts) > 1 else ""
        async with AsyncSessionLocal() as session:
            try:
                if command in {"help", ""}:
                    await respond(await slack.help_text())
                elif command == "options":
                    await respond(await slack.options_text(session))
                elif command == "tickets":
                    await respond(await slack.tickets_text(session))
                elif command == "status":
                    if not argument:
                        await respond("Usage: `/aap status INC0010022`")
                    else:
                        await respond(await slack.status_text(session, argument.strip()))
                elif command == "request":
                    if argument.lower() in {"excel", "file", "upload", "spreadsheet"}:
                        await client.views_open(
                            trigger_id=body["trigger_id"],
                            view=excel_request_modal(str(body.get("channel_id", ""))),
                        )
                    elif argument:
                        fields = slack.parse_key_value_text(f"request {argument}")
                        request = await slack.create_access_request(
                            session,
                            context=slack_context_from_body(body),
                            fields=fields,
                            settings=settings,
                        )
                        await respond(blocks=build_preview_blocks(request), text=slack.preview_text(request))
                    else:
                        options = await slack.supported_options(session)
                        await client.views_open(
                            trigger_id=body["trigger_id"],
                            view=request_modal(str(body.get("channel_id", "")), options),
                        )
                else:
                    await respond(f"Unknown `/aap` command `{command}`.\n\n{await slack.help_text()}")
            except Exception as exc:
                LOGGER.exception("Slack command failed")
                await respond(friendly_slack_error(exc))

    @app.event("app_mention")
    async def handle_app_mention(event, say):
        text = str(event.get("text") or "")
        command_text = text.split(">", 1)[-1].strip() if ">" in text else text.strip()
        async with AsyncSessionLocal() as session:
            try:
                if not command_text.lower().startswith("request"):
                    await say(await slack.help_text(), thread_ts=event.get("ts"))
                    return
                fields = slack.parse_key_value_text(command_text)
                request = await slack.create_access_request(
                    session,
                    context=slack.SlackContext(
                        workspace_id=str(event.get("team") or ""),
                        channel_id=str(event.get("channel") or ""),
                        user_id=str(event.get("user") or ""),
                        message_ts=str(event.get("ts") or ""),
                        thread_ts=str(event.get("thread_ts") or event.get("ts") or ""),
                    ),
                    fields=fields,
                    settings=settings,
                )
                await say(blocks=build_preview_blocks(request), text=slack.preview_text(request), thread_ts=event.get("ts"))
            except Exception as exc:
                LOGGER.exception("Slack mention failed")
                await say(f"I cannot safely parse that request: {exc}\nUse `/aap request` or `/aap options`.", thread_ts=event.get("ts"))

    @app.view("aap_request_modal")
    async def handle_request_modal(ack, body, client, view):
        await ack()
        channel_id = str(view.get("private_metadata") or settings.slack_live_feed_channel_id)
        async with AsyncSessionLocal() as session:
            try:
                request = await slack.create_access_request(
                    session,
                    context=slack_context_from_body(body, channel_id=channel_id),
                    fields=modal_values(view),
                    settings=settings,
                )
                await client.chat_postEphemeral(
                    channel=channel_id,
                    user=request.user_id,
                    text=slack.preview_text(request),
                    blocks=build_preview_blocks(request),
                )
            except Exception as exc:
                LOGGER.exception("Slack modal failed")
                user_id = str((body.get("user") or {}).get("id") or "")
                await client.chat_postEphemeral(channel=channel_id, user=user_id, text=f"Request failed: {exc}")

    @app.view("aap_excel_request_modal")
    async def handle_excel_request_modal(ack, body, client, view):
        await ack()
        channel_id = str(view.get("private_metadata") or settings.slack_live_feed_channel_id)
        user_id = str((body.get("user") or {}).get("id") or "")
        async with AsyncSessionLocal() as session:
            try:
                file_ids = modal_file_ids(view)
                if not file_ids:
                    raise ValueError("No request file was uploaded")
                file_info = await client.files_info(file=file_ids[0])
                file_obj = file_info.get("file") or {}
                file_name = str(file_obj.get("name") or file_obj.get("title") or "slack-request.xlsx")
                download_url = str(file_obj.get("url_private_download") or file_obj.get("url_private") or "")
                if not download_url:
                    raise ValueError("Slack did not provide a downloadable file URL")
                content = await slack.download_private_file(download_url, settings=settings)
                request = await slack.create_access_request_from_file(
                    session,
                    context=slack_context_from_body(body, channel_id=channel_id),
                    file_name=file_name,
                    content=content,
                    overrides=modal_values(view),
                    settings=settings,
                )
                await client.chat_postEphemeral(
                    channel=channel_id,
                    user=request.user_id or user_id,
                    text=slack.preview_text(request),
                    blocks=build_preview_blocks(request),
                )
            except Exception as exc:
                LOGGER.exception("Slack Excel modal failed")
                await client.chat_postEphemeral(channel=channel_id, user=user_id, text=friendly_slack_error(exc))

    @app.action("aap_confirm_request")
    async def handle_confirm(ack, body, respond):
        await ack()
        value = body.get("actions", [{}])[0].get("value", "")
        await respond(text=confirm_progress_text(str(value)), replace_original=True)
        async with AsyncSessionLocal() as session:
            try:
                request = await slack.confirm_access_request(session, str(value), settings=settings)
                await respond(text=confirm_result_text(request), replace_original=True)
            except Exception as exc:
                LOGGER.exception("Slack confirm failed")
                await respond(text=f"Could not create ServiceNow ticket: {exc}", replace_original=True)

    @app.action("aap_cancel_request")
    async def handle_cancel(ack, body, respond):
        await ack()
        value = body.get("actions", [{}])[0].get("value", "")
        async with AsyncSessionLocal() as session:
            try:
                request = await slack.cancel_access_request(session, str(value))
                await respond(text=f"Cancelled Slack access request `{request.id}`.", replace_original=True)
            except Exception as exc:
                LOGGER.exception("Slack cancel failed")
                await respond(text=f"Could not cancel request: {exc}", replace_original=False)

    handler = AsyncSocketModeHandler(app, settings.slack_app_token)
    heartbeat_task = asyncio.create_task(socket_health_loop(worker_name=worker_name, poll_seconds=interval))
    try:
        await record_health(
            worker_name=worker_name,
            status=WorkerStatus.ONLINE,
            poll_seconds=interval,
            last_error="",
            last_result={"socket_mode": "starting"},
            mark_started=True,
        )
        await handler.start_async()
    except Exception as exc:
        await record_health(
            worker_name=worker_name,
            status=WorkerStatus.FAILED,
            poll_seconds=interval,
            last_error=str(exc),
            mark_completed=True,
        )
        raise
    finally:
        heartbeat_task.cancel()
        with suppress(asyncio.CancelledError):
            await heartbeat_task


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Slack Socket Mode command worker.")
    parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(run_socket_mode())


if __name__ == "__main__":
    main()
