from __future__ import annotations

import argparse
import asyncio
import logging

from app.core.config import get_settings
from app.db.session import AsyncSessionLocal
from app.services import slack


LOGGER = logging.getLogger(__name__)


async def run_once() -> int:
    async with AsyncSessionLocal() as session:
        return await slack.process_outbox_once(session)


async def run_forever() -> None:
    settings = get_settings()
    while True:
        try:
            sent = await run_once()
            if sent:
                LOGGER.info("Slack outbox sent=%s", sent)
        except Exception:
            LOGGER.exception("Slack outbox worker failed")
        await asyncio.sleep(settings.slack_outbox_poll_seconds)


def main() -> None:
    parser = argparse.ArgumentParser(description="Deliver queued Slack notifications.")
    parser.add_argument("--once", action="store_true", help="process one batch and exit")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    if args.once:
        sent = asyncio.run(run_once())
        print(f"Slack outbox sent={sent}")
    else:
        asyncio.run(run_forever())


if __name__ == "__main__":
    main()
