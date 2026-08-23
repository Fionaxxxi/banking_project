from __future__ import annotations
from hashlib import sha256
from pydantic import BaseModel, Field


class ResearchEvidence(BaseModel):
    evidence_id: str
    research_id: str
    task_id: str
    source_type: str = "document"
    canonical_uri: str
    title: str = ""
    excerpt: str
    page_number: int | None = None
    table_id: str = ""
    cell_range: str = ""
    trust_level: str = "unknown"
    metadata: dict = Field(default_factory=dict)


class EvidenceStore:
    def __init__(self): self._items: dict[str, ResearchEvidence] = {}
    def add(self, evidence: ResearchEvidence) -> ResearchEvidence:
        self._items[evidence.evidence_id] = evidence; return evidence
    def create(self, research_id: str, task_id: str, uri: str, excerpt: str, **kwargs) -> ResearchEvidence:
        eid = sha256(f"{research_id}|{task_id}|{uri}|{excerpt}".encode()).hexdigest()[:20]
        return self.add(ResearchEvidence(evidence_id=eid, research_id=research_id, task_id=task_id, canonical_uri=uri, excerpt=excerpt, **kwargs))
    def get(self, evidence_id: str) -> ResearchEvidence | None: return self._items.get(evidence_id)
    def list_for_research(self, research_id: str) -> list[ResearchEvidence]: return [x for x in self._items.values() if x.research_id == research_id]
    def add_web_result(self, research_id: str, task_id: str, result) -> ResearchEvidence:
        return self.create(research_id, task_id, result.url, result.text[:12000], title=result.title, source_type="web", trust_level=result.quality, metadata={"safe": result.safe, "matched_patterns": result.matched_patterns})


class CoverageGate:
    def evaluate(self, tasks, evidence: list[ResearchEvidence]) -> tuple[bool, list[str]]:
        by_task = {task_id for item in evidence for task_id in [item.task_id]}
        missing = [task.task_id for task in tasks if task.critical and task.task_id not in by_task]
        return not missing, missing


class ClaimEvidenceVerifier:
    def verify(self, claims: list[dict], evidence: list[ResearchEvidence]) -> tuple[bool, list[str]]:
        ids = {item.evidence_id for item in evidence}
        missing = [str(claim.get("claim", "")) for claim in claims if not set(claim.get("evidence_ids", [])) & ids]
        return not missing, missing
