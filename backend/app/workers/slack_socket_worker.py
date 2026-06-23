from __future__ import annotations

import argparse
import asyncio
import logging
from typing import Any

from app.core.config import get_settings
from app.db.session import AsyncSessionLocal
from app.services import slack


LOGGER = logging.getLogger(__name__)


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


def request_modal(trigger_channel_id: str) -> dict[str, Any]:
    return {
        "type": "modal",
        "callback_id": "aap_request_modal",
        "private_metadata": trigger_channel_id,
        "title": {"type": "plain_text", "text": "Access request"},
        "submit": {"type": "plain_text", "text": "Preview"},
        "close": {"type": "plain_text", "text": "Cancel"},
        "blocks": [
            input_block("app", "Application key", "payroll_management"),
            input_block("employee", "Target user", "E1007"),
            input_block("action", "Action", "grant"),
            input_block("role", "Entitlement / role / group", "Payroll Viewer"),
            input_block("reason", "Business reason", "Demo access request"),
            input_block("target_bot", "Target bot (optional)", "payroll-bot-01", optional=True),
        ],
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
        fields[block_id] = str(action.get("value") or "").strip()
    return {key: value for key, value in fields.items() if value}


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


async def run_socket_mode() -> None:
    try:
        from slack_bolt.async_app import AsyncApp
        from slack_bolt.adapter.socket_mode.async_handler import AsyncSocketModeHandler
    except ImportError as exc:
        raise SystemExit(f"Install Slack Socket Mode worker dependencies: {exc}") from exc

    settings = get_settings()
    if not settings.slack_bot_token or not settings.slack_app_token:
        raise SystemExit("AAP_SLACK_BOT_TOKEN and AAP_SLACK_APP_TOKEN are required")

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
                    if argument:
                        fields = slack.parse_key_value_text(f"request {argument}")
                        request = await slack.create_access_request(
                            session,
                            context=slack_context_from_body(body),
                            fields=fields,
                            settings=settings,
                        )
                        await respond(blocks=build_preview_blocks(request), text=slack.preview_text(request))
                    else:
                        await client.views_open(trigger_id=body["trigger_id"], view=request_modal(str(body.get("channel_id", ""))))
                else:
                    await respond(f"Unknown `/aap` command `{command}`.\n\n{await slack.help_text()}")
            except Exception as exc:
                LOGGER.exception("Slack command failed")
                await respond(f"Request failed: {exc}")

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

    @app.action("aap_confirm_request")
    async def handle_confirm(ack, body, respond):
        await ack()
        value = body.get("actions", [{}])[0].get("value", "")
        async with AsyncSessionLocal() as session:
            try:
                request = await slack.confirm_access_request(session, str(value), settings=settings)
                text = (
                    f"Created ServiceNow ticket `{request.servicenow_number or request.servicenow_sys_id}` "
                    f"for Slack access request `{request.id}`. Status: `{request.status}`."
                )
                await respond(text=text, replace_original=True)
            except Exception as exc:
                LOGGER.exception("Slack confirm failed")
                await respond(text=f"Could not create ServiceNow ticket: {exc}", replace_original=False)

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
    await handler.start_async()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Slack Socket Mode command worker.")
    parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(run_socket_mode())


if __name__ == "__main__":
    main()
