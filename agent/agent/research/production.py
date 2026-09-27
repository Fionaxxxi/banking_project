from __future__ import annotations
import asyncio, json
from datetime import datetime, timezone
from .persistence import ResearchRepository
from .schemas import ResearchJob, ResearchEvent, ResearchStatus


class ResearchVersionConflict(ValueError):
    """Raised when another request or worker persisted a newer job version."""


class PostgresResearchStore(ResearchRepository):
    """Durable multi-process store with optimistic locking and checkpoints."""
    def __init__(self, dsn: str):
        try:
            import psycopg
        except ImportError as exc:
            raise RuntimeError("Install psycopg[binary] for PostgreSQL production mode") from exc
        self.psycopg = psycopg
        self.dsn = dsn
        try:
            self._ensure_schema()
        except Exception as exc:
            raise RuntimeError(f"psycopg could not initialize the research database: {exc}") from exc

    def _connect(self):
        return self.psycopg.connect(self.dsn)

    def _ensure_schema(self):
        statements = (
            "create table if not exists research_jobs (id text primary key, tenant_id text not null default 'default', status text not null default 'queued', version integer not null default 0, payload jsonb not null, created_at timestamptz not null default now(), updated_at timestamptz not null default now())",
            "alter table research_jobs add column if not exists tenant_id text not null default 'default'",
            "alter table research_jobs add column if not exists status text not null default 'queued'",
            "alter table research_jobs add column if not exists created_at timestamptz not null default now()",
            "alter table research_jobs add column if not exists updated_at timestamptz not null default now()",
            "create table if not exists research_events (id bigserial primary key, research_id text not null references research_jobs(id) on delete cascade, payload jsonb not null, created_at timestamptz not null default now())",
            "alter table research_events add column if not exists source_key text",
            "create table if not exists research_checkpoints (id text primary key, research_id text not null references research_jobs(id) on delete cascade, version integer not null, payload jsonb not null, created_at timestamptz not null default now())",
            "create table if not exists research_outbox (id bigserial primary key, research_id text not null, tenant_id text not null default 'default', priority integer not null default 5, event_type text not null, payload jsonb not null, attempts integer not null default 0, claimed_by text, claimed_at timestamptz, published_at timestamptz, created_at timestamptz not null default now())",
            "alter table research_outbox add column if not exists tenant_id text not null default 'default'",
            "alter table research_outbox add column if not exists priority integer not null default 5",
            "alter table research_outbox add column if not exists attempts integer not null default 0",
            "alter table research_outbox add column if not exists claimed_by text",
            "alter table research_outbox add column if not exists claimed_at timestamptz",
            "create index if not exists idx_research_jobs_tenant_status on research_jobs(tenant_id,status)",
            "create index if not exists idx_research_events_research_id_id on research_events(research_id,id)",
            "create unique index if not exists idx_research_events_source_key on research_events(source_key) where source_key is not null",
            "create index if not exists idx_research_checkpoints_research_id on research_checkpoints(research_id,created_at desc)",
            "create index if not exists idx_research_outbox_unpublished on research_outbox(id) where published_at is null",
        )
        with self._connect() as conn:
            with conn.cursor() as cur:
                for statement in statements:
                    cur.execute(statement)

    @staticmethod
    def _payload(model) -> str:
        return json.dumps(json.loads(model.model_dump_json()), ensure_ascii=False)

    def save(self, job: ResearchJob, *, outbox_event: str | None = None) -> ResearchJob:
        expected = job.version
        next_version = expected + 1
        job.updated_at = datetime.now(timezone.utc)
        job.version = next_version
        payload = self._payload(job)
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    if expected == 0:
                        cur.execute(
                            "insert into research_jobs(id,tenant_id,status,version,payload,created_at,updated_at) values(%s,%s,%s,%s,%s,%s,%s) on conflict do nothing",
                            (job.research_id, job.request.tenant_id, job.status.value, next_version, payload, job.created_at, job.updated_at),
                        )
                    else:
                        cur.execute(
                            "update research_jobs set tenant_id=%s,status=%s,version=%s,payload=%s,updated_at=%s where id=%s and version=%s",
                            (job.request.tenant_id, job.status.value, next_version, payload, job.updated_at, job.research_id, expected),
                        )
                    if cur.rowcount != 1:
                        raise ResearchVersionConflict(f"research_version_conflict:{job.research_id}:expected={expected}")
                    if outbox_event:
                        cur.execute(
                            "insert into research_outbox(research_id,tenant_id,priority,event_type,payload) values(%s,%s,%s,%s,%s)",
                            (job.research_id, job.request.tenant_id, job.request.priority, outbox_event, payload),
                        )
        except Exception:
            job.version = expected
            raise
        return job

    def get(self, research_id: str) -> ResearchJob | None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("select payload from research_jobs where id=%s", (research_id,))
            row = cur.fetchone()
        return ResearchJob.model_validate(row[0]) if row else None

    def emit(self, event: ResearchEvent) -> None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("insert into research_events(research_id,payload) values(%s,%s)", (event.research_id, self._payload(event)))

    def list_events(self, research_id: str) -> list[ResearchEvent]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("select payload from research_events where research_id=%s order by id", (research_id,))
            rows = cur.fetchall()
        return [ResearchEvent.model_validate(row[0]) for row in rows]

    def checkpoint(self, job: ResearchJob) -> str:
        checkpoint_id = f"{job.research_id}:v{job.version}"
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "insert into research_checkpoints(id,research_id,version,payload) values(%s,%s,%s,%s) on conflict(id) do update set version=excluded.version,payload=excluded.payload,created_at=now()",
                (checkpoint_id, job.research_id, job.version, self._payload(job)),
            )
        return checkpoint_id

    def restore(self, checkpoint_id: str) -> ResearchJob | None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("select payload from research_checkpoints where id=%s", (checkpoint_id,))
            row = cur.fetchone()
        return ResearchJob.model_validate(row[0]) if row else None

    def list_recoverable(self) -> list[ResearchJob]:
        statuses = (ResearchStatus.READY.value, ResearchStatus.RESEARCHING.value)
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("select payload from research_jobs where status = any(%s) order by updated_at", (list(statuses),))
            rows = cur.fetchall()
        return [ResearchJob.model_validate(row[0]) for row in rows]

    def list_jobs(self) -> list[ResearchJob]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("select payload from research_jobs order by created_at desc")
            rows = cur.fetchall()
        return [ResearchJob.model_validate(row[0]) for row in rows]

    def claim_outbox(self, dispatcher_id: str, limit: int = 100, lease_seconds: int = 60, research_id: str | None = None, max_per_tenant: int = 5) -> list[dict]:
        """Atomically claim unpublished records, reclaiming abandoned claims."""
        with self._connect() as conn, conn.cursor() as cur:
            query = (
                "with ranked as (select id,priority,created_at,row_number() over(partition by tenant_id order by priority desc,created_at,id) tenant_rank "
                "from research_outbox where published_at is null "
                "and (claimed_at is null or claimed_at < now() - (%s * interval '1 second')) "
            )
            params: list = [lease_seconds]
            if research_id is not None:
                query += "and research_id=%s "
                params.append(research_id)
            query += (
                "), candidates as (select o.id from research_outbox o join ranked r on r.id=o.id where r.tenant_rank <= %s "
                "order by r.tenant_rank,r.priority desc,r.created_at for update of o skip locked limit %s) "
                "update research_outbox o set claimed_by=%s,claimed_at=now(),attempts=o.attempts+1 "
                "from candidates c where o.id=c.id returning o.id,o.research_id,o.event_type,o.payload,o.attempts"
            )
            params.extend((max_per_tenant, limit, dispatcher_id))
            cur.execute(query, params)
            rows = cur.fetchall()
        return [
            {"id": row[0], "research_id": row[1], "event_type": row[2], "payload": row[3], "attempts": row[4]}
            for row in rows
        ]

    def mark_outbox_published(self, record_id: int) -> None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("update research_outbox set published_at=now() where id=%s and published_at is null", (record_id,))

    def release_outbox(self, record_id: int) -> None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("update research_outbox set claimed_by=null,claimed_at=null where id=%s and published_at is null", (record_id,))

    def runtime_metrics(self) -> dict:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("select status,count(*) from research_jobs group by status")
            statuses = {row[0]: row[1] for row in cur.fetchall()}
            cur.execute("select count(*),coalesce(extract(epoch from now()-min(created_at)),0) from research_outbox where published_at is null")
            pending, oldest_seconds = cur.fetchone()
            cur.execute("select tenant_id,count(*) from research_outbox where published_at is null group by tenant_id order by tenant_id")
            tenants = {row[0]: row[1] for row in cur.fetchall()}
        return {"jobs_by_status": statuses, "outbox_pending": pending, "outbox_oldest_seconds": round(float(oldest_seconds), 3), "pending_by_tenant": tenants}


