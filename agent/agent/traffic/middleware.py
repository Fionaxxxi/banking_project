"""Distributed request-rate and concurrency governance for costly Agent APIs."""
from __future__ import annotations
import asyncio
import hashlib
import json
import logging
import time
from dataclasses import dataclass
from agent.authz.context import current_access_context
from agent.config.settings import settings

logger = logging.getLogger(__name__)
_COSTLY_PATHS = {"/api/chat", "/api/chat/stream", "/api/research/jobs"}


def _is_costly_path(path: str) -> bool:
    if path in _COSTLY_PATHS:
        return True
    if not path.startswith("/api/research/jobs/"):
        return False
    normalized = path.rstrip("/")
    return normalized.rsplit("/", 1)[-1] in {"run", "approve"} or normalized.endswith("/approval/decisions")


_ACQUIRE_SCRIPT = """
local user_count = tonumber(redis.call('GET', KEYS[1]) or '0')
local tenant_count = tonumber(redis.call('GET', KEYS[2]) or '0')
local concurrent = tonumber(redis.call('GET', KEYS[3]) or '0')
if user_count >= tonumber(ARGV[1]) then return {0, 1, user_count, tenant_count, concurrent} end
if tenant_count >= tonumber(ARGV[2]) then return {0, 2, user_count, tenant_count, concurrent} end
if concurrent >= tonumber(ARGV[3]) then return {0, 3, user_count, tenant_count, concurrent} end
user_count = redis.call('INCR', KEYS[1])
tenant_count = redis.call('INCR', KEYS[2])
concurrent = redis.call('INCR', KEYS[3])
if user_count == 1 then redis.call('EXPIRE', KEYS[1], tonumber(ARGV[4])) end
if tenant_count == 1 then redis.call('EXPIRE', KEYS[2], tonumber(ARGV[4])) end
redis.call('EXPIRE', KEYS[3], tonumber(ARGV[5]))
return {1, 0, user_count, tenant_count, concurrent}
"""
_RELEASE_SCRIPT = """
local value = tonumber(redis.call('GET', KEYS[1]) or '0')
if value <= 1 then redis.call('DEL', KEYS[1]); return 0 end
return redis.call('DECR', KEYS[1])
"""

@dataclass(frozen=True)
class TrafficLease:
    allowed: bool
    reason: str = ""
    retry_after: int = 1
    user_remaining: int = 0
    tenant_remaining: int = 0
    backend: str = "redis"
    concurrency_key: str = ""

