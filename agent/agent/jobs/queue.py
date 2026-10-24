from __future__ import annotations

import redis.asyncio as redis


class RedisJobQueue:
    def __init__(self, url: str, stream: str = "bank-agent:platform-jobs", group: str = "platform-workers"):
        self.redis = redis.from_url(url, decode_responses=True)
        self.stream = stream
        self.group = group

    async def ensure_group(self) -> None:
        try:
            await self.redis.xgroup_create(self.stream, self.group, id="0", mkstream=True)
        except Exception as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    async def enqueue(self, job_id: str, outbox_id: int = 0) -> str:
        message_id = await self.redis.xadd(self.stream, {"job_id": job_id, "outbox_id": outbox_id})
        await self.redis.hincrby(f"{self.stream}:metrics", "enqueued", 1)
        return message_id

    async def read(self, consumer: str, count: int = 1, block_ms: int = 5000):
        await self.ensure_group()
        claimed=await self.redis.xautoclaim(self.stream,self.group,consumer,min_idle_time=300000,start_id='0-0',count=count)
        if claimed[1]:return [(self.stream,claimed[1])]
        return await self.redis.xreadgroup(self.group, consumer, {self.stream: ">"}, count=count, block=block_ms)

    async def ack(self, message_id: str) -> None:
        await self.redis.xack(self.stream, self.group, message_id)
        await self.redis.xdel(self.stream, message_id)
        await self.redis.hincrby(f"{self.stream}:metrics", "acknowledged", 1)

    async def heartbeat(self, worker_id: str, ttl_seconds: int = 30) -> None:
        await self.redis.set(f"{self.stream}:worker:{worker_id}", "1", ex=ttl_seconds)
        await self.redis.sadd(f"{self.stream}:workers", worker_id)

    async def runtime_metrics(self) -> dict:
        info = await self.redis.xinfo_stream(self.stream)
        groups = await self.redis.xinfo_groups(self.stream)
        counters = await self.redis.hgetall(f"{self.stream}:metrics")
        worker_ids = await self.redis.smembers(f"{self.stream}:workers")
        active = [worker_id for worker_id in worker_ids if await self.redis.exists(f"{self.stream}:worker:{worker_id}")]
        return {
            "backend": "redis_stream",
            "stream_length": int(info.get("length", 0)),
            "groups": [{"name": row.get("name"), "pending": int(row.get("pending", 0)), "lag": int(row.get("lag") or 0)} for row in groups],
            "counters": {key: int(value) for key, value in counters.items()},
            "active_workers": sorted(active),
            "active_worker_count": len(active),
        }
