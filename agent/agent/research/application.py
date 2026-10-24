from __future__ import annotations
import asyncio
import json
import logging
import os
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from .schemas import *
from .store import ResearchStore
from .planner import ResearchPlanner, PlanValidator
from .scheduler import DagScheduler
from agent.evidence.store import EvidenceStore
from agent.evidence.store import ResearchEvidence
from agent.webresearch import WebResearchClient
from .governance import classify_failure


logger = logging.getLogger(__name__)


class ResearchApplication:
    def __init__(self, *, store: ResearchStore | None = None, evidence_store: EvidenceStore | None = None, web_client: WebResearchClient | None = None, lease_manager=None):
        self.store = store or ResearchStore(); self.evidence_store = evidence_store or EvidenceStore()
        self.web_client = web_client or WebResearchClient()
        self.planner = ResearchPlanner(); self.validator = PlanValidator(); self.scheduler = DagScheduler()
        self._tasks: dict[str, asyncio.Task] = {}
        self.worker_id = f"worker-{uuid4().hex[:12]}"
        self.lease_manager = lease_manager
        if self.lease_manager is None and os.getenv("REDIS_URL", "").strip():
            try:
                from .production import RedisResearchLease
                self.lease_manager = RedisResearchLease(os.getenv("REDIS_URL"), lease_seconds=int(os.getenv("RESEARCH_LEASE_SECONDS", "120")))
            except (ImportError, ModuleNotFoundError):
                self.lease_manager = None

    def create(self, request: ResearchRequest) -> ResearchJob:
        if any(s.source_scope != 'enterprise' for s in request.knowledge_sources):
            if any(s.lower() not in {'local','enterprise','private','mixed'} for s in request.source_scope):
                raise ValueError('private_external_research_forbidden')
            request = request.model_copy(update={'require_approval':True,'require_evidence_approval':True,'require_report_approval':True,'source_scope':['local']})
        rid = f"research-{uuid4().hex[:12]}"
        job = ResearchJob(research_id=rid, request=request, status=ResearchStatus.PLANNING)
        job.plan = self.planner.create(rid, request.query, request.source_scope)
        self._bound_plan(job.plan,request)
        job.approved_source_scope = list(job.plan.source_scope)
        job.budget_usage.approved_searches = job.plan.max_total_searches
        errors = self.validator.validate(job.plan)
        if errors: job.status = ResearchStatus.FAILED; job.error = ";".join(errors)
        elif request.require_approval:
            self._request_plan_approval(job)
        else: job.status = ResearchStatus.READY
        self.store.save(job); self.store.emit(ResearchEvent(event="plan_ready", research_id=rid, status=job.status, data={"task_count": len(job.plan.tasks)}))
        return job

    def approve(self, research_id: str, *, actor_user_id: str = "system", comment: str = "", expected_version: int | None = None) -> ResearchJob:
        job = self._required(research_id)
        if job.status != ResearchStatus.AWAITING_APPROVAL: raise ValueError("job is not awaiting approval")
        if job.plan is None: raise ValueError("research plan is missing")
        if expected_version is not None and job.plan.version != expected_version: raise ValueError("plan_version_conflict")
        if job.approval_stage == ApprovalStage.SCOPE_CHANGE:
            return self._approve_scope_change(job, actor_user_id=actor_user_id, comment=comment)
        if job.approval_stage == ApprovalStage.EVIDENCE_REVIEW:
            return self._approve_evidence(job, actor_user_id=actor_user_id, comment=comment)
        if job.approval_stage == ApprovalStage.FINAL_REPORT:
            return self._approve_final_report(job, actor_user_id=actor_user_id, comment=comment)
        before = job.plan.version
        job.approved_plan_version = before
        job.approved_source_scope = list(job.plan.source_scope)
        job.budget_usage.approved_searches = job.plan.max_total_searches
        job.approval_history.append(ResearchApprovalRecord(
            approval_id=job.approval_request_id,
            decision=ApprovalDecision.APPROVE,
            actor_user_id=actor_user_id,
            comment=comment,
            before_plan_version=before,
            after_plan_version=before,
        ))
        job.approval_stage = None
        job.approval_request_id = ""
        job.plan.status = "approved"
        job.status = ResearchStatus.READY
        self.store.save(job)
        self.store.emit(ResearchEvent(event="approved", research_id=research_id, status=job.status, data={"plan_version": before, "actor_user_id": actor_user_id}))
        return job

    def update_plan(self, research_id: str, patch: ResearchPlanPatch, *, actor_user_id: str) -> ResearchJob:
        job = self._required(research_id)
        if job.status != ResearchStatus.AWAITING_APPROVAL or job.approval_stage != ApprovalStage.PLAN:
            raise ValueError("job is not awaiting plan approval")
        if job.plan is None: raise ValueError("research plan is missing")
        if job.plan.version != patch.expected_version: raise ValueError("plan_version_conflict")
        updates = patch.model_dump(exclude={"expected_version"}, exclude_none=True)
        candidate = ResearchPlan.model_validate({**job.plan.model_dump(mode="python"), **updates})
        self._bound_plan(candidate,job.request)
        candidate.version = job.plan.version + 1
        candidate.status = "draft"
        errors = self.validator.validate(candidate)
        if errors: raise ValueError(";".join(errors))
        job.plan = candidate
        self.store.save(job)
        self.store.emit(ResearchEvent(event="plan_updated", research_id=research_id, status=job.status, data={"plan_version": candidate.version, "actor_user_id": actor_user_id}))
        return job

    def replan(self, research_id: str, *, actor_user_id: str, expected_version: int, query: str | None = None, comment: str = "") -> ResearchJob:
        job = self._required(research_id)
        if job.status != ResearchStatus.AWAITING_APPROVAL or job.plan is None:
            raise ValueError("job is not awaiting plan approval")
        if job.plan.version != expected_version: raise ValueError("plan_version_conflict")
        before = job.plan.version
        objective = (query or job.plan.objective).strip()
        new_plan = self.planner.create(research_id, objective, job.plan.source_scope, guidance=comment)
        self._bound_plan(new_plan,job.request)
        new_plan.version = before + 1
        errors = self.validator.validate(new_plan)
        if errors: raise ValueError(";".join(errors))
        job.approval_history.append(ResearchApprovalRecord(
            approval_id=job.approval_request_id,
            decision=ApprovalDecision.REPLAN,
            actor_user_id=actor_user_id,
            comment=comment,
            before_plan_version=before,
            after_plan_version=new_plan.version,
        ))
        job.plan = new_plan
        job.replan_count += 1
        self._request_plan_approval(job)
        self.store.save(job)
        self.store.emit(ResearchEvent(event="plan_replanned", research_id=research_id, status=job.status, data={"plan_version": new_plan.version, "actor_user_id": actor_user_id}))
        return job

    def reject(self, research_id: str, *, actor_user_id: str, expected_version: int, comment: str = "") -> ResearchJob:
        job = self._required(research_id)
        if job.status != ResearchStatus.AWAITING_APPROVAL or job.plan is None:
            raise ValueError("job is not awaiting plan approval")
        if job.plan.version != expected_version: raise ValueError("plan_version_conflict")
        job.approval_history.append(ResearchApprovalRecord(
            approval_id=job.approval_request_id,
            stage=job.approval_stage or ApprovalStage.PLAN,
            decision=ApprovalDecision.REJECT,
            actor_user_id=actor_user_id,
            comment=comment,
            before_plan_version=job.plan.version,
            after_plan_version=job.plan.version,
        ))
        job.approval_stage = None
        job.approval_request_id = ""
        job.pending_change = None
        job.status = ResearchStatus.CANCELLED
        self.store.save(job)
        self.store.emit(ResearchEvent(event="approval_rejected", research_id=research_id, status=job.status, message=comment, data={"actor_user_id": actor_user_id}))
        return job

    def decide(self, research_id: str, decision: ResearchApprovalDecision, *, actor_user_id: str) -> ResearchJob:
        current = self._required(research_id)
        if decision.idempotency_key and decision.idempotency_key in current.processed_decision_keys:
            return current
        if current.approval_stage == ApprovalStage.SCOPE_CHANGE:
            if decision.decision == ApprovalDecision.APPROVE:
                return self._remember_decision(self.approve(research_id, actor_user_id=actor_user_id, comment=decision.comment, expected_version=decision.expected_version), decision.idempotency_key)
            if decision.decision == ApprovalDecision.CONTINUE_WITH_GAPS:
                return self._remember_decision(self._continue_with_gaps(current, actor_user_id=actor_user_id, comment=decision.comment, expected_version=decision.expected_version), decision.idempotency_key)
            if decision.decision == ApprovalDecision.REJECT:
                return self._remember_decision(self.reject(research_id, actor_user_id=actor_user_id, expected_version=decision.expected_version, comment=decision.comment), decision.idempotency_key)
            raise ValueError("unsupported scope approval decision")
        if current.approval_stage == ApprovalStage.EVIDENCE_REVIEW:
            result = self._decide_evidence(current, decision, actor_user_id)
            return self._remember_decision(result, decision.idempotency_key)
        if current.approval_stage == ApprovalStage.FINAL_REPORT:
            result = self._decide_final_report(current, decision, actor_user_id)
            return self._remember_decision(result, decision.idempotency_key)
        if decision.decision == ApprovalDecision.APPROVE:
            if decision.plan_patch is not None:
                job = self.update_plan(research_id, decision.plan_patch, actor_user_id=actor_user_id)
                expected_version = job.plan.version
            else:
                expected_version = decision.expected_version
            return self._remember_decision(self.approve(research_id, actor_user_id=actor_user_id, comment=decision.comment, expected_version=expected_version), decision.idempotency_key)
        if decision.decision == ApprovalDecision.REVISE:
            if decision.plan_patch is None: raise ValueError("plan_patch is required for revise")
            before = decision.plan_patch.expected_version
            job = self.update_plan(research_id, decision.plan_patch, actor_user_id=actor_user_id)
            job.approval_history.append(ResearchApprovalRecord(
                approval_id=job.approval_request_id,
                decision=ApprovalDecision.REVISE,
                actor_user_id=actor_user_id,
                comment=decision.comment,
                before_plan_version=before,
                after_plan_version=job.plan.version,
            ))
            self.store.save(job)
            return self._remember_decision(job, decision.idempotency_key)
        if decision.decision == ApprovalDecision.REPLAN:
            return self._remember_decision(self.replan(research_id, actor_user_id=actor_user_id, expected_version=decision.expected_version, query=decision.replan_query, comment=decision.comment), decision.idempotency_key)
        if decision.decision == ApprovalDecision.REJECT:
            return self._remember_decision(self.reject(research_id, actor_user_id=actor_user_id, expected_version=decision.expected_version, comment=decision.comment), decision.idempotency_key)
        raise ValueError("unsupported approval decision")

    def start(self, research_id: str) -> ResearchJob:
        """Queue a job externally in production, or run in-process for local development."""
        job = self._required(research_id)
        existing = self._tasks.get(research_id)
        if existing and not existing.done():
            return job
        if job.status not in {ResearchStatus.READY, ResearchStatus.RESEARCHING}:
            raise ValueError("job is not ready")
        job.run_generation += 1
        distributed = os.getenv("RESEARCH_EXECUTION_MODE", "local").strip().lower() == "distributed"
        self.store.save(job, outbox_event="research_job_ready" if distributed else None)
        self.store.emit(ResearchEvent(event="job_queued", research_id=research_id, status=job.status))
        if distributed:
            return job
        task = asyncio.create_task(self._run_with_lease(research_id), name=f"research:{research_id}")
        self._tasks[research_id] = task
        task.add_done_callback(lambda _task: self._tasks.pop(research_id, None))
        return job

    def _remember_decision(self, job: ResearchJob, key: str) -> ResearchJob:
        if key and key not in job.processed_decision_keys:
            job.processed_decision_keys.append(key)
            job.processed_decision_keys = job.processed_decision_keys[-100:]
            self.store.save(job)
        return job

    async def _run_with_lease(self, research_id: str) -> ResearchJob:
        if self.lease_manager is None:
            return await self.run(research_id)
        if not await self.lease_manager.acquire(research_id, self.worker_id):
            self.store.emit(ResearchEvent(event="execution_lease_contended", research_id=research_id, status=self._required(research_id).status))
            return self._required(research_id)
        stop = asyncio.Event()
        async def heartbeat():
            while not stop.is_set():
                try:
                    await asyncio.wait_for(stop.wait(), timeout=max(5, self.lease_manager.lease_seconds // 3))
                except asyncio.TimeoutError:
                    if not await self.lease_manager.heartbeat(research_id, self.worker_id):
                        return
        beat = asyncio.create_task(heartbeat())
        try:
            return await self.run(research_id)
        finally:
            stop.set(); beat.cancel()
            with suppress(asyncio.CancelledError): await beat
            await self.lease_manager.release(research_id, self.worker_id)

    def cancel(self, research_id: str) -> ResearchJob:
        job = self._required(research_id)
        task = self._tasks.get(research_id)
        if task and not task.done():
            task.cancel()
        job.status = ResearchStatus.CANCELLED
        self.store.save(job)
        self.store.emit(ResearchEvent(event="job_cancelled", research_id=research_id, status=job.status))
        return job

    async def run(self, research_id: str, worker=None) -> ResearchJob:
        from agent.knowledge.runtime import enabled,current_manifest,check
        if not enabled():return await self._run_scoped(research_id,worker)
        from agent.authz.context import current_access_context
        from agent.authz.models import AccessContext
        import time
        job=self._required(research_id)
        if not job.request.knowledge_sources:raise ValueError('source_unverified')
        access=current_access_context.set(AccessContext(user_id=job.request.user_id,tenant_id=job.request.tenant_id,roles=set(job.request.requester_roles)))
        manifest=current_manifest.set({'sources':[s.model_dump() for s in job.request.knowledge_sources],'expires_at_ms':int(time.time()*1000)+300000})
        from .resources import active_budget, configure, usage
        budget = None
        try:
            check()
            if os.getenv('KNOWLEDGE_RESEARCH_V5_ENABLED','false').lower() == 'true':
                configure(job)
                budget = active_budget.set(research_id)
            result=await self._run_scoped(research_id,worker)
            check()
            if budget is not None:
                result.resource_usage = usage(result)
            return result
        finally:
            if budget is not None: active_budget.reset(budget)
            current_manifest.reset(manifest)
            current_access_context.reset(access)

    async def _run_scoped(self, research_id: str, worker=None) -> ResearchJob:
        job = self._required(research_id)
        if job.status not in {ResearchStatus.READY, ResearchStatus.RESEARCHING}: raise ValueError("job is not ready")
        job.status = ResearchStatus.RESEARCHING; self.store.save(job)
        self.store.emit(ResearchEvent(event="job_started", research_id=research_id, status=job.status))
        worker = worker or self._default_worker
        try:
            while job.execution_phase == "research":
                ready = self.scheduler.ready_tasks(job.plan)
                if not ready: break
                batch = ready[:job.plan.max_parallel_tasks]
                requested_sources = sorted({scope for task in batch for scope in (task.source_scope or job.plan.source_scope)})
                unapproved_sources = sorted(set(requested_sources) - set(job.approved_source_scope))
                batch_searches = sum(task.max_searches for task in batch)
                requested_budget = job.budget_usage.consumed_searches + batch_searches
                if not job.continue_with_gaps and (unapproved_sources or requested_budget > job.budget_usage.approved_searches):
                    self._request_scope_approval(job, unapproved_sources, requested_budget, [task.task_id for task in ready])
                    job.checkpoint_id = self.store.checkpoint(job)
                    self.store.save(job)
                    self.store.emit(ResearchEvent(event="scope_change_requested", research_id=research_id, status=job.status, data=job.pending_change.model_dump(mode="json")))
                    return job
                if job.continue_with_gaps and requested_budget > job.budget_usage.approved_searches:
                    break
                for task in batch:
                    task.status = TaskStatus.RUNNING
                    self.store.emit(ResearchEvent(event="task_started", research_id=research_id, status=job.status, data={"task_id": task.task_id, "question": task.question}))
                results = await asyncio.gather(*(worker(job, task) for task in batch), return_exceptions=True)
                for task, result in zip(batch, results):
                    task.attempts += 1
                    from .resources import BudgetExceeded
                    if isinstance(result, BudgetExceeded):
                        task.status = TaskStatus.PENDING
                        continue
                    if isinstance(result, Exception):
                        task.status = TaskStatus.FAILED; task.critical = False
                        self.store.emit(ResearchEvent(event="task_failed", research_id=research_id, status=job.status, message=str(result), data={"task_id": task.task_id}))
                    else:
                        task.status = TaskStatus.SUCCEEDED; task.evidence_ids.extend(result or [])
                        job.budget_usage.consumed_searches += task.max_searches
                        if any(str(scope).lower() in {"web", "internet", "web_research"} for scope in (task.source_scope or job.plan.source_scope)):
                            job.budget_usage.external_searches += 1
                        self.store.emit(ResearchEvent(event="task_completed", research_id=research_id, status=job.status, data={"task_id": task.task_id, "evidence_count": len(result or [])}))
                job.evidence_ids = [eid for task in job.plan.tasks for eid in task.evidence_ids]
                self._snapshot_evidence(job)
                exhausted = next((r for r in results if isinstance(r, BudgetExceeded)), None)
                if exhausted is not None:
                    raise exhausted
                job.checkpoint_id = self.store.checkpoint(job); self.store.save(job)
            if job.execution_phase == "research":
                job.evidence_review = self._build_evidence_review(job)
                if job.request.require_evidence_approval:
                    job.execution_phase = "synthesis"
                    self._request_approval(job, ApprovalStage.EVIDENCE_REVIEW)
                    self.store.save(job)
                    self.store.emit(ResearchEvent(event="evidence_review_requested", research_id=research_id, status=job.status, data=job.evidence_review.model_dump(mode="json")))
                    return job
                job.execution_phase = "synthesis"
            job.status = ResearchStatus.SYNTHESIZING
            job.draft_report = await asyncio.to_thread(self._write_report, job)
            job.report_version += 1
            job.status = ResearchStatus.VERIFYING
            if os.getenv('KNOWLEDGE_RESEARCH_V5_ENABLED','false').lower() == 'true':
                from .claims import verify
                job.claim_verification = verify(job.draft_report,self.list_evidence(job))
                # Drafts with unresolved claims may be inspected, but never silently released.
                job.request.require_report_approval = True
            if not job.continue_with_gaps and not job.evidence_ids and any(task.critical for task in job.plan.tasks): raise ValueError("insufficient_evidence")
            if job.request.require_report_approval:
                job.execution_phase = "final_approval"
                self._request_approval(job, ApprovalStage.FINAL_REPORT)
                self.store.save(job)
                self.store.emit(ResearchEvent(event="report_approval_requested", research_id=research_id, status=job.status, data={"report_version": job.report_version}))
                return job
            job.report = job.draft_report
            job.approved_report_version = job.report_version
            job.status = ResearchStatus.COMPLETED; self.store.save(job); self.store.emit(ResearchEvent(event="job_completed", research_id=research_id, status=job.status)); return job
        except asyncio.CancelledError:
            job.status = ResearchStatus.CANCELLED; self.store.save(job)
            self.store.emit(ResearchEvent(event="job_cancelled", research_id=research_id, status=job.status))
            return job
        except Exception as exc:
            from .resources import BudgetExceeded
            if isinstance(exc, BudgetExceeded):
                self._request_scope_approval(job, [], job.budget_usage.approved_searches,
                    [t.task_id for t in job.plan.tasks if t.status in {TaskStatus.PENDING,TaskStatus.READY}])
                try:
                    from .resources import ResourceBudget
                    job.pending_resource_budget = ResourceBudget.model_validate({**job.request.resource_budget.model_dump(),exc.resource:exc.requested})
                except ValueError:
                    job.status=ResearchStatus.FAILED;job.error='research_resource_hard_limit';job.failure_category='budget'
                    self.store.save(job);return job
                job.pending_change.reason = str(exc)
                self.store.save(job)
                self.store.emit(ResearchEvent(event='resource_approval_requested',research_id=research_id,status=job.status,
                    data={'resource':exc.resource,'requested':exc.requested}))
                return job
            job.status = ResearchStatus.FAILED
            job.error = str(exc)
            job.failure_category = classify_failure(exc)
            self.store.save(job)
            self.store.emit(ResearchEvent(event="job_failed", research_id=research_id, status=job.status, message=str(exc), data={"failure_category": job.failure_category}))
            return job

    async def _default_worker(self, job, task):
        if os.getenv("RESEARCH_AGENT_LOOP_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}:
            from .agent_loop import ResearchTaskAgent
            return await ResearchTaskAgent(self.evidence_store).run(job, task)
        if any(str(scope).lower() in {"web", "internet", "web_research"} for scope in job.request.source_scope):
            return await self._web_worker(job, task)
        from toolset.tool_layer.registry import ToolRegistry
        registry = ToolRegistry()
        search_tool = registry.get_tool("search_documents")
        if search_tool is None:
            raise RuntimeError("search_documents is not registered")
        from .resources import reserve
        reserve(searches=1)
        from agent.knowledge.runtime import scoped_search
        rows = await asyncio.to_thread(scoped_search, search_tool, query=task.question, top_k=task.max_searches, mode="hybrid", filters=None)
        if rows is None:
            rows = await asyncio.to_thread(search_tool.search, query=task.question, top_k=task.max_searches, mode='hybrid', filters=None, min_score=0.0, trace_id=job.research_id)
        evidence_ids = []
        for row in rows:
            evidence = self.evidence_store.create(
                job.research_id,
                task.task_id,
                row.get("source_url") or f"document://{row.get('doc_id', '')}",
                row.get("chunk_text", row.get("content", "")),
                title=row.get("title", ""),
                metadata={"score": row.get("score", 0.0), "chunk_id": row.get("chunk_id", ""), "source":row.get('source'), "source_regions":row.get('source_regions',[])},
            )
            evidence_ids.append(evidence.evidence_id)
            job.evidence_payloads[evidence.evidence_id] = evidence.model_dump(mode="json")
        return evidence_ids

    async def _web_worker(self, job, task):
        results = await self.web_client.search(task.question, limit=min(task.max_searches, 5))
        evidence_ids = []
        for result in results:
            try:
                fetched = await self.web_client.fetch(result.url)
            except Exception:
                continue
            evidence = self.evidence_store.add_web_result(job.research_id, task.task_id, fetched)
            evidence_ids.append(evidence.evidence_id)
            job.evidence_payloads[evidence.evidence_id] = evidence.model_dump(mode="json")
        return evidence_ids

    def _write_report(self, job):
        if os.getenv("RESEARCH_LLM_REPORT_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"} and job.evidence_ids:
            try:
                return self._write_report_with_llm(job)
            except Exception as exc:
                from .resources import BudgetExceeded
                if isinstance(exc, BudgetExceeded): raise
                logger.warning("[RESEARCH_REPORT] mode=deterministic_fallback error=%s", exc.__class__.__name__)
        return self._write_report_fallback(job)

    def _write_report_with_llm(self, job):
        from agent.llm.llm_client import LLMClient

        evidence = []
        evidence_chars = 0
        for evidence_id in job.evidence_ids[:80]:
            item = self._get_evidence(job, evidence_id)
            if item:
                excerpt = " ".join(item.excerpt.split())[:1800]
                if evidence_chars + len(excerpt) > 48000:
                    break
                evidence.append({
                    "evidence_id": evidence_id,
                    "task_id": item.task_id,
                    "title": item.title,
                    "source": item.canonical_uri,
                    "source_type": item.source_type,
                    "excerpt": excerpt,
                })
                evidence_chars += len(excerpt)
        payload = {
            "title": job.plan.report_spec.title,
            "objective": job.plan.objective,
            "required_sections": job.plan.report_spec.sections,
            "tasks": [task.model_dump(mode="json") for task in job.plan.tasks],
            "evidence": evidence,
            "evidence_review": job.evidence_review.model_dump(mode="json") if job.evidence_review else None,
            "continue_with_gaps": job.continue_with_gaps,
            "section_feedback": job.section_feedback,
            "unverified_visual_observations": job.vision_observations,
        }
        messages = [
            {"role": "system", "content": (
                "你是金融研究报告撰写人。根据给定研究计划和证据写一份专业、完整、可供业务决策使用的中文 Markdown 报告。"
                "必须包含：标题、执行摘要、研究范围与方法、核心发现、适用时的对比表、风险与局限、结论、参考资料。"
                "每个事实或数值后使用 `[证据 evidence_id]` 引用，且只能使用输入中的 evidence_id。"
                "区分原始文档证据与 derived 工具结果；不得把模型推断写成事实，不得隐藏证据缺口或冲突。"
                "避免逐条复述检索片段，要综合归纳、对称比较并明确回答研究目标。只输出报告正文。"
            )},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        import re
        english = not re.search(r'[\u4e00-\u9fff]', job.plan.objective)
        if english:
            messages[0]['content'] = (
                'Write a complete professional English Markdown financial research report using only the supplied evidence. '
                'Include an executive summary, scope and methods, findings, limitations, conclusion and references. '
                'Cite every factual claim as [Evidence evidence_id], using only supplied identifiers. '
                'Distinguish original sources from derived tool results. Disclose missing evidence and conflicts. '
                'Do not introduce unsupported facts. Write all headings and prose in English.'
                ' Visual observations are unverified derived material: do not treat them as factual or numeric evidence; disclose their pending review status.'
            )
        model = os.getenv("RESEARCH_MODEL", "").strip() or None
        response = LLMClient(model=model).chat(messages, max_tokens=8192, temperature=0.1)
        report = str(response.get("content") or "").strip()
        job.report_attempts.append({'model':model,'max_output_tokens':8192,'content':report[:64000],
            'reasoning_chars':len(str(response.get('reasoning_content') or ''))})
        if report.startswith("```"):
            report = "\n".join(report.splitlines()[1:-1]).strip()
        return self._validate_report(report,english,{row['evidence_id'] for row in evidence})

    @staticmethod
    def _validate_report(report,english,allowed):
        import re
        if len(report) < 500 or len(re.findall(r'^#{1,6}\s+\S',report,re.M)) < 2:
            raise ValueError("llm_report_too_short")
        cited = set()
        for marker in report.split("[Evidence " if english else "[证据 ")[1:]:
            cited.add(marker.split("]", 1)[0].strip())
        if cited - allowed or (allowed and not cited):
            raise ValueError("llm_report_contains_unknown_citation")
        return report

    def _write_report_fallback(self, job):
        import re
        if not re.search(r'[\u4e00-\u9fff]', job.plan.objective):
            return self._write_english_report_fallback(job)
        evidence_rows = []
        for task in job.plan.tasks:
            for evidence_id in task.evidence_ids:
                evidence = self._get_evidence(job, evidence_id)
                if evidence:
                    evidence_rows.append((task, evidence))

        completed = sum(task.status == TaskStatus.SUCCEEDED for task in job.plan.tasks)
        source_count = len({evidence.canonical_uri for _, evidence in evidence_rows})
        approved_budget = job.budget_usage.approved_searches or job.plan.max_total_searches
        lines = [
            f"# {job.plan.report_spec.title or '研究报告'}", "",
            f"> 研究目标：{job.plan.objective}", "",
            "## 执行摘要", "",
            f"本次研究执行了 {len(job.plan.tasks)} 个研究步骤，完成 {completed} 个，纳入 {len(evidence_rows)} 条可追溯证据，覆盖 {source_count} 个独立来源。",
            "结论仅基于当前用户有权访问且通过证据检查的材料；证据不足或口径冲突之处不作推断。", "",
            "## 研究范围与方法", "",
            f"- **知识来源**：{'、'.join(job.plan.source_scope) or '本地知识库'}",
            f"- **检索预算**：已使用 {job.budget_usage.consumed_searches}/{approved_budget} 次",
            f"- **执行策略**：最多 {job.plan.max_parallel_tasks} 个任务并行，依次完成检索、结构化抽取、对比和证据核验",
            "- **可信约束**：关键事实必须能够定位到原始文档或来源地址", "",
            "## 核心发现", "",
        ]
        if not evidence_rows:
            lines.extend(["当前授权范围内没有足以形成事实结论的证据。", ""])
        for index, task in enumerate(job.plan.tasks, 1):
            lines.extend([f"### {index}. {task.purpose or task.question}", "", f"**研究问题：** {task.question}", ""])
            task_evidence = [evidence for row_task, evidence in evidence_rows if row_task.task_id == task.task_id]
            if task_evidence:
                for evidence in task_evidence:
                    excerpt = " ".join(evidence.excerpt.split())[:600]
                    lines.append(f"- [证据 {evidence.evidence_id}] {excerpt}（来源：{evidence.canonical_uri}）")
            else:
                lines.append("- 本步骤未获得可纳入报告的证据，暂不形成确定性结论。")
            lines.extend(["", f"**阶段产物：** {task.expected_output or '带引用的研究结论'}", ""])

        lines.extend(["## 对比与结构化分析", "", "| 研究步骤 | 状态 | 证据数 | 预期产物 |", "| --- | --- | ---: | --- |"])
        for task in job.plan.tasks:
            question = task.question.replace("|", "/")
            output = (task.expected_output or "—").replace("|", "/")
            lines.append(f"| {question} | {task.status.value} | {len(task.evidence_ids)} | {output} |")

        review = job.evidence_review
        lines.extend(["", "## 证据质量检查", ""])
        if review:
            lines.extend([
                f"- 纳入证据：{review.included_count}/{review.total_count} 条",
                f"- 已覆盖任务：{len(review.covered_task_ids)}/{len(job.plan.tasks)} 个",
                f"- 未覆盖任务：{'、'.join(review.missing_task_ids) or '无'}",
                f"- 待解释冲突：{len(review.conflicts)} 项",
            ])
        else:
            lines.append("- 报告生成时未产生独立证据审查摘要。")

        lines.extend(["", "## 局限性与风险", ""])
        missing = review.missing_task_ids if review else [task.task_id for task in job.plan.tasks if not task.evidence_ids]
        if missing:
            lines.append(f"- 以下步骤证据覆盖不足：{'、'.join(missing)}。相关内容不应被视为确定性结论。")
        if job.continue_with_gaps:
            lines.append("- 本次研究由审批人选择在证据存在缺口的情况下继续生成。")
        if not missing and not job.continue_with_gaps:
            lines.append("- 未发现阻断报告生成的证据缺口；仍需结合材料发布日期和业务口径使用结论。")

        lines.extend(["", "## 参考资料", ""])
        seen = set()
        for _, evidence in evidence_rows:
            signature = (evidence.canonical_uri, evidence.title)
            if signature in seen:
                continue
            seen.add(signature)
            label = evidence.title or evidence.canonical_uri
            lines.append(f"- [{label}]({evidence.canonical_uri})")
        if not seen:
            lines.append("- 暂无可列示的参考资料。")
        return "\n".join(lines)

    def _write_english_report_fallback(self, job):
        """Evidence extract when synthesis fails; explicitly disclose the fallback."""
        lines=[f'# {job.plan.objective}', '', '## Executive summary', '',
               'This is an evidence extract. Model synthesis was unavailable; no synthesized conclusion is claimed.',
               '', '## Scope and methods', '',
               f'Authorized sources: {", ".join(job.plan.source_scope)}. Search budget used: {job.budget_usage.consumed_searches}/{job.budget_usage.approved_searches}.',
               '', '## Findings', '']
        references={}
        for task in job.plan.tasks:
            lines.extend([f'### {task.question}', ''])
            found=False
            for identity in task.evidence_ids:
                evidence=self._get_evidence(job,identity)
                if evidence:
                    found=True
                    lines.extend([f'[Evidence {identity}] {" ".join(evidence.excerpt.split())}',
                                  f'Source: {evidence.canonical_uri}', ''])
                    references[evidence.canonical_uri]=evidence.title
            if not found:lines.extend(['No admissible evidence was found for this task. No factual conclusion is made.', ''])
        lines.extend(['## Limitations', '',
                      'Excerpts are source observations rather than a synthesized analysis. Check the original date, reporting period, units and context before use.',
                      'Evidence gaps and conflicting sources remain unresolved in this extract.', '', '## References', ''])
        lines.extend(f'- [{title or uri}]({uri})' for uri,title in references.items())
        return '\n'.join(lines)

    def list_evidence(self, job: ResearchJob) -> list[ResearchEvidence]:
        return [item for evidence_id in job.evidence_ids if (item := self._get_evidence(job, evidence_id)) is not None]

    def _get_evidence(self, job: ResearchJob, evidence_id: str) -> ResearchEvidence | None:
        item = self.evidence_store.get(evidence_id)
        if item is None and evidence_id in job.evidence_payloads:
            item = self.evidence_store.add(ResearchEvidence.model_validate(job.evidence_payloads[evidence_id]))
        return item

    def _snapshot_evidence(self, job: ResearchJob) -> None:
        for evidence_id in job.evidence_ids:
            if item := self.evidence_store.get(evidence_id):
                job.evidence_payloads[evidence_id] = item.model_dump(mode="json")

    def _build_evidence_review(self, job: ResearchJob) -> EvidenceReviewSummary:
        evidence = self.list_evidence(job)
        covered = sorted({item.task_id for item in evidence})
        missing = [task.task_id for task in job.plan.tasks if task.critical and task.task_id not in covered]
        sources: dict[str, int] = {}
        claims: dict[str, dict[str, list[str]]] = {}
        for item in evidence:
            sources[item.source_type] = sources.get(item.source_type, 0) + 1
            key, value = item.metadata.get("claim_key"), item.metadata.get("claim_value")
            if key and value is not None:
                claims.setdefault(str(key), {}).setdefault(str(value), []).append(item.evidence_id)
        conflicts = [EvidenceConflict(claim_key=key, values=sorted(values), evidence_ids=sorted(eid for ids in values.values() for eid in ids)) for key, values in claims.items() if len(values) > 1]
        return EvidenceReviewSummary(total_count=len(evidence), included_count=len(evidence), covered_task_ids=covered, missing_task_ids=missing, source_distribution=sources, conflicts=conflicts)

    @staticmethod
    def _request_approval(job: ResearchJob, stage: ApprovalStage) -> None:
        job.status = ResearchStatus.AWAITING_APPROVAL
        job.approval_stage = stage
        job.approval_request_id = f"approval-{uuid4().hex[:12]}"
        ResearchApplication._set_approval_deadline(job)

    def _record_stage_decision(self, job: ResearchJob, stage: ApprovalStage, decision: ApprovalDecision, actor: str, comment: str) -> None:
        job.approval_history.append(ResearchApprovalRecord(approval_id=job.approval_request_id, stage=stage, decision=decision, actor_user_id=actor, comment=comment, before_plan_version=job.plan.version, after_plan_version=job.plan.version))

    def _exclude_evidence(self, job: ResearchJob, evidence_ids: list[str]) -> None:
        requested = set(evidence_ids)
        allowed = requested & set(job.evidence_ids)
        # A worker can surface the same source excerpt for several dependent
        # tasks. Excluding one visible evidence item must exclude equivalent
        # duplicates as well, otherwise rejected content can re-enter the report.
        rejected_signatures = {
            (item.canonical_uri, item.excerpt.strip())
            for evidence_id in allowed
            if (item := self._get_evidence(job, evidence_id)) is not None
        }
        allowed.update(
            evidence_id for evidence_id in job.evidence_ids
            if (item := self._get_evidence(job, evidence_id)) is not None
            and (item.canonical_uri, item.excerpt.strip()) in rejected_signatures
        )
        job.excluded_evidence_ids = sorted(set(job.excluded_evidence_ids) | allowed)
        for task in job.plan.tasks:
            task.evidence_ids = [eid for eid in task.evidence_ids if eid not in allowed]
        job.evidence_ids = [eid for eid in job.evidence_ids if eid not in allowed]
        job.evidence_review = self._build_evidence_review(job)

    def _approve_evidence(self, job: ResearchJob, *, actor_user_id: str, comment: str) -> ResearchJob:
        self._record_stage_decision(job, ApprovalStage.EVIDENCE_REVIEW, ApprovalDecision.APPROVE, actor_user_id, comment)
        job.approval_stage = None; job.approval_request_id = ""; job.status = ResearchStatus.READY
        self.store.save(job); return job

    def _decide_evidence(self, job: ResearchJob, decision: ResearchApprovalDecision, actor: str) -> ResearchJob:
        if job.plan.version != decision.expected_version: raise ValueError("plan_version_conflict")
        self._exclude_evidence(job, decision.excluded_evidence_ids)
        if decision.decision in {ApprovalDecision.APPROVE, ApprovalDecision.CONTINUE_WITH_GAPS}:
            if decision.decision == ApprovalDecision.CONTINUE_WITH_GAPS: job.continue_with_gaps = True
            self._record_stage_decision(job, ApprovalStage.EVIDENCE_REVIEW, decision.decision, actor, decision.comment)
            job.approval_stage = None; job.approval_request_id = ""; job.status = ResearchStatus.READY
            self.store.save(job); return job
        if decision.decision == ApprovalDecision.REVISE and decision.rerun_task_ids:
            self._reset_tasks(job, decision.rerun_task_ids)
            self._record_stage_decision(job, ApprovalStage.EVIDENCE_REVIEW, decision.decision, actor, decision.comment)
            job.approval_stage = None; job.approval_request_id = ""; job.execution_phase = "research"; job.status = ResearchStatus.READY
            self.store.save(job); return job
        if decision.decision == ApprovalDecision.REJECT:
            return self.reject(job.research_id, actor_user_id=actor, expected_version=decision.expected_version, comment=decision.comment)
        raise ValueError("unsupported evidence approval decision")

    def _approve_final_report(self, job: ResearchJob, *, actor_user_id: str, comment: str) -> ResearchJob:
        if any(c.get('structural_status') != 'passed' for c in job.claim_verification):
            raise ValueError('report_claim_verification_failed')
        for claim in job.claim_verification:
            claim['semantic_status']='reviewed_by_approver'
            claim['reviewer_user_id']=actor_user_id
        self._record_stage_decision(job, ApprovalStage.FINAL_REPORT, ApprovalDecision.APPROVE, actor_user_id, comment)
        job.report = job.draft_report; job.approved_report_version = job.report_version
        job.approval_stage = None; job.approval_request_id = ""; job.status = ResearchStatus.COMPLETED
        self.store.save(job); self.store.emit(ResearchEvent(event="job_completed", research_id=job.research_id, status=job.status)); return job

    def _decide_final_report(self, job: ResearchJob, decision: ResearchApprovalDecision, actor: str) -> ResearchJob:
        if job.plan.version != decision.expected_version: raise ValueError("plan_version_conflict")
        if os.getenv('KNOWLEDGE_RESEARCH_V5_ENABLED','false').lower()=='true':
            if decision.expected_report_version!=job.report_version or decision.expected_approval_request_id!=job.approval_request_id:
                raise ValueError('report_approval_version_conflict')
        if decision.decision == ApprovalDecision.APPROVE:
            return self._approve_final_report(job, actor_user_id=actor, comment=decision.comment)
        if decision.decision == ApprovalDecision.REVISE and decision.rerun_task_ids:
            self._record_stage_decision(job, ApprovalStage.FINAL_REPORT, decision.decision, actor, decision.comment)
            self._reset_tasks(job, decision.rerun_task_ids)
            job.section_feedback.update(decision.section_feedback)
            job.approval_stage = None; job.approval_request_id = ""; job.execution_phase = "research"; job.status = ResearchStatus.READY
            self.store.save(job); return job
        if decision.decision == ApprovalDecision.REVISE:
            self._record_stage_decision(job, ApprovalStage.FINAL_REPORT, decision.decision, actor, decision.comment)
            job.section_feedback.update(decision.section_feedback)
            # Regeneration must go through the worker's source and budget
            # context, exactly like initial synthesis. Never call a model here.
            job.execution_phase = 'synthesis'
            job.approval_stage = None; job.approval_request_id = ''
            job.status = ResearchStatus.READY
            self.store.save(job); return job
        if decision.decision == ApprovalDecision.REJECT:
            return self.reject(job.research_id, actor_user_id=actor, expected_version=decision.expected_version, comment=decision.comment)
        raise ValueError("unsupported report approval decision")

    def _reset_tasks(self, job: ResearchJob, task_ids: list[str]) -> None:
        selected = set(task_ids)
        removed = set()
        rerun_budget = 0
        for task in job.plan.tasks:
            if task.task_id in selected:
                removed.update(task.evidence_ids); task.evidence_ids = []; task.status = TaskStatus.PENDING
                rerun_budget += task.max_searches
        job.budget_usage.approved_searches += rerun_budget
        job.evidence_ids = [eid for eid in job.evidence_ids if eid not in removed]
        job.draft_report = ""; job.report = ""; job.approved_report_version = 0

    @staticmethod
    def _request_plan_approval(job: ResearchJob) -> None:
        job.status = ResearchStatus.AWAITING_APPROVAL
        job.approval_stage = ApprovalStage.PLAN
        job.approval_request_id = f"approval-{uuid4().hex[:12]}"
        if job.plan is not None:
            job.plan.status = "draft"
        ResearchApplication._set_approval_deadline(job)

    @staticmethod
    def _request_scope_approval(job: ResearchJob, sources: list[str], requested_budget: int, remaining: list[str]) -> None:
        reasons = []
        if sources: reasons.append("new_source")
        if requested_budget > job.budget_usage.approved_searches: reasons.append("search_budget")
        job.status = ResearchStatus.AWAITING_APPROVAL
        job.approval_stage = ApprovalStage.SCOPE_CHANGE
        job.approval_request_id = f"approval-{uuid4().hex[:12]}"
        job.pending_change = ResearchPendingChange(
            reason="+".join(reasons), requested_sources=sources,
            current_budget=job.budget_usage.approved_searches,
            requested_budget=requested_budget, remaining_task_ids=remaining,
        )
        ResearchApplication._set_approval_deadline(job)

    @staticmethod
    def _set_approval_deadline(job: ResearchJob) -> None:
        now = datetime.now(timezone.utc)
        job.approval_requested_at = now
        job.approval_expires_at = now + timedelta(seconds=job.request.approval_timeout_seconds)
        job.approval_timeout_action = job.request.approval_timeout_action
        job.approval_overdue = False

    def enforce_approval_timeout(self, job: ResearchJob, *, now: datetime | None = None) -> ResearchJob:
        now = now or datetime.now(timezone.utc)
        if job.status != ResearchStatus.AWAITING_APPROVAL or not job.approval_expires_at or now < job.approval_expires_at:
            return job
        if job.approval_overdue and job.approval_timeout_action == "wait":
            return job
        job.approval_overdue = True
        if job.approval_timeout_action == "cancel":
            job.status = ResearchStatus.CANCELLED
            job.error = "approval_timeout"
            job.approval_stage = None
            self.store.emit(ResearchEvent(event="approval_timed_out", research_id=job.research_id, status=job.status))
        self.store.save(job)
        return job

    def scan_approval_timeouts(self, *, now: datetime | None = None) -> list[str]:
        changed = []
        for job in self.store.list_jobs():
            before = (job.status, job.approval_overdue)
            current = self.enforce_approval_timeout(job, now=now)
            if (current.status, current.approval_overdue) != before:
                changed.append(current.research_id)
        return changed

    def _approve_scope_change(self, job: ResearchJob, *, actor_user_id: str, comment: str) -> ResearchJob:
        if job.pending_change is None: raise ValueError("scope change is missing")
        before = job.plan.version
        if job.pending_resource_budget is not None:
            job.request.resource_budget = job.pending_resource_budget
            job.pending_resource_budget = None
        if job.pending_knowledge_sources:
            from agent.knowledge.runtime import catalog
            from agent.authz.context import current_access_context
            catalog().validate_sources(current_access_context.get(), [s.model_dump() for s in job.pending_knowledge_sources])
            changed = job.request.knowledge_sources != job.pending_knowledge_sources
            job.request.knowledge_sources = job.pending_knowledge_sources
            job.pending_knowledge_sources = []
            if changed:
                self._reset_tasks(job,[t.task_id for t in job.plan.tasks])
                job.execution_phase = 'research'
        job.approved_source_scope = sorted(set(job.approved_source_scope) | set(job.pending_change.requested_sources))
        job.budget_usage.approved_searches = max(job.budget_usage.approved_searches, job.pending_change.requested_budget)
        job.approval_history.append(ResearchApprovalRecord(
            approval_id=job.approval_request_id, stage=ApprovalStage.SCOPE_CHANGE,
            decision=ApprovalDecision.APPROVE, actor_user_id=actor_user_id, comment=comment,
            before_plan_version=before, after_plan_version=before,
        ))
        job.pending_change = None; job.approval_stage = None; job.approval_request_id = ""; job.status = ResearchStatus.READY
        self.store.save(job)
        self.store.emit(ResearchEvent(event="scope_change_approved", research_id=job.research_id, status=job.status))
        return job

    def _continue_with_gaps(self, job: ResearchJob, *, actor_user_id: str, comment: str, expected_version: int) -> ResearchJob:
        if job.plan is None or job.plan.version != expected_version: raise ValueError("plan_version_conflict")
        job.approval_history.append(ResearchApprovalRecord(
            approval_id=job.approval_request_id, stage=ApprovalStage.SCOPE_CHANGE,
            decision=ApprovalDecision.CONTINUE_WITH_GAPS, actor_user_id=actor_user_id, comment=comment,
            before_plan_version=job.plan.version, after_plan_version=job.plan.version,
        ))
        remaining = set(job.pending_change.remaining_task_ids if job.pending_change else [])
        for task in job.plan.tasks:
            if task.task_id in remaining and task.status in {TaskStatus.PENDING, TaskStatus.READY}:
                task.status = TaskStatus.CANCELLED
                task.critical = False
        job.continue_with_gaps = True; job.pending_change = None; job.approval_stage = None; job.approval_request_id = ""; job.status = ResearchStatus.READY
        self.store.save(job)
        self.store.emit(ResearchEvent(event="scope_change_declined", research_id=job.research_id, status=job.status))
        return job

    def recover_pending(self) -> list[str]:
        recovered = []
        for job in self.store.list_recoverable():
            if job.status == ResearchStatus.RESEARCHING:
                for task in job.plan.tasks if job.plan else []:
                    if task.status == TaskStatus.RUNNING: task.status = TaskStatus.PENDING
                job.status = ResearchStatus.READY
                self.store.save(job)
            self.start(job.research_id)
            recovered.append(job.research_id)
        return recovered

    @staticmethod
    def _bound_plan(plan,request):
        if not request.knowledge_sources or os.getenv('KNOWLEDGE_RESEARCH_V5_ENABLED','false').lower()!='true':return
        if len(plan.tasks)>12 or plan.max_parallel_tasks>4 or sum(t.max_searches for t in plan.tasks)>100 or any(t.max_searches>8 for t in plan.tasks):
            raise ValueError('research_plan_resource_ceiling')
        for task in plan.tasks:
            replacements={'calculate':['query_table_cells','calculate_from_evidence'],'compare_evidence':[],'generate_report':[],'web_research':[]}
            names=[name for old in task.planned_tools for name in replacements.get(old,[old])]
            task.planned_tools=list(dict.fromkeys([*names,'search_documents']))

    def _required(self, rid):
        job = self.store.get(rid)
        if not job: raise KeyError(rid)
        if job.request.knowledge_sources and os.getenv('KNOWLEDGE_RESEARCH_V5_ENABLED','false').lower()=='true':
            from .resources import usage
            job.resource_usage=usage(job)
        return job


def _default_store():
    backend = os.getenv("RESEARCH_STORE_BACKEND", "").strip().lower()
    database_url = os.getenv("RESEARCH_DATABASE_URL", "").strip()
    if backend == "postgres" or database_url:
        if not database_url:
            raise RuntimeError("RESEARCH_DATABASE_URL is required when RESEARCH_STORE_BACKEND=postgres")
        from .production import PostgresResearchStore
        return PostgresResearchStore(database_url)
    path = os.getenv("RESEARCH_DB_PATH", "").strip()
    if backend == "sqlite" or path:
        from .persistence import SQLiteResearchStore
        return SQLiteResearchStore(path or "data-persistence/data/research.sqlite3")
    return ResearchStore()

_default_application = ResearchApplication(store=_default_store())
def get_research_application() -> ResearchApplication: return _default_application
