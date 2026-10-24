from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, ConfigDict, model_validator
from agent.knowledge.models import SourceSelection,SourceRef,Dependency,AuthorizedManifest
from agent.schemas.location import SourceRegion


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    source_selection: SourceSelection | None = None
    query: str
    mode: Literal["chat", "deep_research"] = "chat"
    session_id: Optional[str] = None
    top_k: int = Field(default=5, ge=1, le=20)
    filters: Optional[dict[str, Any]] = None
    stream: bool = False
    retrieval_mode: Literal["vector", "bm25", "hybrid"] = "hybrid"
    topic_id: Optional[str] = None
    weight_mode: Optional[Literal["deeper", "auto", "wider"]] = "auto"
    topic_doc_ids: Optional[list[str]] = None
    topic_titles: Optional[list[str]] = None
    consecutive_no_new_docs_count: int = 0
    is_first_message: Optional[bool] = None


class Citation(BaseModel):
    source_regions:list[SourceRegion]=Field(default_factory=list)
    location_status:str='unavailable'
    schema_version: str = 'knowledge.evidence.v1'
    source: SourceRef | None = None
    evidence_id: str | None = None
    dependency: Dependency | None = None
    citation_id: int
    title: str
    source_url: Optional[str] = None
    doc_id: str
    chunk_id: str
    score: Optional[float] = None
    snippet: Optional[str] = None
    page_start: int | None = None
    page_end: int | None = None
    cell_range: str = ""
    table_id: str = ""


class CitationV2(Citation):
    model_config=ConfigDict(extra='forbid')
    schema_version: Literal['knowledge.evidence.v2']='knowledge.evidence.v2'
    source: SourceRef
    evidence_id: str=Field(pattern=r'^[a-f0-9]{64}$')
    dependency: Dependency

    @model_validator(mode='after')
    def binding(self):
        from agent.knowledge.models import validate_evidence_binding
        validate_evidence_binding(self.doc_id,self.chunk_id,self.source,self.evidence_id,self.dependency)
        return self


class ChatResponse(BaseModel):
    source_manifest: AuthorizedManifest | None = None
    trace_id: str
    status: str
    answer: str
    message: str
    citations: list[Citation]
    chat_title: Optional[str] = None
    retrieval_metrics: dict[str, Any] = Field(default_factory=dict)
    performance_metrics: dict[str, Any] = Field(default_factory=dict)
