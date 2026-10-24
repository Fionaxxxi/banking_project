"""Cross-component Agent orchestration for the CP2 request lifecycle."""

from dataclasses import dataclass
import time
from typing import Any

from agent.config.settings import settings
from agent.evidence import CitationChecker, CitationCheckResult, EvidenceGate
from agent.memory import ConversationMemory
from agent.policy import IntentPolicyRouter
from agent.query import QueryUnderstanding
from agent.query.subquery_router import SubQueryRouter
from agent.retrieval import CorrectiveRetrievalPlanner
from agent.runtime import AgentRunResult, AgentRunner
from agent.schemas.chat import ChatRequest, Citation
from agent.schemas.intent_policy import IntentPolicy
from agent.schemas.query_plan import QueryPlan
from agent.schemas.subquery_routing import SubQueryRoutingResult
from agent.schemas.tool_execution import Evidence
from agent.tools import ToolExecutor


@dataclass(frozen=True)
class OrchestrationResult:
    """All internal artifacts produced by one orchestrated request."""

    query_plan: QueryPlan
    policy: IntentPolicy
    run_result: AgentRunResult
    history: list[dict[str, Any]]
    retrieval_mode: str
    top_k: int
    subquery_routing: SubQueryRoutingResult
    performance_metrics: dict[str, float]


