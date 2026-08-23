from __future__ import annotations

from datetime import datetime, timezone
from typing import Protocol
from pydantic import BaseModel, Field


class AuditEvent(BaseModel):
    event_type: str
    user_id: str
    tenant_id: str
    action: str
    resource_id: str = ""
    outcome: str
    trace_id: str = ""
    policy_version: str = "v1"
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    metadata: dict = Field(default_factory=dict)


class AuditSink(Protocol):
    def record(self, event: AuditEvent) -> None: ...


class InMemoryAuditSink:
    def __init__(self) -> None:
        self.events: list[AuditEvent] = []

    def record(self, event: AuditEvent) -> None:
        self.events.append(event)
