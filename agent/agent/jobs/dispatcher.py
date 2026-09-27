from __future__ import annotations

import asyncio
import os
import socket

from agent.jobs.queue import RedisJobQueue
from agent.jobs.store import PostgresJobStore
from agent.logger.logger import get_logger

logger = get_logger(__name__)


async def run() -> None:
    database_url = os.environ["DATABASE_URL"]
    from agent.platform_bootstrap import apply_platform_schema
    await asyncio.to_thread(apply_platform_schema, database_url)
    store = PostgresJobStore(database_url)
    queue = RedisJobQueue(os.environ["REDIS_URL"])
    dispatcher_id = os.getenv("PLATFORM_DISPATCHER_ID", socket.gethostname())
    while True:
        rows = await asyncio.to_thread(store.claim_outbox, dispatcher_id)
        if not rows:
            await asyncio.sleep(1)
            continue
        for row in rows:
            try:
                await queue.enqueue(row["job_id"], row["id"])
                await asyncio.to_thread(store.mark_published, row["id"])
            except Exception:
                await asyncio.to_thread(store.release_outbox, row["id"])
                logger.exception("platform job dispatch failed outbox_id=%s", row["id"])


if __name__ == "__main__":
    asyncio.run(run())
