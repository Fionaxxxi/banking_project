import json
from typing import Any

import pytest

from agent.runtime import AgentRunner, StopReason
from agent.schemas.query_plan import QueryIntent, QueryPlan
from agent.service.audit_service import AuditService
from agent.evidence import EvidenceGate
from agent.schemas.intent_policy import IntentPolicy
from agent.tools import ToolExecutor, ToolRegistryAdapter
from agent.authz.models import AccessContext
from toolset.tool_layer import BaseTool, ToolRegistry


class ScriptedLLM:
    def __init__(self, responses: list[Any]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def generate(self, prompt: str) -> str:
        return prompt

    def chat(self, messages: list[dict], tools=None) -> dict:
        self.calls.append({"messages": list(messages), "tools": tools})
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class RecordingTool(BaseTool):
    def __init__(self, name: str = "metadata_query") -> None:
        self._name = name
        self.calls: list[dict[str, Any]] = []

    @property
    def name(self) -> str:
        return self._name

    @property
    def description(self) -> str:
        return "A deterministic test tool."

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {"value": {"type": "string"}},
        }

    def execute(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return {"value": kwargs.get("value", "")}


class RecordingSearchTool(RecordingTool):
    def __init__(self) -> None:
        super().__init__(name="search_documents")

    def search(self, **kwargs: Any) -> list[dict[str, Any]]:
        self.calls.append(kwargs)
        return [
            {
                "doc_id": "doc-1",
                "chunk_id": "doc-1::chunk_0",
                "chunk_index": 0,
                "chunk_text": "检索证据",
                "title": "文档",
                "source_url": "https://example.com/doc-1",
                "score": 0.9,
            }
        ]


def tool_call(
    name: str,
    arguments: dict[str, Any] | str,
    call_id: str = "call-1",
) -> dict[str, Any]:
    raw_arguments = (
        arguments if isinstance(arguments, str) else json.dumps(arguments)
    )
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": raw_arguments},
    }


def make_runner(llm: ScriptedLLM, tools: list[BaseTool], **kwargs) -> AgentRunner:
    return AgentRunner(
        llm=llm,
        registry=ToolRegistry(tools=tools),
        audit_service=AuditService(),
        **kwargs,
    )


def make_plan(**updates: Any) -> QueryPlan:
    values = {
        "original_query": "它讲了什么？",
        "standalone_query": "CP2 分工文档内容",
        "filters": {"space_key": "RAG"},
    }
    values.update(updates)
    return QueryPlan(**values)


def test_uncited_provider_answer_triggers_scoped_search_and_is_discarded() -> None:
    search = RecordingSearchTool()
    llm = ScriptedLLM([{"content": "invented revenue 1250000000 USD"}, {"content": "证据中的收入 [1]"}])
    runner = make_runner(llm, [search])
    policy = IntentPolicy(candidate_tools=("search_documents",), max_tool_calls=1, max_retrieval_attempts=1)
    result = runner.run(make_plan(filters={"doc_ids": ["doc-1"]}), trace_id="trace-required",
        mode="bm25", top_k=3, policy=policy,
        tool_executor=ToolExecutor(ToolRegistryAdapter(runner.registry)), evidence_gate=EvidenceGate(min_score=.2))
    assert result.stop_reason == StopReason.FINAL_ANSWER
    assert result.answer == "证据中的收入 [1]"
    assert result.retrieval_attempts == 1
    assert len(result.tool_calls) == 1
    assert len(result.evidence) == 1
    assert search.calls[0]["query"] == "CP2 分工文档内容"
    assert search.calls[0]["filters"] == {"doc_ids": ["doc-1"]}
    assert search.calls[0]["top_k"] == 3
    assert search.calls[0]["mode"] == "bm25"
    assert search.calls[0]["trace_id"] == "trace-required"
    assert "invented revenue" not in json.dumps(llm.calls[1]["messages"])


