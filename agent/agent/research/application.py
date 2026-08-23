from __future__ import annotations
import asyncio
from uuid import uuid4
from .schemas import *
from .store import ResearchStore
from .planner import ResearchPlanner, PlanValidator
from .scheduler import DagScheduler
from agent.evidence.store import EvidenceStore
from agent.webresearch import WebResearchClient


class ResearchApplication:
    def __init__(self, *, store: ResearchStore | None = None, evidence_store: EvidenceStore | None = None, web_client: WebResearchClient | None = None):
        self.store = store or ResearchStore(); self.evidence_store = evidence_store or EvidenceStore()
        self.web_client = web_client or WebResearchClient()
        self.planner = ResearchPlanner(); self.validator = PlanValidator(); self.scheduler = DagScheduler()
        self._tasks: dict[str, asyncio.Task] = {}

    def create(self, request: ResearchRequest) -> ResearchJob:
        rid = f"research-{uuid4().hex[:12]}"
        job = ResearchJob(research_id=rid, request=request, status=ResearchStatus.PLANNING)
        job.plan = self.planner.create(rid, request.query, request.source_scope)
        errors = self.validator.validate(job.plan)
        if errors: job.status = ResearchStatus.FAILED; job.error = ";".join(errors)
        elif request.require_approval: job.status = ResearchStatus.AWAITING_APPROVAL
        else: job.status = ResearchStatus.READY
        self.store.save(job); self.store.emit(ResearchEvent(event="plan_ready", research_id=rid, status=job.status, data={"task_count": len(job.plan.tasks)}))
        return job

    def approve(self, research_id: str) -> ResearchJob:
        job = self._required(research_id)
        if job.status != ResearchStatus.AWAITING_APPROVAL: raise ValueError("job is not awaiting approval")
        job.status = ResearchStatus.READY; self.store.save(job); self.store.emit(ResearchEvent(event="approved", research_id=research_id, status=job.status)); return job

    def start(self, research_id: str) -> ResearchJob:
        """Start a job in the current API event loop and return immediately."""
        job = self._required(research_id)
        existing = self._tasks.get(research_id)
        if existing and not existing.done():
            return job
        if job.status not in {ResearchStatus.READY, ResearchStatus.RESEARCHING}:
            raise ValueError("job is not ready")
        self.store.emit(ResearchEvent(event="job_queued", research_id=research_id, status=job.status))
        task = asyncio.create_task(self.run(research_id), name=f"research:{research_id}")
        self._tasks[research_id] = task
        task.add_done_callback(lambda _task: self._tasks.pop(research_id, None))
        return job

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
        job = self._required(research_id)
        if job.status not in {ResearchStatus.READY, ResearchStatus.RESEARCHING}: raise ValueError("job is not ready")
        job.status = ResearchStatus.RESEARCHING; self.store.save(job)
        self.store.emit(ResearchEvent(event="job_started", research_id=research_id, status=job.status))
        worker = worker or self._default_worker
        try:
            while True:
                ready = self.scheduler.ready_tasks(job.plan)
                if not ready: break
                batch = ready[:job.plan.max_parallel_tasks]
                for task in batch:
                    task.status = TaskStatus.RUNNING
                    self.store.emit(ResearchEvent(event="task_started", research_id=research_id, status=job.status, data={"task_id": task.task_id, "question": task.question}))
                results = await asyncio.gather(*(worker(job, task) for task in batch), return_exceptions=True)
                for task, result in zip(batch, results):
                    task.attempts += 1
                    if isinstance(result, Exception):
                        task.status = TaskStatus.FAILED; task.critical = False
                        self.store.emit(ResearchEvent(event="task_failed", research_id=research_id, status=job.status, message=str(result), data={"task_id": task.task_id}))
                    else:
                        task.status = TaskStatus.SUCCEEDED; task.evidence_ids.extend(result or [])
                        self.store.emit(ResearchEvent(event="task_completed", research_id=research_id, status=job.status, data={"task_id": task.task_id, "evidence_count": len(result or [])}))
                job.evidence_ids = [eid for task in job.plan.tasks for eid in task.evidence_ids]
                job.checkpoint_id = self.store.checkpoint(job); self.store.save(job)
            job.status = ResearchStatus.SYNTHESIZING
            job.report = self._write_report(job)
            job.status = ResearchStatus.VERIFYING
            if not job.evidence_ids and any(task.critical for task in job.plan.tasks): raise ValueError("insufficient_evidence")
            job.status = ResearchStatus.COMPLETED; self.store.save(job); self.store.emit(ResearchEvent(event="job_completed", research_id=research_id, status=job.status)); return job
        except asyncio.CancelledError:
            job.status = ResearchStatus.CANCELLED; self.store.save(job)
            self.store.emit(ResearchEvent(event="job_cancelled", research_id=research_id, status=job.status))
            return job
        except Exception as exc: job.status = ResearchStatus.FAILED; job.error = str(exc); self.store.save(job); self.store.emit(ResearchEvent(event="job_failed", research_id=research_id, status=job.status, message=str(exc))); return job

    async def _default_worker(self, job, task):
        if any(str(scope).lower() in {"web", "internet", "web_research"} for scope in job.request.source_scope):
            return await self._web_worker(job, task)
        from toolset.tool_layer.registry import ToolRegistry
        registry = ToolRegistry()
        search_tool = registry.get_tool("search_documents")
        if search_tool is None:
            raise RuntimeError("search_documents is not registered")
        rows = await asyncio.to_thread(search_tool.search, query=task.question, top_k=task.max_searches, mode="hybrid", filters=None, min_score=0.0, trace_id=job.research_id)
        evidence_ids = []
        for row in rows:
            evidence = self.evidence_store.create(
                job.research_id,
                task.task_id,
                row.get("source_url") or f"document://{row.get('doc_id', '')}",
                row.get("chunk_text", row.get("content", "")),
                title=row.get("title", ""),
                metadata={"score": row.get("score", 0.0), "chunk_id": row.get("chunk_id", "")},
            )
            evidence_ids.append(evidence.evidence_id)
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
        return evidence_ids

    def _write_report(self, job):
        lines = [f"# {job.plan.report_spec.title}", "", f"研究目标：{job.plan.objective}", "", "## 子任务"]
        for task in job.plan.tasks:
            lines.append(f"- {task.question}：{task.status.value}，证据 {len(task.evidence_ids)} 条")
            for evidence_id in task.evidence_ids:
                evidence = self.evidence_store.get(evidence_id)
                if evidence:
                    excerpt = " ".join(evidence.excerpt.split())[:300]
                    lines.append(f"  - [证据 {evidence.evidence_id}] {excerpt}（来源：{evidence.canonical_uri}）")
        return "\n".join(lines)

    def _required(self, rid):
        job = self.store.get(rid)
        if not job: raise KeyError(rid)
        return job


_default_application = ResearchApplication()
def get_research_application() -> ResearchApplication: return _default_application
