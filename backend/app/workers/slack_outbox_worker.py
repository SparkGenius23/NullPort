from __future__ import annotations

import argparse
import asyncio
import logging

from app.core.config import get_settings
from app.db.session import AsyncSessionLocal
from app.domain.enums import WorkerStatus
from app.services import slack
from app.services import worker_health


LOGGER = logging.getLogger(__name__)
DEFAULT_WORKER_NAME = "slack-outbox-worker"
WORKER_TYPE = "slack_outbox"


async def run_once() -> int:
    async with AsyncSessionLocal() as session:
        return await slack.process_outbox_once(session)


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
    if not settings.slack_live_feed_channel_id:
        return WorkerStatus.MISSING_CONFIG, "AAP_SLACK_LIVE_FEED_CHANNEL_ID is not configured"
    return None, ""


async def run_forever(*, once: bool = False) -> None:
    settings = get_settings()
    worker_name = worker_health.configured_worker_name(DEFAULT_WORKER_NAME)
    interval = settings.slack_outbox_poll_seconds
    await record_health(worker_name=worker_name, status=WorkerStatus.STARTING, poll_seconds=interval)
    while True:
        config_status, config_message = configuration_status()
        if config_status:
            await record_health(
                worker_name=worker_name,
                status=config_status,
                poll_seconds=interval,
                last_error=config_message if config_status == WorkerStatus.MISSING_CONFIG else "",
                last_result={"next_poll_seconds": interval},
            )
            if config_status == WorkerStatus.MISSING_CONFIG:
                LOGGER.warning("Slack outbox worker missing config: %s", config_message)
        else:
            try:
                await record_health(
                    worker_name=worker_name,
                    status=WorkerStatus.RUNNING,
                    poll_seconds=interval,
                    last_error="",
                    mark_started=True,
                )
                sent = await run_once()
                await record_health(
                    worker_name=worker_name,
                    status=WorkerStatus.ONLINE if sent else WorkerStatus.IDLE,
                    poll_seconds=interval,
                    last_error="",
                    last_result={"sent": sent},
                    mark_completed=True,
                )
                if sent:
                    LOGGER.info("Slack outbox sent=%s", sent)
            except Exception as exc:
                await record_health(
                    worker_name=worker_name,
                    status=WorkerStatus.FAILED,
                    poll_seconds=interval,
                    last_error=str(exc),
                    mark_completed=True,
                )
                LOGGER.exception("Slack outbox worker failed")
        if once:
            return
        await asyncio.sleep(interval)


def main() -> None:
    parser = argparse.ArgumentParser(description="Deliver queued Slack notifications.")
    parser.add_argument("--once", action="store_true", help="process one batch and exit")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(run_forever(once=args.once))


if __name__ == "__main__":
    main()