@pytest.mark.parametrize("empty", [True, False])
def test_required_search_empty_or_low_quality_cannot_return_provider_fact(empty, monkeypatch) -> None:
    search = RecordingSearchTool()
    if empty:
        monkeypatch.setattr(search, "search", lambda **kwargs: [])
    llm = ScriptedLLM([{"content": "invented revenue 1250000000 USD"}])
    runner = make_runner(llm, [search])
    result = runner.run(make_plan(), trace_id="trace-rejected", policy=IntentPolicy(
        candidate_tools=("search_documents",), max_retrieval_attempts=1),
        tool_executor=ToolExecutor(ToolRegistryAdapter(runner.registry)), evidence_gate=EvidenceGate(min_score=.95))
    assert result.stop_reason == StopReason.NO_RELEVANT_CONTEXT
    assert result.answer == ""
    assert len(llm.calls) == 1


@pytest.mark.parametrize("limits", [
    {"max_tool_calls": 0}, {"max_retrieval_attempts": 0}, {"max_iterations": 1},
])
def test_required_search_respects_zero_or_exhausted_budget(limits) -> None:
    search = RecordingSearchTool()
    llm = ScriptedLLM([{"content": "invented revenue"}])
    runner = make_runner(llm, [search])
    result = runner.run(make_plan(), trace_id="trace-budget", policy=IntentPolicy(
        candidate_tools=("search_documents",), **limits))
    assert result.stop_reason == StopReason.NO_RELEVANT_CONTEXT
    assert result.error_code == "evidence_required"
    assert result.answer == ""
    assert search.calls == []


def test_required_search_cannot_bypass_executor_permissions() -> None:
    search = RecordingSearchTool()
    llm = ScriptedLLM([{"content": "invented revenue"}])
    runner = make_runner(llm, [search])
    executor = ToolExecutor(ToolRegistryAdapter(runner.registry), access_context=AccessContext(user_id="denied", tenant_id="T1"))
    result = runner.run(make_plan(), trace_id="trace-denied", policy=IntentPolicy(candidate_tools=("search_documents",)), tool_executor=executor)
    assert result.stop_reason == StopReason.TOOL_ERROR
    assert result.error_code == "permission_denied"
    assert result.answer == ""
    assert search.calls == []


def test_citation_required_without_search_tool_refuses_fact() -> None:
    llm = ScriptedLLM([{"content": "invented revenue"}])
    runner = make_runner(llm, [])
    result = runner.run(make_plan(), trace_id="trace-no-search", policy=IntentPolicy(candidate_tools=("search_documents",)))
    assert result.stop_reason == StopReason.NO_RELEVANT_CONTEXT
    assert result.answer == ""


def test_casual_chat_does_not_force_retrieval() -> None:
    search = RecordingSearchTool()
    llm = ScriptedLLM([{"content": "你好"}])
    runner = make_runner(llm, [search])
    result = runner.run(make_plan(intent=QueryIntent.CASUAL_CHAT), trace_id="trace-casual",
        policy=IntentPolicy(candidate_tools=(), requires_citations=False, evidence_policy="none", retrieval_strategy="none"))
    assert result.stop_reason == StopReason.FINAL_ANSWER
    assert result.answer == "你好"
    assert search.calls == []


def test_repeated_non_evidence_tool_cannot_fallback_to_unsupported_fact() -> None:
    tool = RecordingTool()
    llm = ScriptedLLM([{"tool_calls": [tool_call("metadata_query", {"value": "same"})]},
                       {"tool_calls": [tool_call("metadata_query", {"value": "same"})]}])
    runner = make_runner(llm, [tool])
    result = runner.run(make_plan(), trace_id="trace-repeat-evidence",
        policy=IntentPolicy(candidate_tools=("metadata_query",)))
    assert result.stop_reason == StopReason.NO_RELEVANT_CONTEXT
    assert result.error_code == "evidence_required"
    assert result.answer == ""
    assert len(llm.calls) == 2


