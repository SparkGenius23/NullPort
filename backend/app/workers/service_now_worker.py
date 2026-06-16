from __future__ import annotations

import argparse
import asyncio
import logging

from app.core.config import get_settings
from app.db.session import AsyncSessionLocal
from app.services import servicenow


LOGGER = logging.getLogger("service_now_worker")


async def run_once() -> dict:
    async with AsyncSessionLocal() as session:
        return await servicenow.sync_tickets(session)


async def run_loop(*, once: bool = False, poll_seconds: int | None = None) -> None:
    settings = get_settings()
    interval = poll_seconds or settings.service_now_worker_poll_seconds
    while True:
        try:
            result = await run_once()
            LOGGER.info(
                "ServiceNow poll complete fetched=%s parsed=%s queued=%s writebacks=%s",
                result["fetched"],
                result["parsed"],
                result["queued"],
                result["writebacks"],
            )
        except Exception:
            LOGGER.exception("ServiceNow worker poll failed")

        if once:
            return
        await asyncio.sleep(interval)


def main() -> int:
    parser = argparse.ArgumentParser(description="Poll ServiceNow and process the demo intake queue.")
    parser.add_argument("--once", action="store_true", help="Run one poll/process/writeback cycle and exit.")
    parser.add_argument("--poll-seconds", type=int, default=None, help="Override AAP_SERVICE_NOW_WORKER_POLL_SECONDS.")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(run_loop(once=args.once, poll_seconds=args.poll_seconds))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