class LocalTrafficGovernor:
    """Process-local safety fallback used only when Redis is unavailable."""
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._minute = -1
        self._users: dict[tuple[str, str], int] = {}
        self._tenants: dict[str, int] = {}
        self._concurrent: dict[tuple[str, str], int] = {}

    async def acquire(self, tenant_id: str, user_id: str) -> TrafficLease:
        async with self._lock:
            minute = int(time.time() // 60)
            if minute != self._minute:
                self._minute = minute
                self._users.clear()
                self._tenants.clear()
            identity = (tenant_id, user_id)
            user_count = self._users.get(identity, 0)
            tenant_count = self._tenants.get(tenant_id, 0)
            concurrent = self._concurrent.get(identity, 0)
            if user_count >= settings.USER_REQUESTS_PER_MINUTE:
                return TrafficLease(False, "user_rate_limit", 1, backend="local")
            if tenant_count >= settings.TENANT_REQUESTS_PER_MINUTE:
                return TrafficLease(False, "tenant_rate_limit", 1, backend="local")
            if concurrent >= settings.USER_MAX_CONCURRENT_REQUESTS:
                return TrafficLease(False, "user_concurrency_limit", 1, backend="local")
            self._users[identity] = user_count + 1
            self._tenants[tenant_id] = tenant_count + 1
            self._concurrent[identity] = concurrent + 1
            return TrafficLease(True, user_remaining=max(0, settings.USER_REQUESTS_PER_MINUTE-user_count-1), tenant_remaining=max(0, settings.TENANT_REQUESTS_PER_MINUTE-tenant_count-1), backend="local", concurrency_key=f"{tenant_id}\0{user_id}")

    async def release(self, lease: TrafficLease) -> None:
        if not lease.concurrency_key:
            return
        tenant_id, user_id = lease.concurrency_key.split("\0", 1)
        identity = (tenant_id, user_id)
        async with self._lock:
            current = self._concurrent.get(identity, 0)
            if current <= 1:
                self._concurrent.pop(identity, None)
            else:
                self._concurrent[identity] = current - 1

class RedisTrafficGovernor:
    """Use Redis Lua scripts so limits remain atomic across Agent replicas."""
    def __init__(self, redis_url: str | None = None) -> None:
        self.redis_url = redis_url if redis_url is not None else settings.REDIS_URL
        self._client = None
        self._fallback = LocalTrafficGovernor()

    def _redis(self):
        if self._client is None:
            if not self.redis_url:
                raise RuntimeError("REDIS_URL is not configured")
            from redis.asyncio import Redis
            self._client = Redis.from_url(self.redis_url, decode_responses=False)
        return self._client

    async def acquire(self, tenant_id: str, user_id: str) -> TrafficLease:
        bucket = int(time.time() // 60)
        prefix = settings.TRAFFIC_REDIS_PREFIX
        tenant_key = hashlib.sha256(tenant_id.encode("utf-8")).hexdigest()[:24]
        user_key = hashlib.sha256(f"{tenant_id}\0{user_id}".encode("utf-8")).hexdigest()[:24]
        keys = (f"{prefix}:rpm:user:{user_key}:{bucket}", f"{prefix}:rpm:tenant:{tenant_key}:{bucket}", f"{prefix}:concurrent:user:{user_key}")
        try:
            result = await self._redis().eval(_ACQUIRE_SCRIPT, 3, *keys, settings.USER_REQUESTS_PER_MINUTE, settings.TENANT_REQUESTS_PER_MINUTE, settings.USER_MAX_CONCURRENT_REQUESTS, 90, settings.REQUEST_LEASE_TTL_SECONDS)
        except Exception as exc:
            if not settings.TRAFFIC_LOCAL_FALLBACK:
                logger.error("Traffic governor Redis failure: %s", exc)
                return TrafficLease(False, "governor_unavailable", 5, backend="unavailable")
            logger.warning("Traffic governor using local fallback: %s", exc)
            return await self._fallback.acquire(tenant_id, user_id)
        allowed, reason_code, user_count, tenant_count, _ = map(int, result)
        reasons = {1: "user_rate_limit", 2: "tenant_rate_limit", 3: "user_concurrency_limit"}
        return TrafficLease(bool(allowed), reasons.get(reason_code, ""), max(1, 60-int(time.time())%60) if reason_code in {1,2} else 1, max(0, settings.USER_REQUESTS_PER_MINUTE-user_count), max(0, settings.TENANT_REQUESTS_PER_MINUTE-tenant_count), "redis", keys[2] if allowed else "")

    async def release(self, lease: TrafficLease) -> None:
        if lease.backend == "local":
            await self._fallback.release(lease)
        elif lease.concurrency_key:
            try:
                await self._redis().eval(_RELEASE_SCRIPT, 1, lease.concurrency_key)
            except Exception as exc:
                logger.warning("Traffic concurrency lease release failed: %s", exc)

class TrafficGovernanceMiddleware:
    """ASGI middleware that holds concurrency leases through streamed responses."""
    def __init__(self, app, governor: RedisTrafficGovernor | None = None) -> None:
        self.app = app
        self.governor = governor or RedisTrafficGovernor()

    async def __call__(self, scope, receive, send) -> None:
        if not settings.TRAFFIC_GOVERNANCE_ENABLED or scope.get("type") != "http" or scope.get("method") != "POST" or not _is_costly_path(scope.get("path", "")):
            await self.app(scope, receive, send)
            return
        context = current_access_context.get()
        lease = await self.governor.acquire(context.tenant_id, context.user_id)
        if not lease.allowed:
            status = 503 if lease.reason == "governor_unavailable" else 429
            request_id = ""
            for key, value in scope.get("headers", []):
                if key.lower() in {b"x-request-id", b"x-trace-id"}:
                    request_id = value.decode("utf-8", errors="ignore")[:128]
                    break
            body = json.dumps({"code": "request_limited", "message": "request_limited", "detail": "request_limited", "request_id": request_id, "details": {"reason": lease.reason}, "retryable": True}, ensure_ascii=False).encode("utf-8")
            headers = [(b"content-type", b"application/json; charset=utf-8"), (b"content-length", str(len(body)).encode()), (b"retry-after", str(lease.retry_after).encode()), (b"x-ratelimit-backend", lease.backend.encode())]
            await send({"type": "http.response.start", "status": status, "headers": headers})
            await send({"type": "http.response.body", "body": body})
            return
        released = False
        async def governed_send(message) -> None:
            nonlocal released
            if message.get("type") == "http.response.start":
                message["headers"] = list(message.get("headers", [])) + [(b"x-ratelimit-user-remaining", str(lease.user_remaining).encode()), (b"x-ratelimit-tenant-remaining", str(lease.tenant_remaining).encode()), (b"x-ratelimit-backend", lease.backend.encode())]
            await send(message)
            if message.get("type") == "http.response.body" and not message.get("more_body", False):
                await self.governor.release(lease)
                released = True
        try:
            await self.app(scope, receive, governed_send)
        finally:
            if not released:
                await self.governor.release(lease)