def test_search_loop_uses_standalone_query_filters_and_trace_id() -> None:
    search = RecordingSearchTool()
    llm = ScriptedLLM(
        [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    tool_call("search_documents", {"query": "错误查询"})
                ],
            },
            {"role": "assistant", "content": "最终回答 [1]"},
        ]
    )
    runner = make_runner(llm, [search])

    result = runner.run(
        make_plan(),
        trace_id="trace-cp2",
        mode="bm25",
        top_k=3,
    )

    assert result.stop_reason == StopReason.FINAL_ANSWER
    assert result.iterations == 2
    assert result.retrieval_attempts == 1
    assert len(result.evidence) == 1
    assert search.calls == [
        {
            "query": "CP2 分工文档内容",
            "top_k": 3,
            "mode": "bm25",
            "filters": {"space_key": "RAG"},
            "min_score": 0.0,
            "trace_id": "trace-cp2",
        }
    ]
    answer_messages = llm.calls[1]["messages"]
    assert [message["role"] for message in answer_messages] == ["system", "user"]
    assert "Accepted evidence:" in answer_messages[1]["content"]
    assert "CP2 分工文档内容" in answer_messages[1]["content"]
    assert llm.calls[0]["tools"]
    assert llm.calls[1]["tools"] is None


def test_clean_evidence_prompt_requires_direct_concise_user_facing_answer() -> None:
    search = RecordingSearchTool()
    llm = ScriptedLLM(
        [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [tool_call("search_documents", {"query": "ignored"})],
            },
            {"content": "重要机构的LCR为157%，NSFR为126% [1]。"},
        ]
    )
    runner = make_runner(llm, [search])

    result = runner.run(
        make_plan(
            original_query="重要机构的LCR和NSFR分别是多少？",
            standalone_query="重要机构的LCR和NSFR分别是多少？",
        ),
        trace_id="trace-concise-fact",
    )

    assert result.answer == "重要机构的LCR为157%，NSFR为126% [1]。"
    system_prompt = llm.calls[1]["messages"][0]["content"]
    assert "one to three concise sentences" in system_prompt
    assert "full name and its acronym" in system_prompt
    assert "do not reveal evidence-review reasoning" in system_prompt
    assert "state those values immediately" in system_prompt

def test_comparison_retrieval_query_expands_financial_metric_terms() -> None:
    query = "提取BIS Basel III监测报告中流动性指标的统计对象及具体数值"

    expanded = AgentRunner._expand_comparison_retrieval_query(query)

    assert expanded.startswith("BIS Basel III Monitoring Report")
    assert "LCR NSFR" in expanded
    assert "weighted average LCR NSFR Group 1 Group 2 banks sample end-June 2025" in expanded

def test_nsfr_horizon_question_expands_to_causal_financial_terms() -> None:
    expanded = AgentRunner._expand_comparison_retrieval_query(
        "净稳定资金比率（NSFR）为什么要关注一年期稳定资金？"
    )

    assert "one-year time horizon" in expanded
    assert "maturity mismatch" in expanded
    assert "short-term wholesale funding" in expanded
    assert "期限错配" in expanded

def test_financial_metric_evidence_is_ranked_ahead_of_report_directory() -> None:
    evidence = [
        {
            "title": "Basel III Monitoring Report",
            "content": "Previous reports directory and publication dates for Group 1 banks.",
        },
        {
            "title": "Basel III Monitoring Report",
            "content": (
                "The weighted average LCR was 135.0% for Group 1 banks and 191.6% "
                "for Group 2 banks. The weighted average NSFR was 123.8% and 134.2%."
            ),
        },
    ]

    ranked = AgentRunner._prioritize_evidence_for_answer(
        "BIS报告 LCR NSFR 统计对象和具体结果",
        evidence,
    )

    assert "135.0%" in ranked[0]["content"]
    assert "123.8%" in ranked[0]["content"]

