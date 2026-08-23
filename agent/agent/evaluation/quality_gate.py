from __future__ import annotations

from dataclasses import dataclass
from time import perf_counter
from .metrics import ResearchEvaluation


@dataclass(frozen=True)
class EvaluationThresholds:
    min_task_coverage: float = 0.95
    min_evidence_coverage: float = 0.95
    min_citation_support: float = 0.95
    max_unsupported_claim_rate: float = 0.05


def quality_gate(evaluation: ResearchEvaluation, thresholds: EvaluationThresholds | None = None) -> tuple[bool, list[str]]:
    limits = thresholds or EvaluationThresholds()
    failures: list[str] = []
    if not evaluation.plan_valid: failures.append("plan_invalid")
    if evaluation.task_coverage < limits.min_task_coverage: failures.append("task_coverage")
    if evaluation.evidence_coverage < limits.min_evidence_coverage: failures.append("evidence_coverage")
    if evaluation.citation_support < limits.min_citation_support: failures.append("citation_support")
    if evaluation.unsupported_claim_rate > limits.max_unsupported_claim_rate: failures.append("unsupported_claim_rate")
    return not failures, failures


def measure_callable(fn, *args, **kwargs) -> float:
    """Return wall-clock latency in milliseconds for a deterministic baseline."""
    started = perf_counter()
    fn(*args, **kwargs)
    return (perf_counter() - started) * 1000
