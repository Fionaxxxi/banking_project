from __future__ import annotations

import asyncio
import logging
import os
import signal
from uuid import uuid4

from .application import get_research_application
from .production import PostgresResearchStore, RedisResearchStreamQueue

logger = logging.getLogger(__name__)


class ResearchDispatcher:
    def __init__(self, store: PostgresResearchStore, queue: RedisResearchStreamQueue, *, dispatcher_id: str | None = None, research_id_filter: str | None = None):
        self.store = store
        self.queue = queue
        self.dispatcher_id = dispatcher_id or f"dispatcher-{uuid4().hex[:10]}"
        self.research_id_filter = research_id_filter
        self.max_per_tenant = int(os.getenv("RESEARCH_TENANT_DISPATCH_QUOTA", "5"))

    async def dispatch_once(self) -> int:
        rows = await asyncio.to_thread(self.store.claim_outbox, self.dispatcher_id, 100, 60, self.research_id_filter, self.max_per_tenant)
        delivered = 0
        for row in rows:
            try:
                if row["event_type"] == "research_job_ready":
                    await self.queue.enqueue(row["research_id"], outbox_id=row["id"])
                    delivered += 1
                await asyncio.to_thread(self.store.mark_outbox_published, row["id"])
            except Exception:
                await asyncio.to_thread(self.store.release_outbox, row["id"])
                logger.exception("Failed to dispatch research outbox id=%s", row["id"])
        return delivered

    async def run(self, stop: asyncio.Event) -> None:
        await self.queue.ensure_group()
        while not stop.is_set():
            delivered = await self.dispatch_once()
            try:
                await asyncio.wait_for(stop.wait(), timeout=0.1 if delivered else 1.0)
            except asyncio.TimeoutError:
                pass


async def main() -> None:
    app = get_research_application()
    if not isinstance(app.store, PostgresResearchStore):
        raise RuntimeError("Research dispatcher requires PostgresResearchStore")
    redis_url = os.environ.get("REDIS_URL", "")
    if not redis_url:
        raise RuntimeError("REDIS_URL is required")
    dispatcher = ResearchDispatcher(app.store, RedisResearchStreamQueue(redis_url))
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    await dispatcher.run(stop)


if __name__ == "__main__":
    asyncio.run(main())