def test_runner_supports_multiple_different_tool_iterations() -> None:
    first = RecordingTool("first_tool")
    second = RecordingTool("second_tool")
    llm = ScriptedLLM(
        [
            {"tool_calls": [tool_call("first_tool", {"value": "A"}, "call-a")]},
            {"tool_calls": [tool_call("second_tool", {"value": "B"}, "call-b")]},
            {"content": "组合后的最终回答"},
        ]
    )
    runner = make_runner(llm, [first, second])

    result = runner.run(make_plan(), trace_id="trace-multi")

    assert result.stop_reason == StopReason.FINAL_ANSWER
    assert result.iterations == 3
    assert [record.tool_name for record in result.tool_calls] == [
        "first_tool",
        "second_tool",
    ]
    assert first.calls == [{"value": "A"}]
    assert second.calls == [{"value": "B"}]


def test_runner_stops_immediately_on_final_answer_without_tool_call() -> None:
    llm = ScriptedLLM([{"role": "assistant", "content": "直接回答"}])
    runner = make_runner(llm, [])

    result = runner.run(make_plan(), trace_id="trace-final")

    assert result.stop_reason == StopReason.FINAL_ANSWER
    assert result.iterations == 1
    assert result.tool_calls == []


def test_clarification_plan_skips_llm_and_tools() -> None:
    tool = RecordingTool()
    llm = ScriptedLLM([])
    runner = make_runner(llm, [tool])

    result = runner.run(
        make_plan(
            needs_clarification=True,
            clarification_question="你指的是哪个文档？",
        ),
        trace_id="trace-clarify",
    )

    assert result.stop_reason == StopReason.CLARIFICATION_REQUIRED
    assert result.iterations == 0
    assert result.message == "你指的是哪个文档？"
    assert llm.calls == []
    assert tool.calls == []


def test_repeated_identical_tool_call_is_stopped_before_second_execution() -> None:
    tool = RecordingTool()
    repeated = {"tool_calls": [tool_call("metadata_query", {"value": "same"})]}
    llm = ScriptedLLM([repeated, repeated])
    runner = make_runner(llm, [tool], max_repeated_tool_calls=2)

    result = runner.run(make_plan(), trace_id="trace-repeat")

    assert result.stop_reason == StopReason.REPEATED_TOOL_CALL
    assert result.iterations == 2
    assert tool.calls == [{"value": "same"}]
    assert result.tool_calls[-1].error_code == "repeated_tool_call"


def test_max_iterations_stops_changing_tool_calls() -> None:
    tool = RecordingTool()
    llm = ScriptedLLM(
        [
            {"tool_calls": [tool_call("metadata_query", {"value": "one"}, "one")]},
            {"tool_calls": [tool_call("metadata_query", {"value": "two"}, "two")]},
        ]
    )
    runner = make_runner(llm, [tool], max_iterations=2)

    result = runner.run(make_plan(), trace_id="trace-max")

    assert result.stop_reason == StopReason.MAX_ITERATIONS
    assert result.iterations == 2
    assert len(tool.calls) == 2


def test_low_score_search_result_stops_before_second_llm_call(
    monkeypatch,
) -> None:
    monkeypatch.setattr("agent.runtime.runner.settings.MIN_RETRIEVAL_SCORE", 0.95)
    search = RecordingSearchTool()
    llm = ScriptedLLM(
        [{"tool_calls": [tool_call("search_documents", {"query": "ignored"})]}]
    )
    runner = make_runner(llm, [search])

    result = runner.run(make_plan(), trace_id="trace-low-score")

    assert result.stop_reason == StopReason.NO_RELEVANT_CONTEXT
    assert len(llm.calls) == 1
    assert result.evidence == []


@pytest.mark.parametrize(
    ("response", "error_code"),
    [
        (["not", "an", "object"], "invalid_llm_response"),
        ({"tool_calls": {"not": "a list"}}, "invalid_tool_calls"),
    ],
)
def test_malformed_llm_response_is_a_controlled_error(
    response: Any,
    error_code: str,
) -> None:
    runner = make_runner(ScriptedLLM([response]), [])

    result = runner.run(make_plan(), trace_id="trace-malformed")

    assert result.stop_reason == StopReason.LLM_ERROR
    assert result.error_code == error_code


