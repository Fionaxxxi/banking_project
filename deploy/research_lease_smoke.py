from __future__ import annotations

import asyncio
import os
from uuid import uuid4

from agent.research.production import RedisResearchLease


async def main() -> None:
    lease = RedisResearchLease(os.environ["REDIS_URL"], lease_seconds=30)
    research_id = f"lease-smoke-{uuid4().hex[:8]}"
    first = await lease.acquire(research_id, "owner-1")
    second = await lease.acquire(research_id, "owner-2")
    released = await lease.release(research_id, "owner-1")
    print(f"owner1={first} owner2={second} released={released}")
    if not first or second or not released:
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
