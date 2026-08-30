import asyncio

import pytest

from agent.authz.context import current_access_context
from agent.authz.models import AccessContext
from agent.traffic.middleware import LocalTrafficGovernor, TrafficGovernanceMiddleware, TrafficLease

pytestmark = pytest.mark.no_storage


def test_local_governor_enforces_concurrency_and_releases(monkeypatch) -> None:
    monkeypatch.setattr("agent.traffic.middleware.settings.USER_REQUESTS_PER_MINUTE", 10)
    monkeypatch.setattr("agent.traffic.middleware.settings.TENANT_REQUESTS_PER_MINUTE", 20)
    monkeypatch.setattr("agent.traffic.middleware.settings.USER_MAX_CONCURRENT_REQUESTS", 1)
    governor = LocalTrafficGovernor()

    async def scenario():
        first = await governor.acquire("tenant-a", "user-a")
        blocked = await governor.acquire("tenant-a", "user-a")
        await governor.release(first)
        third = await governor.acquire("tenant-a", "user-a")
        await governor.release(third)
        return first, blocked, third

    first, blocked, third = asyncio.run(scenario())
    assert first.allowed is True
    assert blocked.allowed is False
    assert blocked.reason == "user_concurrency_limit"
    assert third.allowed is True


def test_local_governor_isolates_user_and_tenant_limits(monkeypatch) -> None:
    monkeypatch.setattr("agent.traffic.middleware.settings.USER_REQUESTS_PER_MINUTE", 1)
    monkeypatch.setattr("agent.traffic.middleware.settings.TENANT_REQUESTS_PER_MINUTE", 2)
    monkeypatch.setattr("agent.traffic.middleware.settings.USER_MAX_CONCURRENT_REQUESTS", 3)
    governor = LocalTrafficGovernor()

    async def scenario():
        first = await governor.acquire("tenant-a", "user-a")
        await governor.release(first)
        same_user = await governor.acquire("tenant-a", "user-a")
        other_user = await governor.acquire("tenant-a", "user-b")
        await governor.release(other_user)
        tenant_full = await governor.acquire("tenant-a", "user-c")
        other_tenant = await governor.acquire("tenant-b", "user-a")
        return same_user, tenant_full, other_tenant

    same_user, tenant_full, other_tenant = asyncio.run(scenario())
    assert same_user.reason == "user_rate_limit"
    assert tenant_full.reason == "tenant_rate_limit"
    assert other_tenant.allowed is True


class _Governor:
    def __init__(self, lease: TrafficLease) -> None:
        self.lease = lease
        self.releases = 0

    async def acquire(self, tenant_id: str, user_id: str) -> TrafficLease:
        assert (tenant_id, user_id) == ("tenant-a", "user-a")
        return self.lease

    async def release(self, lease: TrafficLease) -> None:
        assert lease is self.lease
        self.releases += 1


def test_middleware_holds_lease_until_stream_finishes(monkeypatch) -> None:
    monkeypatch.setattr("agent.traffic.middleware.settings.TRAFFIC_GOVERNANCE_ENABLED", True)
    governor = _Governor(TrafficLease(True, backend="redis", concurrency_key="lease"))

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"first", "more_body": True})
        assert governor.releases == 0
        await send({"type": "http.response.body", "body": b"last", "more_body": False})

    middleware = TrafficGovernanceMiddleware(app, governor=governor)
    messages = []

    async def send(message):
        messages.append(message)

    async def scenario():
        token = current_access_context.set(AccessContext(tenant_id="tenant-a", user_id="user-a"))
        try:
            await middleware(
                {"type": "http", "method": "POST", "path": "/api/chat/stream"},
                lambda: None,
                send,
            )
        finally:
            current_access_context.reset(token)

    asyncio.run(scenario())
    assert governor.releases == 1
    response_headers = dict(messages[0]["headers"])
    assert response_headers[b"x-ratelimit-backend"] == b"redis"


def test_middleware_returns_429_without_calling_app(monkeypatch) -> None:
    monkeypatch.setattr("agent.traffic.middleware.settings.TRAFFIC_GOVERNANCE_ENABLED", True)
    governor = _Governor(TrafficLease(False, "user_rate_limit", 17, backend="redis"))
    called = False

    async def app(scope, receive, send):
        nonlocal called
        called = True

    middleware = TrafficGovernanceMiddleware(app, governor=governor)
    messages = []

    async def send(message):
        messages.append(message)

    async def scenario():
        token = current_access_context.set(AccessContext(tenant_id="tenant-a", user_id="user-a"))
        try:
            await middleware(
                {"type": "http", "method": "POST", "path": "/api/chat"},
                lambda: None,
                send,
            )
        finally:
            current_access_context.reset(token)

    asyncio.run(scenario())
    assert called is False
    assert messages[0]["status"] == 429
    assert dict(messages[0]["headers"])[b"retry-after"] == b"17"


@pytest.mark.parametrize(
    "path",
    [
        "/api/research/jobs",
        "/api/research/jobs/job-123/run",
        "/api/research/jobs/job-123/approve",
        "/api/research/jobs/job-123/approval/decisions",
    ],
)
def test_research_job_actions_are_governed(monkeypatch, path: str) -> None:
    monkeypatch.setattr("agent.traffic.middleware.settings.TRAFFIC_GOVERNANCE_ENABLED", True)
    governor = _Governor(TrafficLease(False, "tenant_rate_limit", 9, backend="redis"))
    called = False

    async def app(scope, receive, send):
        nonlocal called
        called = True

    middleware = TrafficGovernanceMiddleware(app, governor=governor)
    messages = []

    async def send(message):
        messages.append(message)

    async def scenario():
        token = current_access_context.set(AccessContext(tenant_id="tenant-a", user_id="user-a"))
        try:
            await middleware(
                {"type": "http", "method": "POST", "path": path},
                lambda: None,
                send,
            )
        finally:
            current_access_context.reset(token)

    asyncio.run(scenario())
    assert called is False
    assert messages[0]["status"] == 429


def test_middleware_releases_lease_when_stream_aborts(monkeypatch) -> None:
    monkeypatch.setattr("agent.traffic.middleware.settings.TRAFFIC_GOVERNANCE_ENABLED", True)
    governor = _Governor(TrafficLease(True, backend="redis", concurrency_key="lease"))

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        raise asyncio.CancelledError()

    middleware = TrafficGovernanceMiddleware(app, governor=governor)

    async def send(_message):
        return None

    async def scenario():
        token = current_access_context.set(AccessContext(tenant_id="tenant-a", user_id="user-a"))
        try:
            with pytest.raises(asyncio.CancelledError):
                await middleware(
                    {"type": "http", "method": "POST", "path": "/api/chat/stream"},
                    lambda: None,
                    send,
                )
        finally:
            current_access_context.reset(token)

    asyncio.run(scenario())
    assert governor.releases == 1
