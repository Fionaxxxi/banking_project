from __future__ import annotations
from pydantic import BaseModel, Field


class ResearchEvaluation(BaseModel):
    plan_valid: bool
    task_coverage: float = Field(ge=0, le=1)
    evidence_coverage: float = Field(ge=0, le=1)
    citation_support: float = Field(ge=0, le=1)
    unsupported_claim_rate: float = Field(ge=0, le=1)


def evaluate_research_case(*, plan_valid: bool, task_count: int, completed_tasks: int, claim_count: int, supported_claims: int) -> ResearchEvaluation:
    task_coverage = completed_tasks / task_count if task_count else 0.0
    citation_support = supported_claims / claim_count if claim_count else 1.0
    return ResearchEvaluation(plan_valid=plan_valid, task_coverage=min(task_coverage, 1), evidence_coverage=min(task_coverage, 1), citation_support=min(citation_support, 1), unsupported_claim_rate=max(0.0, 1 - citation_support))