@pytest.mark.parametrize(
    ("call", "expected_error"),
    [
        (tool_call("missing_tool", {}), "tool_not_found"),
        (tool_call("metadata_query", "{not-json"), "tool arguments are not valid JSON"),
    ],
)
def test_unknown_tool_and_invalid_json_are_controlled_errors(
    call: dict[str, Any],
    expected_error: str,
) -> None:
    llm = ScriptedLLM([{"tool_calls": [call]}])
    runner = make_runner(llm, [RecordingTool()])

    result = runner.run(make_plan(), trace_id="trace-tool-error")

    assert result.stop_reason == StopReason.TOOL_ERROR
    assert expected_error in result.error_code


def test_simple_knowledge_answer_uses_fast_model_after_retrieval() -> None:
    search = RecordingSearchTool()
    planner = ScriptedLLM(
        [{"tool_calls": [tool_call("search_documents", {"query": "ignored"})]}]
    )
    complex_answer = ScriptedLLM([{"content": "complex answer"}])
    fast_answer = ScriptedLLM([{"content": "fast answer [1]"}])
    runner = make_runner(
        planner,
        [search],
        answer_llm=complex_answer,
        fast_answer_llm=fast_answer,
    )

    result = runner.run(make_plan(), trace_id="trace-fast-answer")

    assert result.stop_reason == StopReason.FINAL_ANSWER
    assert result.answer == "fast answer [1]"
    assert len(fast_answer.calls) == 1
    assert complex_answer.calls == []
    answer_messages = fast_answer.calls[0]["messages"]
    assert "Accepted evidence:" in answer_messages[1]["content"]
    assert all("tool_calls" not in message for message in answer_messages)


def test_answer_evidence_prioritizes_directly_named_contract() -> None:
    evidence = [
        {"title": "cp1_cp2_architecture_overview", "chunk_id": "overview"},
        {"title": "conversation_memory_contract", "chunk_id": "contract"},
        {"title": "meeting_minutes", "chunk_id": "meeting"},
    ]

    ranked = AgentRunner._prioritize_evidence_for_answer(
        "Which ConversationMemory field identifies a session?",
        evidence,
    )

    assert [item["chunk_id"] for item in ranked] == ["contract", "overview", "meeting"]
    assert {item["chunk_id"] for item in ranked} == {"overview", "contract", "meeting"}


def test_comparison_answer_uses_fast_model_after_bilateral_retrieval() -> None:
    search = RecordingSearchTool()
    planner = ScriptedLLM(
        [{"tool_calls": [tool_call("search_documents", {"query": "ignored"})]}]
    )
    complex_answer = ScriptedLLM([{"content": "complex comparison [1]"}])
    fast_answer = ScriptedLLM([{"content": "fast answer [1]"}])
    runner = make_runner(
        planner,
        [search],
        answer_llm=complex_answer,
        fast_answer_llm=fast_answer,
    )

    result = runner.run(
        make_plan(intent=QueryIntent.COMPARISON, sub_queries=["A", "B"]),
        trace_id="trace-complex-answer",
    )

    assert result.stop_reason == StopReason.FINAL_ANSWER
    assert result.answer == "fast answer [1]"
    assert complex_answer.calls == []
    assert len(fast_answer.calls) == 1


def test_single_planned_sub_query_stays_on_complex_model() -> None:
    search = RecordingSearchTool()
    planner = ScriptedLLM(
        [{"tool_calls": [tool_call("search_documents", {"query": "ignored"})]}]
    )
    complex_answer = ScriptedLLM([{"content": "complex planned answer [1]"}])
    fast_answer = ScriptedLLM([{"content": "fast answer [1]"}])
    runner = make_runner(
        planner,
        [search],
        answer_llm=complex_answer,
        fast_answer_llm=fast_answer,
    )

    result = runner.run(
        make_plan(sub_queries=["one required aspect"]),
        trace_id="trace-single-sub-query",
    )

    assert result.stop_reason == StopReason.FINAL_ANSWER
    assert result.answer == "complex planned answer [1]"
    assert len(complex_answer.calls) == 1
    assert fast_answer.calls == []


