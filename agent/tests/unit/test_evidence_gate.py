import pytest

from agent.evidence import EvidenceGate
from agent.policy import IntentPolicyRouter
from agent.schemas.query_plan import QueryIntent, QueryPlan
from agent.schemas.tool_execution import Evidence


pytestmark = pytest.mark.no_storage


def _plan(
    intent: QueryIntent,
    *,
    sub_queries: list[str] | None = None,
) -> QueryPlan:
    return QueryPlan(
        original_query="test",
        standalone_query="test",
        intent=intent,
        sub_queries=sub_queries or [],
    )


def _evidence(
    *,
    doc_id: str = "doc-1",
    chunk_id: str = "chunk-1",
    score: float = 0.8,
    retrieval_query: str = "test",
) -> Evidence:
    return Evidence(
        doc_id=doc_id,
        chunk_id=chunk_id,
        title="Title",
        content="Evidence content",
        score=score,
        retrieval_query=retrieval_query,
        retrieval_mode="hybrid",
    )


def _evaluate(
    intent: QueryIntent,
    evidence: list[Evidence],
    *,
    attempt: int = 1,
    sub_queries: list[str] | None = None,
    min_score: float = 0.5,
):
    plan = _plan(intent, sub_queries=sub_queries)
    policy = IntentPolicyRouter().route(plan)
    return EvidenceGate(min_score=min_score).evaluate(
        plan,
        policy,
        evidence,
        retrieval_attempt=attempt,
    )


def test_knowledge_qa_accepts_one_valid_evidence() -> None:
    result = _evaluate(QueryIntent.KNOWLEDGE_QA, [_evidence()])

    assert result.accepted is True
    assert len(result.evidence) == 1
    assert result.should_retry is False


def test_low_score_evidence_is_rejected() -> None:
    result = _evaluate(
        QueryIntent.KNOWLEDGE_QA,
        [_evidence(score=0.49)],
    )

    assert result.accepted is False
    assert result.evidence == []
    assert result.reason == "no_valid_evidence"
    assert result.should_retry is True
    assert result.candidate_evidence_count == 1
    assert result.eligible_evidence_count == 0
    assert result.rejected_evidence_count == 1
    assert result.covered_targets == []
    assert result.missing_targets == ["test"]


def test_missing_knowledge_evidence_targets_planned_sub_queries() -> None:
    result = _evaluate(
        QueryIntent.KNOWLEDGE_QA,
        [],
        sub_queries=["Boeing commercial airline customers", "Boeing US government revenue share"],
    )

    assert result.accepted is False
    assert result.missing_targets == [
        "Boeing commercial airline customers",
        "Boeing US government revenue share",
    ]


def test_duplicate_chunks_keep_the_highest_score() -> None:
    result = _evaluate(
        QueryIntent.KNOWLEDGE_QA,
        [_evidence(score=0.7), _evidence(score=0.9)],
    )

    assert result.accepted is True
    assert [item.score for item in result.evidence] == [0.9]


def test_summarization_requires_multiple_valid_chunks() -> None:
    insufficient = _evaluate(
        QueryIntent.SUMMARIZATION,
        [_evidence()],
    )
    sufficient = _evaluate(
        QueryIntent.SUMMARIZATION,
        [
            _evidence(chunk_id="chunk-1"),
            _evidence(chunk_id="chunk-2", score=0.7),
        ],
    )

    assert insufficient.accepted is False
    assert insufficient.reason == "topic_coverage_insufficient"
    assert sufficient.accepted is True


def test_comparison_requires_evidence_for_each_sub_query() -> None:
    sub_queries = ["Agent CP1", "Agent CP2"]
    result = _evaluate(
        QueryIntent.COMPARISON,
        [_evidence(retrieval_query="Agent CP1")],
        sub_queries=sub_queries,
    )

    assert result.accepted is False
    assert result.missing_targets == ["Agent CP2"]
    assert result.should_retry is True


def test_comparison_accepts_bilateral_coverage() -> None:
    sub_queries = ["Agent CP1", "Agent CP2"]
    result = _evaluate(
        QueryIntent.COMPARISON,
        [
            _evidence(chunk_id="cp1", retrieval_query="agent cp1"),
            _evidence(chunk_id="cp2", retrieval_query="Agent CP2"),
        ],
        sub_queries=sub_queries,
    )

    assert result.accepted is True
    assert result.missing_targets == []
    assert len(result.evidence) == 2
    assert result.covered_targets == ["agent cp1", "Agent CP2"]
    assert result.candidate_evidence_count == 2
    assert result.eligible_evidence_count == 2


def test_financial_comparison_rejects_results_without_requested_metric_values() -> None:
    target = "提取BIS Basel III监测报告中流动性指标的统计对象及具体数值结果"
    result = _evaluate(
        QueryIntent.COMPARISON,
        [
            Evidence(
                doc_id="bis",
                chunk_id="directory",
                title="Basel III Monitoring Report",
                content="Previous monitoring reports and Group 1 regional distributions.",
                score=0.9,
                retrieval_query=target + " Liquidity Coverage Ratio LCR Net Stable Funding Ratio NSFR",
                retrieval_mode="hybrid",
            )
        ],
        sub_queries=[target, "ECB target"],
    )

    assert result.accepted is False
    assert target in result.missing_targets


