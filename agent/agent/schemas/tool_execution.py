"""Structured, request-local results returned by ToolExecutor."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from agent.knowledge.models import SourceRef,Dependency
from agent.schemas.location import SourceRegion


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doc_id: str
    chunk_id: str
    chunk_index: int = Field(default=0, ge=0)
    title: str
    content: str
    page_start: int | None = None
    page_end: int | None = None
    cell_range: str = ""
    table_id: str = ""
    source_regions:list[SourceRegion]=Field(default_factory=list)
    location_status:str='unavailable'
    source: SourceRef | None = None
    schema_version: Literal['knowledge.evidence.v1','knowledge.evidence.v2']='knowledge.evidence.v1'
    evidence_id: str | None = None
    dependency: Dependency | None = None
    source_url: str = ""
    score: float = Field(ge=0.0, le=1.0)

    retrieval_query: str
    retrieval_mode: str
    retrieval_attempt: int = Field(default=1, ge=1, le=2)

    @field_validator(
        "doc_id",
        "chunk_id",
        "title",
        "content",
        "retrieval_query",
        "retrieval_mode",
    )
    @classmethod
    def require_non_empty_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("required evidence text must not be empty")
        return normalized


class EvidenceV2(Evidence):
    schema_version: Literal['knowledge.evidence.v2']='knowledge.evidence.v2'
    source: SourceRef
    evidence_id: str=Field(pattern=r'^[a-f0-9]{64}$')
    dependency: Dependency

    @model_validator(mode='after')
    def binding(self):
        from agent.knowledge.models import validate_evidence_binding
        validate_evidence_binding(self.doc_id,self.chunk_id,self.source,self.evidence_id,self.dependency)
        return self


class StructuredCellEvidence(BaseModel):
    model_config=ConfigDict(extra='forbid')
    evidence_kind:Literal['table_cell']='table_cell'
    evidence_id:str
    source:SourceRef
    source_regions:list[SourceRegion]=Field(default_factory=list)
    raw_text:str
    normalized_value:str
    citation_authority:Literal[True]=True


class DerivedCalculationEvidence(BaseModel):
    model_config=ConfigDict(extra='forbid')
    evidence_kind:Literal['calculation']='calculation'
    evidence_id:str
    sources:list[SourceRef]=Field(min_length=1)
    formula:str
    result:str
    citation_authority:Literal[False]=False
    dependencies_complete:Literal[True]=True


class ToolExecutionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool_call_id: str
    tool_name: str
    success: bool

    data: dict[str, Any] | None = None
    evidence: list[Evidence] = Field(default_factory=list)
    structured_evidence:list[StructuredCellEvidence|DerivedCalculationEvidence]=Field(default_factory=list)

    error_code: str = ""
    error_message: str = ""
    elapsed_ms: int = Field(default=0, ge=0)

    @field_validator("tool_call_id", "tool_name")
    @classmethod
    def require_identity(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("tool identity must not be empty")
        return normalized

    @field_validator("error_code", "error_message")
    @classmethod
    def normalize_error_text(cls, value: str) -> str:
        return value.strip()
