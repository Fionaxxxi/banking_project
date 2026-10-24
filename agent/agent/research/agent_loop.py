from __future__ import annotations

import asyncio
import json
import logging
import os
from uuid import uuid4

from agent.authz import AccessContext
from agent.authz.context import current_access_context
from agent.evidence.store import ResearchEvidence
from agent.llm.llm_client import LLMClient
from agent.tools.executor import ToolExecutor
from agent.tools.registry import ToolRegistryAdapter
from toolset.tool_layer.registry import ToolRegistry


logger = logging.getLogger(__name__)


class ResearchTaskAgent:
    """Bounded ReAct loop for one persisted ResearchTask."""

    def __init__(self, evidence_store):
        self.evidence_store = evidence_store
        self.registry = ToolRegistry()
        self.adapter = ToolRegistryAdapter(self.registry)
        model = os.getenv("RESEARCH_MODEL", "").strip() or None
        self.llm = LLMClient(model=model)
        self.max_steps = max(1, min(int(os.getenv("RESEARCH_AGENT_MAX_STEPS", "4")), 8))

    async def run(self, job, task) -> list[str]:
        context = AccessContext(
            user_id=job.request.user_id,
            tenant_id=job.request.tenant_id,
            roles=set(job.request.requester_roles or ["analyst"]),
            permissions={"*"},
            trace_id=job.research_id,
        )
        token = current_access_context.set(context)
        try:
            return await asyncio.to_thread(self._run_sync, job, task, context)
        finally:
            current_access_context.reset(token)

    def _run_sync(self, job, task, context: AccessContext) -> list[str]:
        allowed_names = [name for name in task.planned_tools if self.registry.get_tool(name)]
        from .resources import active_budget
        if active_budget.get() is not None:
            allowed_names = [n for n in allowed_names if n in {'search_documents','get_document','search_tables','wiki_search','wiki_read_page','wiki_read_sources','wiki_search_evidence','query_table_cells','calculate_from_evidence','inspect_document_region'}]
        if not allowed_names:
            if active_budget.get() is not None:
                # Never add a tool that was absent from the approved plan.
                return []
            allowed_names = ["search_documents"]
        schemas = [schema for schema in self.registry.get_tool_schemas() if schema.get("function", {}).get("name") in allowed_names]
        prior = self._prior_evidence(job, task)
        messages = [
            {"role": "system", "content": (
                "你是金融企业 Deep Research 的任务执行 Agent。通过工具完成任务，不得编造事实。"
                "先检索，再根据观察决定是否读取原文、检索表格、计算或比较。只调用提供的工具；"
                "每次工具调用参数必须满足 schema。证据足够后停止调用并简要说明完成情况。"
                "模型文字不是证据，最终结论必须引用工具返回的文档证据。"
            )},
            {"role": "user", "content": json.dumps({
                "research_objective": job.plan.objective,
                "task": task.question,
                "purpose": task.purpose,
                "expected_output": task.expected_output,
                "verification_steps": task.verification_steps,
                "approved_sources": task.source_scope or job.plan.source_scope,
                "prior_evidence": prior,
                "tool_budget": task.max_searches,
            }, ensure_ascii=False)},
        ]
        evidence_ids: list[str] = []
        executor = ToolExecutor(self.adapter, access_context=context)
        calls_used = 0
        for step in range(1, self.max_steps + 1):
            try:
                response = self.llm.chat(messages, tools=schemas, max_tokens=1600, temperature=0.1)
            except Exception as exc:
                from .resources import BudgetExceeded
                if isinstance(exc, BudgetExceeded): raise
                logger.warning(
                    "[RESEARCH_AGENT_LOOP_FALLBACK] research_id=%s task_id=%s error=%s",
                    job.research_id, task.task_id, exc.__class__.__name__,
                )
                break
            tool_calls = response.get("tool_calls") or []
            messages.append({key: value for key, value in response.items() if key in {"role", "content", "tool_calls"}})
            if not tool_calls:
                break
            for call in tool_calls:
                if calls_used >= task.max_searches:
                    break
                function = call.get("function") or {}
                name = str(function.get("name") or "")
                if name not in allowed_names:
                    continue
                result = executor.execute(
                    tool_call_id=str(call.get("id") or f"research-{uuid4().hex[:10]}"),
                    tool_name=name,
                    arguments=function.get("arguments") or {},
                    trace_id=job.research_id,
                    retrieval_attempt=min(step, 2),
                    access_context=context,
                )
                calls_used += 1
                if name=='inspect_document_region' and result.success and result.data:
                    from .visual_observations import await_observation
                    observation=await_observation(result.data)
                    job.vision_observations.append(observation)
                    result.data=dict(result.data,derived_observation=observation,citation_authority=False)
                task.tool_trace.append({
                    "step": step, "tool": name, "success": result.success,
                    "elapsed_ms": result.elapsed_ms, "evidence_count": len(result.evidence),
                    "error_code": result.error_code,
                })
                new_ids = self._persist_result(job, task, name, result)
                evidence_ids.extend(new_ids)
                observation = {
                    "success": result.success,
                    "error": result.error_message,
                    "data": result.data,
                    "evidence": [item.model_dump(mode="json") for item in result.evidence[:8]],
                }
                messages.append({"role": "tool", "tool_call_id": call.get("id"), "content": json.dumps(observation, ensure_ascii=False)[:16000]})
            if calls_used >= task.max_searches:
                break

        if not evidence_ids and "search_documents" in allowed_names and calls_used < task.max_searches:
            fallback = executor.execute(
                tool_call_id=f"fallback-{uuid4().hex[:10]}", tool_name="search_documents",
                arguments={"query": task.question, "top_k": min(task.max_searches, 5), "mode": "hybrid"},
                trace_id=job.research_id, retrieval_attempt=1, access_context=context,
            )
            task.tool_trace.append({
                "step": self.max_steps + 1, "tool": "search_documents", "success": fallback.success,
                "elapsed_ms": fallback.elapsed_ms, "evidence_count": len(fallback.evidence),
                "error_code": fallback.error_code, "fallback": True,
            })
            evidence_ids.extend(self._persist_result(job, task, "search_documents", fallback))
        logger.info("[RESEARCH_AGENT_LOOP] research_id=%s task_id=%s calls=%s evidence=%s", job.research_id, task.task_id, calls_used, len(evidence_ids))
        return list(dict.fromkeys(evidence_ids))

    def _persist_result(self, job, task, tool_name, result) -> list[str]:
        ids = []
        for item in result.structured_evidence:
            payload=item.model_dump(mode='json')
            sources=payload.get('sources') or [payload['source']]
            derived=payload['evidence_kind']=='calculation'
            evidence=self.evidence_store.create(job.research_id,task.task_id,
                'evidence://'+payload['evidence_id'],json.dumps(payload,ensure_ascii=False),
                title=payload['evidence_kind'],source_type='derived' if derived else 'document',
                metadata={'tool':tool_name,'dependencies':sources,'structured_evidence':payload,
                          'citation_authority':not derived})
            job.evidence_payloads[evidence.evidence_id]=evidence.model_dump(mode='json')
            ids.append(evidence.evidence_id)
        for item in result.evidence:
            evidence = self.evidence_store.create(
                job.research_id, task.task_id,
                item.source_url or f"document://{item.doc_id}", item.content,
                title=item.title, source_type="web" if item.retrieval_mode == "web" else "document",
                metadata={"doc_id": item.doc_id, "chunk_id": item.chunk_id, "score": item.score, "tool": tool_name,
                          "source":item.source.model_dump(mode='json') if item.source else None,
                          "source_regions":[r.model_dump(mode='json') for r in item.source_regions]},
            )
            job.evidence_payloads[evidence.evidence_id] = evidence.model_dump(mode="json")
            ids.append(evidence.evidence_id)
        if result.success and result.data and not result.evidence and tool_name in {"calculate", "compare_evidence", "generate_report"}:
            rendered = json.dumps(result.data, ensure_ascii=False, indent=2)[:12000]
            evidence = self.evidence_store.add(ResearchEvidence(
                evidence_id=f"tool-{uuid4().hex[:16]}", research_id=job.research_id, task_id=task.task_id,
                source_type="derived", canonical_uri=f"tool://{tool_name}", title=f"{tool_name} 工具结果",
                excerpt=rendered, trust_level="derived", metadata={"tool": tool_name},
            ))
            job.evidence_payloads[evidence.evidence_id] = evidence.model_dump(mode="json")
            ids.append(evidence.evidence_id)
        return ids

    def _prior_evidence(self, job, task) -> list[dict]:
        dependency_ids = set(task.dependencies)
        rows = []
        for candidate in job.plan.tasks:
            if candidate.task_id not in dependency_ids:
                continue
            for evidence_id in candidate.evidence_ids[:6]:
                evidence = self.evidence_store.get(evidence_id)
                if evidence is None and evidence_id in job.evidence_payloads:
                    evidence = ResearchEvidence.model_validate(job.evidence_payloads[evidence_id])
                    self.evidence_store.add(evidence)
                if evidence:
                    rows.append({"evidence_id": evidence_id, "title": evidence.title, "excerpt": evidence.excerpt[:1200], "source": evidence.canonical_uri})
        return rows[:12]