class RedisResearchQueue:
    """Redis queue with lease semantics. Requires redis-py in production."""
    def __init__(self, url: str, *, queue_name: str = "research:jobs", lease_seconds: int = 60):
        try:
            import redis.asyncio as redis
        except ImportError as exc: raise RuntimeError("Install redis for Redis production mode") from exc
        self.redis = redis.from_url(url, decode_responses=True); self.queue_name = queue_name; self.lease_seconds = lease_seconds
    async def enqueue(self, research_id: str): await self.redis.rpush(self.queue_name, research_id)
    async def acquire(self, worker_id: str) -> str | None:
        item = await self.redis.blpop(self.queue_name, timeout=1)
        if not item: return None
        research_id = item[1]; await self.redis.set(f"{self.queue_name}:lease:{research_id}", worker_id, ex=self.lease_seconds, nx=True); return research_id
    async def heartbeat(self, research_id: str, worker_id: str) -> bool:
        key = f"{self.queue_name}:lease:{research_id}"; owner = await self.redis.get(key)
        if owner != worker_id: return False
        await self.redis.expire(key, self.lease_seconds); return True
    async def release(self, research_id: str, worker_id: str):
        key = f"{self.queue_name}:lease:{research_id}"; owner = await self.redis.get(key)
        if owner == worker_id: await self.redis.delete(key)
    async def cancel(self, research_id: str): await self.redis.set(f"{self.queue_name}:cancel:{research_id}", "1", ex=3600)
    async def is_cancelled(self, research_id: str) -> bool: return bool(await self.redis.exists(f"{self.queue_name}:cancel:{research_id}"))


