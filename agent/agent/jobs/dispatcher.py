from __future__ import annotations

import asyncio
import os
import socket
import time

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
    last_expiry = 0.0
    while True:
        await asyncio.to_thread(store.recover_stale_jobs)
        if os.getenv('KNOWLEDGE_V2_ENABLED', '').lower() == 'true' and time.monotonic() - last_expiry >= 30:
            from agent.knowledge.catalog import Catalog
            try:
                await asyncio.to_thread(Catalog(database_url).expire_attachments)
                from storage.object_store import get_object_store
                catalog=Catalog(database_url,get_object_store())
                await asyncio.to_thread(catalog.cleanup_orphan_objects)
                await asyncio.to_thread(catalog.cleanup_unpublished_indexes)
                from agent.knowledge.m3_store import reconcile
                await asyncio.to_thread(reconcile,catalog)
                if os.getenv('KNOWLEDGE_WIKI_BUILD_ENABLED','false')=='true':
                    from agent.knowledge.wiki_service import reconcile as reconcile_wiki
                    await asyncio.to_thread(reconcile_wiki,catalog)
            except Exception:
                logger.exception('knowledge maintenance deferred; outbox dispatch continues')
            last_expiry = time.monotonic()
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