class AgentOrchestrator:
    """Coordinate memory, query understanding, policy, and runtime execution.

    The orchestrator deliberately owns the order of cross-workstream calls.
    Individual components remain injectable so unit tests and future backends
    can replace them without changing the public Chat API.
    """

    def __init__(
        self,
        *,
        memory: ConversationMemory,
        query_understanding: QueryUnderstanding,
        policy_router: IntentPolicyRouter,
        runner: AgentRunner,
        tool_executor: ToolExecutor,
        evidence_gate: EvidenceGate,
        corrective_retrieval: CorrectiveRetrievalPlanner,
        citation_checker: CitationChecker,
        subquery_router: SubQueryRouter | None = None,
    ) -> None:
        self.memory = memory
        self.query_understanding = query_understanding
        self.policy_router = policy_router
        self.runner = runner
        self.tool_executor = tool_executor
        self.evidence_gate = evidence_gate
        self.corrective_retrieval = corrective_retrieval
        self.citation_checker = citation_checker
        classifier = getattr(query_understanding, "intent_classifier", None)
        self.subquery_router = subquery_router
        if self.subquery_router is None and classifier is not None:
            self.subquery_router = SubQueryRouter(classifier, policy_router)

    def run(
        self,
        request: ChatRequest,
        *,
        trace_id: str,
        query_plan: QueryPlan | None = None,
    ) -> OrchestrationResult:
        """Run the complete CP2 Agent pipeline for one Chat request."""

        started = time.perf_counter()
        history = self._read_history(request.session_id, request.query)
        memory_context_ms = (time.perf_counter() - started) * 1000

        started = time.perf_counter()
        plan = self._resolve_query_plan(request, query_plan, history)
        from agent.knowledge.runtime import current_manifest
        from agent.knowledge.models import AuthorizedManifest
        manifest=current_manifest.get()
        plan.authorized_manifest=AuthorizedManifest.model_validate(manifest) if manifest is not None else None
        query_understanding_ms = (time.perf_counter() - started) * 1000

        started = time.perf_counter()
        policy = self.policy_router.route(plan)
        policy_routing_ms = (time.perf_counter() - started) * 1000

        started = time.perf_counter()
        subquery_routing = (
            self.subquery_router.route(plan)
            if self.subquery_router is not None
            else SubQueryRoutingResult(is_complex=len(plan.sub_queries) >= 2)
        )
        subquery_routing_ms = (time.perf_counter() - started) * 1000
        retrieval_mode, top_k = self._effective_retrieval_options(
            request,
            policy,
        )
        is_first = request.is_first_message if request.is_first_message is not None else (len(history) == 0)
        started = time.perf_counter()
        run_result = self.runner.run(
            plan,
            policy=policy,
            tool_executor=self.tool_executor,
            evidence_gate=self.evidence_gate,
            corrective_retrieval=self.corrective_retrieval,
            history=history,
            trace_id=trace_id,
            mode=retrieval_mode,
            top_k=top_k,
            is_first_message=is_first,
        )
        agent_runtime_ms = (time.perf_counter() - started) * 1000
        return OrchestrationResult(
            query_plan=plan,
            policy=policy,
            run_result=run_result,
            history=history,
            retrieval_mode=retrieval_mode,
            top_k=top_k,
            subquery_routing=subquery_routing,
            performance_metrics={
                "memory_context_ms": round(memory_context_ms, 2),
                "query_understanding_ms": round(query_understanding_ms, 2),
                "policy_routing_ms": round(policy_routing_ms, 2),
                "subquery_routing_ms": round(subquery_routing_ms, 2),
                "agent_runtime_ms": round(agent_runtime_ms, 2),
            },
        )

    def validate_citations(
        self,
        answer: str,
        citations: list[Citation],
        evidence: list[dict[str, Any]],
    ) -> CitationCheckResult:
        """Validate the public citations against request-local Evidence."""

        typed_evidence: list[Evidence] = []
        for item in evidence:
            try:
                typed_evidence.append(Evidence.model_validate(item))
            except (TypeError, ValueError):
                # Legacy/direct Runner calls may return CP1-shaped evidence.
                # The normal orchestrated path always returns typed Evidence.
                continue
        return self.citation_checker.validate(answer, citations, typed_evidence)

    def _read_history(self, session_id: str | None, query: str = "") -> list[dict[str, Any]]:
        from agent.knowledge import memory_v5
        if memory_v5.enabled() and session_id:
            from agent.knowledge.runtime import catalog
            from agent.authz.context import current_access_context
            return memory_v5.context(catalog(),current_access_context.get(),session_id)
        from agent.knowledge.runtime import history_allowed
        if not history_allowed(session_id):return []
        if not settings.MEMORY_ENABLED or not session_id:
            return []
        from agent.knowledge.runtime import current_manifest
        if current_manifest.get() is not None:
            # Unversioned long-term facts/summaries are quarantined until their
            # later-stage lineage adapter exists. Session leaves were checked above.
            return self.memory.get_messages(session_id)
        if hasattr(self.memory, "get_context_messages"):
            return self.memory.get_context_messages(session_id, query)
        return self.memory.get_messages(session_id)

    def _resolve_query_plan(
        self,
        request: ChatRequest,
        query_plan: QueryPlan | None,
        history: list[dict[str, Any]],
    ) -> QueryPlan:
        if query_plan is not None:
            return self._merge_request_constraints(request, query_plan)

        analyzed_plan = self.query_understanding.analyze(
            request.query,
            history,
            filters=request.filters,
        )
        return self._merge_request_constraints(request, analyzed_plan)

    @staticmethod
    def _merge_request_constraints(
        request: ChatRequest,
        query_plan: QueryPlan,
    ) -> QueryPlan:
        if query_plan.original_query != request.query:
            raise ValueError(
                "QueryPlan.original_query must exactly match ChatRequest.query"
            )

        merged_filters = dict(query_plan.filters)
        for key, value in (request.filters or {}).items():
            if key in merged_filters and merged_filters[key] != value:
                raise ValueError(f"conflicting hard filter: {key}")
            merged_filters[key] = value
        return query_plan.model_copy(update={"filters": merged_filters})

    @staticmethod
    def _effective_retrieval_options(
        request: ChatRequest,
        policy: IntentPolicy,
    ) -> tuple[str, int]:
        if policy.retrieval_strategy == "none":
            return request.retrieval_mode, 0

        # The request may lower top_k, while the policy remains the upper bound.
        top_k = min(request.top_k, policy.top_k) if policy.top_k else 0
        if top_k < 1:
            top_k = 1

        # Hybrid is the general default; specialized policies (e.g. document
        # search) are allowed to select their own retrieval strategy.
        mode = (
            policy.retrieval_strategy
            if policy.retrieval_strategy != "hybrid"
            else request.retrieval_mode
        )
        return mode, top_k
