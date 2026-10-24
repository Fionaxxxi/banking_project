"""M0 frozen draft contracts. Production adoption starts in M1.

No adapter may invent missing version/owner/lineage for legacy records.
"""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Identity = Annotated[str, Field(min_length=1, pattern=r"^\S+$")]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Scope = Literal["enterprise", "personal", "attachment"]
VersionStatus = Literal["uploaded", "validating", "parsing", "quality_review", "chunking", "indexing", "ready", "active", "needs_review", "failed", "cancelled", "stale", "deleted"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class SourceSelection(StrictModel):
    mode: Literal["enterprise_only", "personal_only", "attachment_only", "mixed"] = "enterprise_only"
    enterprise_knowledge_base_ids: list[Identity] = Field(default_factory=list)
    personal_knowledge_base_ids: list[Identity] = Field(default_factory=list)
    attachment_ids: list[Identity] = Field(default_factory=list)

    @model_validator(mode="after")
    def selected_scope(self):
        groups = [self.enterprise_knowledge_base_ids, self.personal_knowledge_base_ids, self.attachment_ids]
        if any(len(g) != len(set(g)) for g in groups):
            raise ValueError("duplicate source IDs")
        if self.mode == "mixed":
            if sum(bool(g) for g in groups) < 2:
                raise ValueError("mixed requires at least two explicit scopes")
        else:
            index = ["enterprise_only", "personal_only", "attachment_only"].index(self.mode)
            if any(g for i, g in enumerate(groups) if i != index):
                raise ValueError("source IDs outside selected mode")
            if index and not groups[index]:
                raise ValueError("private sources must be explicit")
        return self


class Region(StrictModel):
    page_number: int = Field(ge=1)
    bbox: list[float] = Field(min_length=4, max_length=4)

    @model_validator(mode="after")
    def ordered_bbox(self):
        x0, y0, x1, y1 = self.bbox
        if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
            raise ValueError("bbox must be a nonempty normalized rectangle")
        return self


class SourceRef(StrictModel):
    tenant_id: Identity
    knowledge_base_id: Identity
    source_scope: Scope
    owner_user_id: Identity | None = None
    document_id: Identity
    document_version_id: Identity
    content_hash: Digest
    expires_at_ms: int | None = Field(default=None, ge=0)
    attachment_context_id: Identity | None = None

    @model_validator(mode="after")
    def private_owner(self):
        if self.source_scope != "enterprise" and not self.owner_user_id:
            raise ValueError("private source requires owner")
        if self.source_scope == "attachment":
            if self.expires_at_ms is None or not self.attachment_context_id:
                raise ValueError("attachment requires expiry and context")
        elif self.expires_at_ms is not None or self.attachment_context_id is not None:
            raise ValueError("persistent document cannot carry attachment TTL/context")
        return self


class DocumentV2(StrictModel):
    schema_version: Literal["knowledge.document.v2"]
    source: SourceRef
    version: int = Field(ge=1)
    status: VersionStatus
    parse_run_id: Identity
    projection_hash: Digest
    display_text: str
    index_text: str
    structured_data: dict
    location_status: Literal["available", "unavailable"]
    source_regions: list[Region]

    @model_validator(mode="after")
    def location(self):
        if (self.location_status == "available") != bool(self.source_regions):
            raise ValueError("location status must match regions")
        return self


class DependencyV1(StrictModel):
    schema_version: Literal["knowledge.dependency.v1"]
    artifact_id: Identity
    sources: list[SourceRef] = Field(min_length=1)

    @model_validator(mode="after")
    def scope_closure(self):
        if len({s.tenant_id for s in self.sources}) != 1:
            raise ValueError("cross-tenant dependency")
        keys = [(s.document_id, s.document_version_id) for s in self.sources]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate source dependency")
        return self


class EvidenceV2(StrictModel):
    schema_version: Literal["knowledge.evidence.v2"]
    evidence_id: Identity
    chunk_id: Identity
    source: SourceRef
    parse_run_id: Identity
    projection_hash: Digest
    evidence_type: Literal["original", "visual_analysis", "calculation", "summary", "wiki_navigation"]
    content: Annotated[str, Field(min_length=1)]
    retrieval_score: float | None = Field(default=None, ge=0, le=1)
    parse_quality_score: float | None = Field(default=None, ge=0, le=1)
    model_confidence: float | None = Field(default=None, ge=0, le=1)
    location_status: Literal["available", "unavailable"]
    source_regions: list[Region]
    dependency: DependencyV1 | None = None

    @model_validator(mode="after")
    def lineage(self):
        if (self.location_status == "available") != bool(self.source_regions):
            raise ValueError("location status must match regions")
        if self.evidence_type != "original" and self.dependency is None:
            raise ValueError("derived content requires complete source dependency")
        if self.dependency and self.source not in self.dependency.sources:
            raise ValueError("primary source missing from dependency closure")
        return self


class Budget(StrictModel):
    max_pages: int = Field(ge=1, le=10000)
    timeout_seconds: int = Field(ge=1, le=3600)
    max_visual_calls: int = Field(default=0, ge=0)
    max_tokens: int = Field(default=0, ge=0)


class AuthorizedSourceManifest(StrictModel):
    """Internal only. A structurally valid manifest is not authorization proof."""
    schema_version: Literal["knowledge.authorized_manifest.v1"]
    manifest_id: Identity
    tenant_id: Identity
    actor_user_id: Identity
    trace_id: Identity
    sources: list[SourceRef] = Field(min_length=1)
    policy_epoch: int = Field(ge=1)
    issued_at_ms: int = Field(ge=0)
    expires_at_ms: int = Field(ge=0)
    budget: Budget

    @model_validator(mode="after")
    def authorized_scope(self):
        if self.expires_at_ms <= self.issued_at_ms:
            raise ValueError("manifest expiry must follow issuance")
        for source in self.sources:
            if source.tenant_id != self.tenant_id:
                raise ValueError("manifest cannot cross tenant")
            if source.source_scope != "enterprise" and source.owner_user_id != self.actor_user_id:
                raise ValueError("private source must belong to requesting owner")
            if source.expires_at_ms is not None and self.expires_at_ms > source.expires_at_ms:
                raise ValueError("manifest cannot outlive attachment")
        keys = [(s.knowledge_base_id, s.document_id, s.document_version_id) for s in self.sources]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate manifest sources")
        return self


class UploadIntent(StrictModel):
    """Multipart metadata; identity and object path are not client fields."""
    schema_version: Literal["knowledge.upload.request.v1"]
    source_scope: Scope
    knowledge_base_id: Identity
    idempotency_key: Identity
    operation: Literal["create_document", "create_version", "save_attachment"]
    document_id: Identity | None = None
    expected_version: int | None = Field(default=None, ge=1)
    attachment_id: Identity | None = None
    copy_permission_ref: Identity | None = None

    @model_validator(mode="after")
    def operation_fields(self):
        if self.operation == "create_version":
            if not self.document_id or self.expected_version is None:
                raise ValueError("new version requires target and expected version")
        elif self.document_id is not None or self.expected_version is not None:
            raise ValueError("only create_version may specify existing target")
        if self.operation == "save_attachment":
            if self.source_scope != "personal" or not self.attachment_id or not self.copy_permission_ref:
                raise ValueError("saving attachment requires personal destination and explicit copy permission")
        elif self.attachment_id is not None or self.copy_permission_ref is not None:
            raise ValueError("copy fields require save_attachment")
        return self


class UploadAccepted(StrictModel):
    schema_version: Literal["knowledge.upload.v1"]
    document_id: Identity
    document_version_id: Identity
    version: int = Field(ge=1)
    job_id: Identity
    status: Literal["queued"]
    content_hash: Digest
    duplicate_of: Identity | None


class ParseRequest(StrictModel):
    schema_version: Literal["knowledge.parse.request.v1"]
    document_id: Identity
    document_version_id: Identity
    parse_run_id: Identity
    source_object_ref: Identity
    parser_profile: Identity
    budget: Budget
    trace_id: Identity


class SourceSpan(StrictModel):
    """Unicode code point offsets; UTF-16 conversion belongs to the browser adapter."""
    block_id: Identity
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    unit: Literal["unicode_code_point"]

    @model_validator(mode="after")
    def nonempty(self):
        if self.end <= self.start:
            raise ValueError("text span must be nonempty half-open interval")
        return self


class ParseCoverage(StrictModel):
    total_pages: int = Field(ge=1)
    processed_pages: list[Annotated[int, Field(ge=1)]]
    failed_pages: list[Annotated[int, Field(ge=1)]]
    coverage_status: Literal["complete", "partial", "failed"]

    @model_validator(mode="after")
    def exhaustive_coverage(self):
        processed, failed = set(self.processed_pages), set(self.failed_pages)
        if len(processed) != len(self.processed_pages) or len(failed) != len(self.failed_pages):
            raise ValueError("duplicate page diagnostics")
        if processed & failed or processed | failed != set(range(1, self.total_pages + 1)):
            raise ValueError("every page must be accounted for exactly once")
        expected = "complete" if not failed else "partial" if processed else "failed"
        if self.coverage_status != expected:
            raise ValueError("coverage status contradicts page diagnostics")
        return self


CONTRACTS = {c.__name__: c for c in (
    SourceSelection, Region, SourceRef, DocumentV2, DependencyV1, EvidenceV2,
    Budget, AuthorizedSourceManifest, UploadIntent, UploadAccepted, ParseRequest,
    SourceSpan, ParseCoverage,
)}
