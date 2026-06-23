from __future__ import annotations

import argparse
import asyncio
import logging

from app.core.config import get_settings
from app.db.session import AsyncSessionLocal
from app.domain.enums import WorkerStatus
from app.services import servicenow
from app.services import worker_health
from app.services.exceptions import ConflictError


LOGGER = logging.getLogger("service_now_writeback_worker")
DEFAULT_WORKER_NAME = "servicenow-writeback-worker"
WORKER_TYPE = "servicenow_writeback"


async def run_once() -> dict:
    async with AsyncSessionLocal() as session:
        return await servicenow.run_writeback_queue(session)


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


def missing_config_message() -> str:
    try:
        servicenow.get_runtime_config()
    except ConflictError as exc:
        return str(exc)
    return ""


async def run_loop(*, once: bool = False, poll_seconds: int | None = None) -> None:
    settings = get_settings()
    interval = poll_seconds or settings.service_now_worker_poll_seconds
    worker_name = worker_health.configured_worker_name(DEFAULT_WORKER_NAME)
    await record_health(worker_name=worker_name, status=WorkerStatus.STARTING, poll_seconds=interval)
    while True:
        missing_config = missing_config_message()
        if missing_config:
            LOGGER.warning("ServiceNow writeback worker missing config: %s", missing_config)
            await record_health(
                worker_name=worker_name,
                status=WorkerStatus.MISSING_CONFIG,
                poll_seconds=interval,
                last_error=missing_config,
                last_result={"next_poll_seconds": interval},
            )
        else:
            try:
                await record_health(
                    worker_name=worker_name,
                    status=WorkerStatus.RUNNING,
                    poll_seconds=interval,
                    last_error="",
                    mark_started=True,
                )
                result = await run_once()
                status = worker_health.loop_result_status(result, work_keys=("writebacks",))
                await record_health(
                    worker_name=worker_name,
                    status=status,
                    poll_seconds=interval,
                    last_error="",
                    last_result=result,
                    mark_completed=True,
                )
                LOGGER.info("ServiceNow writeback complete writebacks=%s", result["writebacks"])
            except Exception as exc:
                await record_health(
                    worker_name=worker_name,
                    status=WorkerStatus.FAILED,
                    poll_seconds=interval,
                    last_error=str(exc),
                    mark_completed=True,
                )
                LOGGER.exception("ServiceNow writeback worker failed")

        if once:
            return
        await asyncio.sleep(interval)


def main() -> int:
    parser = argparse.ArgumentParser(description="Process completed bot jobs into ServiceNow writebacks.")
    parser.add_argument("--once", action="store_true", help="Run one writeback pass and exit.")
    parser.add_argument("--poll-seconds", type=int, default=None, help="Override AAP_SERVICE_NOW_WORKER_POLL_SECONDS.")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(run_loop(once=args.once, poll_seconds=args.poll_seconds))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