def test_multi_aspect_flow_question_stays_on_complex_model_without_sub_queries() -> None:
    search = RecordingSearchTool()
    planner = ScriptedLLM(
        [{"tool_calls": [tool_call("search_documents", {"query": "ignored"})]}]
    )
    complex_answer = ScriptedLLM([{"content": "complete flow answer [1]"}])
    fast_answer = ScriptedLLM([{"content": "fast answer [1]"}])
    runner = make_runner(
        planner,
        [search],
        answer_llm=complex_answer,
        fast_answer_llm=fast_answer,
    )
    plan = make_plan()
    plan.original_query = "问答请求从进入系统到返回答案会经过哪些核心步骤？"
    plan.standalone_query = plan.original_query

    result = runner.run(plan, trace_id="trace-multi-aspect-flow")

    assert result.stop_reason == StopReason.FINAL_ANSWER
    assert result.answer == "complete flow answer [1]"
    assert len(complex_answer.calls) == 1
    assert fast_answer.calls == []


def test_fast_answer_failure_falls_back_to_complex_model() -> None:
    search = RecordingSearchTool()
    planner = ScriptedLLM(
        [{"tool_calls": [tool_call("search_documents", {"query": "ignored"})]}]
    )
    fast_answer = ScriptedLLM([RuntimeError("fast model unavailable")])
    complex_answer = ScriptedLLM([{"content": "fallback answer [1]"}])
    runner = make_runner(
        planner,
        [search],
        answer_llm=complex_answer,
        fast_answer_llm=fast_answer,
    )

    result = runner.run(make_plan(), trace_id="trace-answer-fallback")

    assert result.stop_reason == StopReason.FINAL_ANSWER
    assert result.answer == "fallback answer [1]"
    assert len(fast_answer.calls) == 1
    assert len(complex_answer.calls) == 1


def test_complex_answer_failure_falls_back_to_fast_model_once() -> None:
    search = RecordingSearchTool()
    planner = ScriptedLLM(
        [{"tool_calls": [tool_call("search_documents", {"query": "ignored"})]}]
    )
    complex_answer = ScriptedLLM([RuntimeError("complex model unavailable")])
    fast_answer = ScriptedLLM([{"content": "fast fallback comparison [1]"}])
    runner = make_runner(
        planner,
        [search],
        answer_llm=complex_answer,
        fast_answer_llm=fast_answer,
    )

    result = runner.run(
        make_plan(intent=QueryIntent.SUMMARIZATION, sub_queries=["A", "B"]),
        trace_id="trace-complex-fast-fallback",
    )

    assert result.stop_reason == StopReason.FINAL_ANSWER
    assert result.answer == "fast fallback comparison [1]"
    assert len(complex_answer.calls) == 1
    assert len(fast_answer.calls) == 1

def test_documented_component_multi_aspect_question_uses_fast_model() -> None:
    search = RecordingSearchTool()
    planner = ScriptedLLM([{"tool_calls": [tool_call("search_documents", {"query": "ignored"})]}])
    complex_answer = ScriptedLLM([{"content": "complex [1]"}])
    fast_answer = ScriptedLLM([{"content": "fast ToolExecutor answer [1]"}])
    runner = make_runner(planner, [search], answer_llm=complex_answer, fast_answer_llm=fast_answer)
    plan = make_plan()
    plan.original_query = "ToolExecutor如何校验并执行工具调用，失败时如何返回？"
    plan.standalone_query = plan.original_query

    result = runner.run(plan, trace_id="trace-component-fast")

    assert result.stop_reason == StopReason.FINAL_ANSWER
    assert result.answer == "fast ToolExecutor answer [1]"
    assert len(fast_answer.calls) == 1
    assert complex_answer.calls == []
