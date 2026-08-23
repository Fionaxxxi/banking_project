from agent.evaluation import EvaluationThresholds, evaluate_research_case, measure_callable, quality_gate


def test_quality_gate_accepts_supported_research():
    evaluation = evaluate_research_case(plan_valid=True, task_count=10, completed_tasks=10, claim_count=10, supported_claims=10)
    assert quality_gate(evaluation)[0]


def test_quality_gate_rejects_unsupported_claims():
    evaluation = evaluate_research_case(plan_valid=True, task_count=10, completed_tasks=8, claim_count=10, supported_claims=8)
    ok, failures = quality_gate(evaluation, EvaluationThresholds(min_task_coverage=.8, min_evidence_coverage=.8, min_citation_support=.8, max_unsupported_claim_rate=.1))
    assert not ok
    assert "unsupported_claim_rate" in failures


def test_latency_baseline_is_non_negative():
    assert measure_callable(lambda: sum(range(10))) >= 0