class RedisResearchStreamQueue:
    """Consumer-group queue with ACK, retry counters and a dead-letter stream."""
    def __init__(self, url: str, *, stream: str = "research:jobs", group: str = "research-workers", max_retries: int = 3, visibility_timeout_ms: int = 180000):
        try:
            import redis.asyncio as redis
        except ImportError as exc:
            raise RuntimeError("Install redis for Redis production mode") from exc
        self.redis = redis.from_url(url, decode_responses=True)
        self.stream = stream
        self.group = group
        self.dead_letter_stream = f"{stream}:dead"
        self.max_retries = max_retries
        self.visibility_timeout_ms = visibility_timeout_ms
        self.metrics_key = f"{stream}:metrics"
        self.workers_key = f"{stream}:workers"

    async def ensure_group(self) -> None:
        try:
            await self.redis.xgroup_create(self.stream, self.group, id="0", mkstream=True)
        except Exception as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    async def enqueue(self, research_id: str, *, outbox_id: int = 0, attempt: int = 0) -> str:
        message_id = await self.redis.xadd(self.stream, {"research_id": research_id, "outbox_id": outbox_id, "attempt": attempt})
        await self.redis.hincrby(self.metrics_key, "enqueued", 1)
        return message_id

    async def acquire(self, consumer_id: str, *, block_ms: int = 2000) -> tuple[str, dict] | None:
        reclaimed = await self.redis.xautoclaim(
            self.stream, self.group, consumer_id, self.visibility_timeout_ms, "0-0", count=1
        )
        if len(reclaimed) > 1 and reclaimed[1]:
            return reclaimed[1][0]
        rows = await self.redis.xreadgroup(self.group, consumer_id, {self.stream: ">"}, count=1, block=block_ms)
        if not rows:
            return None
        _, messages = rows[0]
        return messages[0]

    async def ack(self, message_id: str) -> None:
        await self.redis.xack(self.stream, self.group, message_id)
        await self.redis.xdel(self.stream, message_id)
        await self.redis.hincrby(self.metrics_key, "acked", 1)

    async def retry_or_dead_letter(self, message_id: str, fields: dict, error: str) -> bool:
        attempt = int(fields.get("attempt", 0)) + 1
        if attempt > self.max_retries:
            await self.redis.xadd(self.dead_letter_stream, {**fields, "attempt": attempt, "error": error[:1000]})
            await self.redis.hincrby(self.metrics_key, "dead_lettered", 1)
        else:
            await self.enqueue(fields["research_id"], outbox_id=int(fields.get("outbox_id", 0)), attempt=attempt)
            await self.redis.hincrby(self.metrics_key, "retried", 1)
        await self.ack(message_id)
        return attempt <= self.max_retries

    async def heartbeat_worker(self, worker_id: str) -> None:
        now = datetime.now(timezone.utc).timestamp()
        await self.redis.zadd(self.workers_key, {worker_id: now})
        await self.redis.zremrangebyscore(self.workers_key, 0, now - 90)

    async def runtime_metrics(self) -> dict:
        info = await self.redis.xinfo_stream(self.stream)
        counters = await self.redis.hgetall(self.metrics_key)
        now = datetime.now(timezone.utc).timestamp()
        active_workers = await self.redis.zcount(self.workers_key, now - 90, "+inf")
        dead_letters = await self.redis.xlen(self.dead_letter_stream)
        queue_depth = int(info.get("length", 0))
        target_workers = min(10, max(1, (queue_depth + 4) // 5))
        return {"queue_depth": queue_depth, "active_workers": active_workers, "dead_letters": dead_letters,
                "counters": {key: int(value) for key, value in counters.items()}, "recommended_workers": target_workers}


class RedisResearchLease:
    """Atomic per-job lease preventing duplicate execution across Agent replicas."""
    def __init__(self, url: str, *, prefix: str = "research:execution", lease_seconds: int = 120):
        import redis.asyncio as redis
        self.redis = redis.from_url(url, decode_responses=True)
        self.prefix = prefix; self.lease_seconds = lease_seconds
    def _key(self, research_id: str) -> str: return f"{self.prefix}:{research_id}"
    async def acquire(self, research_id: str, worker_id: str) -> bool:
        return bool(await self.redis.set(self._key(research_id), worker_id, ex=self.lease_seconds, nx=True))
    async def heartbeat(self, research_id: str, worker_id: str) -> bool:
        script = "if redis.call('GET',KEYS[1])==ARGV[1] then return redis.call('EXPIRE',KEYS[1],ARGV[2]) else return 0 end"
        return bool(await self.redis.eval(script, 1, self._key(research_id), worker_id, self.lease_seconds))
    async def release(self, research_id: str, worker_id: str) -> bool:
        script = "if redis.call('GET',KEYS[1])==ARGV[1] then return redis.call('DEL',KEYS[1]) else return 0 end"
        return bool(await self.redis.eval(script, 1, self._key(research_id), worker_id))
