from __future__ import annotations
from datetime import datetime, timezone
from enum import StrEnum
from pydantic import BaseModel, Field


class ResearchStatus(StrEnum):
    QUEUED="queued"; PLANNING="planning"; AWAITING_APPROVAL="awaiting_approval"; READY="ready"; RESEARCHING="researching"; COVERAGE_CHECK="coverage_check"; SYNTHESIZING="synthesizing"; VERIFYING="verifying"; PAUSED="paused"; COMPLETED="completed"; FAILED="failed"; CANCELLED="cancelled"


class TaskStatus(StrEnum):
    PENDING="pending"; READY="ready"; RUNNING="running"; SUCCEEDED="succeeded"; RETRYING="retrying"; FAILED="failed"; CANCELLED="cancelled"


class ResearchRequest(BaseModel):
    query: str = Field(min_length=1)
    user_id: str = "anonymous"
    tenant_id: str = "default"
    source_scope: list[str] = Field(default_factory=list)
    require_approval: bool = True
    report_format: str = "markdown"


class ReportSpec(BaseModel):
    format: str = "markdown"
    title: str = "研究报告"
    sections: list[str] = Field(default_factory=list)


class ResearchTask(BaseModel):
    task_id: str
    question: str
    purpose: str = ""
    dependencies: list[str] = Field(default_factory=list)
    source_scope: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(default_factory=list)
    max_searches: int = Field(default=3, ge=0)
    status: TaskStatus = TaskStatus.PENDING
    evidence_ids: list[str] = Field(default_factory=list)
    attempts: int = 0
    critical: bool = True


class ResearchPlan(BaseModel):
    research_id: str
    objective: str
    report_spec: ReportSpec = Field(default_factory=ReportSpec)
    tasks: list[ResearchTask] = Field(default_factory=list)
    source_scope: list[str] = Field(default_factory=list)
    max_total_searches: int = 12
    max_parallel_tasks: int = 3
    status: str = "draft"


class ResearchJob(BaseModel):
    research_id: str
    request: ResearchRequest
    plan: ResearchPlan | None = None
    status: ResearchStatus = ResearchStatus.QUEUED
    evidence_ids: list[str] = Field(default_factory=list)
    report: str = ""
    error: str = ""
    version: int = 0
    replan_count: int = 0
    checkpoint_id: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ResearchEvent(BaseModel):
    event: str
    research_id: str
    status: ResearchStatus
    message: str = ""
    data: dict = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
