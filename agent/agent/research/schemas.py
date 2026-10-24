from __future__ import annotations
from datetime import datetime, timezone
from enum import StrEnum
from pydantic import BaseModel, Field, ConfigDict
from agent.knowledge.models import SourceSelection, SourceRef
from .resources import ResourceBudget


class ResearchStatus(StrEnum):
    QUEUED="queued"; PLANNING="planning"; AWAITING_APPROVAL="awaiting_approval"; READY="ready"; RESEARCHING="researching"; COVERAGE_CHECK="coverage_check"; SYNTHESIZING="synthesizing"; VERIFYING="verifying"; PAUSED="paused"; COMPLETED="completed"; FAILED="failed"; CANCELLED="cancelled"


class TaskStatus(StrEnum):
    PENDING="pending"; READY="ready"; RUNNING="running"; SUCCEEDED="succeeded"; RETRYING="retrying"; FAILED="failed"; CANCELLED="cancelled"


class ApprovalStage(StrEnum):
    PLAN = "plan"
    SCOPE_CHANGE = "scope_change"
    EVIDENCE_REVIEW = "evidence_review"
    FINAL_REPORT = "final_report"


class ApprovalDecision(StrEnum):
    APPROVE = "approve"
    REVISE = "revise"
    REPLAN = "replan"
    REJECT = "reject"
    CONTINUE_WITH_GAPS = "continue_with_gaps"


class ResearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_selection: SourceSelection | None = None
    resource_budget: ResourceBudget = Field(default_factory=ResourceBudget)
    knowledge_sources: list[SourceRef] = Field(default_factory=list)
    query: str = Field(min_length=1,max_length=8000)
    user_id: str = "anonymous"
    tenant_id: str = "default"
    source_scope: list[str] = Field(default_factory=list)
    require_approval: bool = True
    require_evidence_approval: bool = False
    require_report_approval: bool = False
    requester_department_id: str = ""
    requester_roles: list[str] = Field(default_factory=list)
    approval_timeout_seconds: int = Field(default=604800, ge=60, le=2592000)
    approval_timeout_action: str = Field(default="wait", pattern="^(wait|cancel)$")
    report_format: str = "markdown"
    priority: int = Field(default=5, ge=0, le=9)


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
    planned_tools: list[str] = Field(default_factory=list)
    expected_output: str = ""
    verification_steps: list[str] = Field(default_factory=list)
    tool_trace: list[dict] = Field(default_factory=list)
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
    version: int = 1


class ResearchPlanPatch(BaseModel):
    objective: str | None = Field(default=None, min_length=1)
    tasks: list[ResearchTask] | None = None
    source_scope: list[str] | None = None
    max_total_searches: int | None = Field(default=None, ge=1, le=100)
    max_parallel_tasks: int | None = Field(default=None, ge=1, le=10)
    report_spec: ReportSpec | None = None
    expected_version: int = Field(ge=1)


class ResearchApprovalDecision(BaseModel):
    decision: ApprovalDecision
    expected_version: int = Field(ge=1)
    expected_report_version: int | None = Field(default=None,ge=0)
    expected_approval_request_id: str | None = None
    comment: str = Field(default="", max_length=2000)
    plan_patch: ResearchPlanPatch | None = None
    replan_query: str | None = Field(default=None, min_length=1, max_length=4000)
    excluded_evidence_ids: list[str] = Field(default_factory=list)
    rerun_task_ids: list[str] = Field(default_factory=list)
    section_feedback: dict[str, str] = Field(default_factory=dict)
    idempotency_key: str = Field(default="", max_length=200)


class ResearchApprovalRecord(BaseModel):
    approval_id: str
    stage: ApprovalStage = ApprovalStage.PLAN
    decision: ApprovalDecision
    actor_user_id: str
    comment: str = ""
    before_plan_version: int
    after_plan_version: int
    decided_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    actor_department_id: str = ""
    actor_roles: list[str] = Field(default_factory=list)
    authorization_reason: str = ""


class ResearchBudgetUsage(BaseModel):
    approved_searches: int = 0
    consumed_searches: int = 0
    external_searches: int = 0


class ResearchPendingChange(BaseModel):
    reason: str
    requested_sources: list[str] = Field(default_factory=list)
    current_budget: int = 0
    requested_budget: int = 0
    remaining_task_ids: list[str] = Field(default_factory=list)


class EvidenceConflict(BaseModel):
    claim_key: str
    evidence_ids: list[str] = Field(default_factory=list)
    values: list[str] = Field(default_factory=list)


class EvidenceReviewSummary(BaseModel):
    total_count: int = 0
    included_count: int = 0
    covered_task_ids: list[str] = Field(default_factory=list)
    missing_task_ids: list[str] = Field(default_factory=list)
    source_distribution: dict[str, int] = Field(default_factory=dict)
    conflicts: list[EvidenceConflict] = Field(default_factory=list)


class ResearchJob(BaseModel):
    research_id: str
    request: ResearchRequest
    plan: ResearchPlan | None = None
    status: ResearchStatus = ResearchStatus.QUEUED
    evidence_ids: list[str] = Field(default_factory=list)
    report: str = ""
    resource_usage: dict = Field(default_factory=dict)
    claim_verification: list[dict] = Field(default_factory=list)
    report_attempts: list[dict] = Field(default_factory=list)
    vision_observations: list[dict] = Field(default_factory=list)
    pending_resource_budget: ResourceBudget | None = None
    pending_knowledge_sources: list[SourceRef] = Field(default_factory=list)
    error: str = ""
    failure_category: str = ""
    version: int = 0
    replan_count: int = 0
    checkpoint_id: str = ""
    approval_stage: ApprovalStage | None = None
    approval_request_id: str = ""
    approved_plan_version: int = 0
    approval_history: list[ResearchApprovalRecord] = Field(default_factory=list)
    approved_source_scope: list[str] = Field(default_factory=list)
    budget_usage: ResearchBudgetUsage = Field(default_factory=ResearchBudgetUsage)
    pending_change: ResearchPendingChange | None = None
    continue_with_gaps: bool = False
    run_generation: int = 0
    execution_phase: str = "research"
    evidence_payloads: dict[str, dict] = Field(default_factory=dict)
    excluded_evidence_ids: list[str] = Field(default_factory=list)
    evidence_review: EvidenceReviewSummary | None = None
    draft_report: str = ""
    report_version: int = 0
    approved_report_version: int = 0
    section_feedback: dict[str, str] = Field(default_factory=dict)
    approval_requested_at: datetime | None = None
    approval_expires_at: datetime | None = None
    approval_timeout_action: str = "wait"
    approval_overdue: bool = False
    processed_decision_keys: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ResearchEvent(BaseModel):
    event: str
    research_id: str
    status: ResearchStatus
    message: str = ""
    data: dict = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
