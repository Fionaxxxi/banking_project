from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class JobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    PAUSED = "paused"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class JobCreate(BaseModel):
    tenant_id: str
    job_type: str
    resource_id: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)
    priority: int = Field(default=5, ge=0, le=9)
    max_attempts: int = Field(default=3, ge=1, le=20)
    idempotency_key: str = Field(min_length=1, max_length=300)
    trace_id: str = ""


class JobRecord(BaseModel):
    id: str
    tenant_id: str
    job_type: str
    resource_id: str = ""
    status: JobStatus
    priority: int = 5
    progress: int = 0
    payload: dict[str, Any] = Field(default_factory=dict)
    checkpoint: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any] = Field(default_factory=dict)
    attempt: int = 0
    max_attempts: int = 3
    idempotency_key: str
    worker_id: str | None = None
    trace_id: str = ""
    error_category: str | None = None
    error_message: str | None = None
    cancel_requested: bool = False
    version: int = 1
    created_at: str = ""
    updated_at: str = ""