def test_financial_comparison_accepts_metric_values_and_population() -> None:
    bis_target = "提取BIS报告中LCR、NSFR的统计对象及具体数值结果"
    ecb_target = "提取ECB报告中LCR、NSFR的统计对象及具体数值结果"
    result = _evaluate(
        QueryIntent.COMPARISON,
        [
            Evidence(
                doc_id="bis",
                chunk_id="liquidity",
                title="Basel III Monitoring Report",
                content=(
                    "The weighted average LCR was 135.0% for Group 1 banks and 191.6% "
                    "for Group 2 banks. The weighted average NSFR was 123.8% and 134.2%."
                ),
                score=0.9,
                retrieval_query=bis_target + " canonical English terms",
                retrieval_mode="hybrid",
            ),
            Evidence(
                doc_id="ecb",
                chunk_id="liquidity",
                title="ECB Banking Supervision Annual Report",
                content=(
                    "For Significant Institutions (SIs), the aggregate LCR was 157% "
                    "and the aggregate NSFR was 126%."
                ),
                score=0.9,
                retrieval_query=ecb_target + " canonical English terms",
                retrieval_mode="hybrid",
            ),
        ],
        sub_queries=[bis_target, ecb_target],
    )

    assert result.accepted is True
    assert result.missing_targets == []

def test_nsfr_horizon_question_rejects_formula_only_evidence() -> None:
    plan = QueryPlan(
        original_query="NSFR为什么要关注一年期稳定资金？",
        standalone_query="NSFR为什么要关注一年期稳定资金？",
        intent=QueryIntent.KNOWLEDGE_QA,
    )
    policy = IntentPolicyRouter().route(plan)
    evidence = Evidence(
        doc_id="nsfr-formula",
        chunk_id="formula",
        title="NSFR calculation",
        content="NSFR is available stable funding divided by required stable funding.",
        score=0.9,
        retrieval_query=plan.standalone_query,
        retrieval_mode="hybrid",
    )

    result = EvidenceGate(min_score=0.5).evaluate(
        plan, policy, [evidence], retrieval_attempt=1
    )

    assert result.accepted is False
    assert result.should_retry is True


def test_nsfr_horizon_question_accepts_risk_purpose_evidence() -> None:
    plan = QueryPlan(
        original_query="NSFR为什么要关注一年期稳定资金？",
        standalone_query="NSFR为什么要关注一年期稳定资金？",
        intent=QueryIntent.KNOWLEDGE_QA,
    )
    policy = IntentPolicyRouter().route(plan)
    evidence = Evidence(
        doc_id="basel-nsfr",
        chunk_id="purpose",
        title="Basel III NSFR",
        content=(
            "The NSFR uses a one-year time horizon to promote a sustainable funding "
            "profile, reduce maturity mismatch and limit over-reliance on short-term "
            "wholesale funding."
        ),
        score=0.9,
        retrieval_query=plan.standalone_query,
        retrieval_mode="hybrid",
    )

    result = EvidenceGate(min_score=0.5).evaluate(
        plan, policy, [evidence], retrieval_attempt=1
    )

    assert result.accepted is True

def test_comparison_without_sub_queries_is_rejected() -> None:
    result = _evaluate(
        QueryIntent.COMPARISON,
        [_evidence()],
    )

    assert result.accepted is False
    assert result.reason == "comparison_sub_queries_missing"


def test_same_entity_metric_comparison_can_use_one_supported_retrieval_query() -> None:
    query = "对比 ECB 重要机构的 LCR 与 NSFR 指标，并给出数值"
    plan = QueryPlan(original_query=query, standalone_query=query, intent=QueryIntent.COMPARISON)
    policy = IntentPolicyRouter().route(plan)
    evidence = Evidence(
        doc_id="ecb",
        chunk_id="liquidity",
        title="ECB annual report",
        content="The aggregate LCR for significant institutions was 157% and aggregate NSFR was 126%.",
        score=0.9,
        retrieval_query=query,
        retrieval_mode="hybrid",
    )
    result = EvidenceGate(min_score=0.5).evaluate(plan, policy, [evidence], retrieval_attempt=1)
    assert result.accepted is True
    assert result.reason == "single_query_comparison_coverage_sufficient"


@pytest.mark.parametrize(
    "intent",
    [
        QueryIntent.CASUAL_CHAT,
        QueryIntent.SYSTEM_HELP,
        QueryIntent.UNSUPPORTED,
    ],
)
def test_non_retrieval_intents_do_not_require_evidence(
    intent: QueryIntent,
) -> None:
    result = _evaluate(intent, [])

    assert result.accepted is True
    assert result.reason == "evidence_not_required"
    assert result.should_retry is False


def test_second_failed_attempt_does_not_retry_again() -> None:
    result = _evaluate(
        QueryIntent.KNOWLEDGE_QA,
        [],
        attempt=2,
    )

    assert result.accepted is False
    assert result.should_retry is False


@pytest.mark.parametrize("attempt", [0, 3])
def test_invalid_retrieval_attempt_is_rejected(attempt: int) -> None:
    plan = _plan(QueryIntent.KNOWLEDGE_QA)
    policy = IntentPolicyRouter().route(plan)

    with pytest.raises(ValueError, match="one or two"):
        EvidenceGate().evaluate(
            plan,
            policy,
            [],
            retrieval_attempt=attempt,
        )
